import base64
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import main
from app.db import Base, get_db
from app.models import Account, LoginSession, OtpCode, Payment, Ride, now_utc


@pytest.fixture
def environment(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        with sessions() as db:
            yield db

    main.app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(main.cfg, "app_env", "development")
    monkeypatch.setattr(main.cfg, "sms_provider", "development")
    monkeypatch.setattr(main.cfg, "app_secret", "test-suite-secret-that-is-long-and-random-987654")
    with TestClient(main.app) as client:
        yield client, sessions
    main.app.dependency_overrides.clear()
    engine.dispose()


def create_passenger_session(client, sessions):
    phone = "+9779800000001"
    token = "random-test-session-token-not-a-real-credential"
    with sessions() as db:
        account = Account(phone=phone, display_name="Test Passenger", role="passenger", language="en")
        db.add(account)
        db.flush()
        db.add(LoginSession(token_hash=main._session_hash(token), account_id=account.id, expires_at=now_utc() + timedelta(days=1)))
        db.commit()
    client.cookies.set(main.COOKIE, token)
    return account.id


def create_completed_ride(sessions, passenger_id):
    with sessions() as db:
        ride = Ride(passenger_id=passenger_id, city="Mahendranagar", pickup="Test pickup", destination="Test destination", distance_km=2, ride_type="solo", seats=1, fare_npr=100, payment_method="cash", status="completed", trip_code_hash="x" * 64)
        db.add(ride)
        db.commit()
        return ride.id


def add_login_session(client, sessions, phone, name, role):
    token = f"session-token-{name}"
    with sessions() as db:
        account = Account(phone=phone, display_name=name, role=role, language="en")
        db.add(account)
        db.flush()
        db.add(LoginSession(token_hash=main._session_hash(token), account_id=account.id, expires_at=now_utc() + timedelta(days=1)))
        db.commit()
    client.cookies.set(main.COOKIE, token)
    return account.id


def test_login_session_is_revocable_and_cross_origin_posts_are_blocked(environment):
    client, sessions = environment
    with sessions() as db:
        phone = "+9779800000002"
        db.add(OtpCode(phone=phone, code_hash=main._otp_hash(phone, "123456"), expires_at=now_utc() + timedelta(minutes=5), attempts=0))
        db.commit()
    response = client.post("/api/auth/verify-otp", json={"phone": phone, "code": "123456", "name": "Session Test", "language": "en"})
    assert response.status_code == 200
    assert client.get("/api/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/request-otp", headers={"Origin": "https://attacker.example"}, json={"phone": "+9779800000003"}).status_code == 403


def test_passenger_phone_login_then_driver_application_and_approval(environment):
    driver, sessions = environment
    phone = "+9779800000006"
    requested = driver.post("/api/auth/request-otp", json={"phone": phone})
    assert requested.status_code == 200
    signed_in = driver.post("/api/auth/verify-otp", json={"phone": phone, "code": requested.json()["development_code"], "name": "Driver Test", "language": "en"})
    assert signed_in.status_code == 200 and signed_in.json()["account"]["role"] == "passenger"
    application = driver.post("/api/drivers/apply", json={"city": "Mahendranagar", "vehicle_type": "auto", "plate_number": "TEST-02"})
    assert application.status_code == 200
    assert driver.get("/api/me").json()["role"] == "driver"
    with TestClient(main.app) as admin:
        add_login_session(admin, sessions, "+9779800000007", "Test Admin", "admin")
        decision = admin.patch(f"/api/admin/drivers/{application.json()['id']}", json={"status": "approved"})
        assert decision.status_code == 200
    profile = driver.get("/api/me").json()
    assert profile["role"] == "driver" and profile["driver"]["status"] == "approved"
    online = driver.put("/api/driver/availability", json={"online": True})
    assert online.status_code == 200


def test_otp_requests_are_rate_limited(environment):
    client, _ = environment
    phone = "+9779800000004"
    responses = [client.post("/api/auth/request-otp", json={"phone": phone}) for _ in range(11)]
    assert responses[0].status_code == 200
    assert responses[-1].status_code == 429


def test_twilio_verify_mode_never_returns_the_sms_code(environment, monkeypatch):
    client, _ = environment
    monkeypatch.setattr(main.cfg, "sms_provider", "twilio")
    monkeypatch.setattr(main.cfg, "twilio_verify_service_sid", "VA-test")
    monkeypatch.setattr(main.cfg, "twilio_api_key", "SK-test")
    monkeypatch.setattr(main.cfg, "twilio_api_secret", "not-a-real-secret")
    called = {}

    def mock_verify(path, data):
        called["path"] = path
        called["data"] = data
        return {"status": "pending"} if path == "Verifications" else {"status": "approved"}

    monkeypatch.setattr(main, "_twilio_verify", mock_verify)
    phone = "+9779800000005"
    response = client.post("/api/auth/request-otp", json={"phone": phone})
    assert response.status_code == 200
    assert "development_code" not in response.json()
    assert called["data"] == {"To": phone, "Channel": "sms"}
    verified = client.post("/api/auth/verify-otp", json={"phone": phone, "code": "123456", "name": "Verified", "language": "en"})
    assert verified.status_code == 200


def test_khalti_marks_ride_paid_only_after_server_lookup(environment, monkeypatch):
    client, sessions = environment
    passenger_id = create_passenger_session(client, sessions)
    ride_id = create_completed_ride(sessions, passenger_id)
    monkeypatch.setattr(main.cfg, "khalti_secret_key", "sandbox-test-secret")
    expected = {}

    def mock_khalti(path, payload):
        if path.endswith("initiate"):
            expected["amount"] = payload["amount"]
            expected["order"] = payload["purchase_order_id"]
            return {"pidx": "sandbox-pidx-1", "payment_url": "https://test-pay.khalti.com/?pidx=sandbox-pidx-1"}
        return {"pidx": "sandbox-pidx-1", "total_amount": expected["amount"], "purchase_order_id": expected["order"], "transaction_id": "sandbox-transaction-1", "status": "Completed"}

    monkeypatch.setattr(main, "_khalti_api", mock_khalti)
    start = client.post(f"/api/rides/{ride_id}/payments/khalti")
    assert start.status_code == 200
    payment_id = start.json()["payment_id"]
    verified = client.post(f"/api/payments/khalti/{payment_id}/verify")
    assert verified.status_code == 200 and verified.json()["status"] == "completed"
    with sessions() as db:
        assert db.get(Ride, ride_id).payment_method == "khalti"
        assert db.query(Payment).filter_by(id=payment_id).one().status == "completed"


def test_esewa_signature_and_status_lookup_are_both_checked(environment, monkeypatch):
    client, sessions = environment
    passenger_id = create_passenger_session(client, sessions)
    ride_id = create_completed_ride(sessions, passenger_id)
    monkeypatch.setattr(main.cfg, "esewa_secret_key", "merchant-test-secret")
    monkeypatch.setattr(main.cfg, "esewa_product_code", "EPAYTEST")
    monkeypatch.setattr(main, "_esewa_status", lambda payment: {"product_code": "EPAYTEST", "transaction_uuid": payment.purchase_order_id, "total_amount": Decimal(payment.amount_paisa) / 100, "status": "COMPLETE", "ref_id": "sandbox-ref-1"})
    start = client.post(f"/api/rides/{ride_id}/payments/esewa")
    assert start.status_code == 200
    fields = start.json()["form_fields"]
    assert fields["signature"] == main._esewa_signature(fields, "merchant-test-secret", fields["signed_field_names"])
    returned = {"transaction_code": "sandbox-ref-1", "status": "COMPLETE", "total_amount": "100.00", "transaction_uuid": fields["transaction_uuid"], "product_code": "EPAYTEST", "signed_field_names": "transaction_code,status,total_amount,transaction_uuid,product_code,signed_field_names"}
    returned["signature"] = main._esewa_signature(returned, "merchant-test-secret", returned["signed_field_names"])
    data = base64.b64encode(json.dumps(returned).encode()).decode()
    verified = client.post(f"/api/payments/esewa/{start.json()['payment_id']}/verify", json={"data": data})
    assert verified.status_code == 200 and verified.json()["status"] == "completed"
    with sessions() as db:
        assert db.get(Ride, ride_id).payment_method == "esewa"
