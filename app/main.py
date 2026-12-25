from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import base64
import json
import ipaddress
import math
import re
import secrets
import uuid
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

import httpx
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Account, AuthRateBucket, DriverProfile, LoginSession, OtpCode, Payment, Ride, RideRating, SavedPlace, TripMessage, now_utc


cfg = settings()
if cfg.app_env.lower() == "production" and (len(cfg.app_secret) < 32 or cfg.app_secret == "local-development-key-change-me-1234567890" or "replace-this" in cfg.app_secret.lower()):
    raise RuntimeError("APP_SECRET must contain at least 32 characters in production")
production = cfg.app_env.lower() == "production"
app = FastAPI(title="Sajilo Sawari API", version="0.1.0", description="Local-first booking and trip lifecycle. SMS and online payments require configured providers.", docs_url=None if production else "/docs", redoc_url=None if production else "/redoc", openapi_url=None if production else "/openapi.json")
app.mount("/static", StaticFiles(directory="frontend"), name="static")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[host.strip() for host in cfg.allowed_hosts.split(",") if host.strip()])

COOKIE = "__Host-sajilo_session" if production else "sajilo_session"
SESSION_AGE = 60 * 60 * 24 * 14
DRIVER_STALE_AFTER = timedelta(seconds=60)


def _sign(value: str) -> str:
    return hmac.new(cfg.app_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def _new_session_token() -> str:
    # Only the hash of this high-entropy opaque token is persisted server-side.
    return secrets.token_urlsafe(32)


def _session_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _enforce_auth_rate_limit(db: Session, kind: str, value: str, maximum: int, window_seconds: int) -> None:
    key = hmac.new(cfg.app_secret.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()
    now = now_utc()
    cutoff = now - timedelta(seconds=window_seconds)
    db.execute(delete(AuthRateBucket).where(AuthRateBucket.window_started < now - timedelta(days=2)))
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgresql_insert
    stmt = insert(AuthRateBucket).values(bucket_key=key, window_started=now, hit_count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=[AuthRateBucket.bucket_key],
        set_={
            "window_started": case((AuthRateBucket.window_started < cutoff, now), else_=AuthRateBucket.window_started),
            "hit_count": case((AuthRateBucket.window_started < cutoff, 1), else_=AuthRateBucket.hit_count + 1),
        },
    ).returning(AuthRateBucket.hit_count)
    count = db.scalar(stmt)
    db.commit()
    if count and count > maximum:
        raise HTTPException(429, "Too many verification attempts. Try again later.", headers={"Retry-After": str(window_seconds)})


def _revoke_session(value: str | None, db: Session) -> None:
    if not value:
        return
    session = db.get(LoginSession, _session_hash(value))
    if session and session.revoked_at is None:
        session.revoked_at = now_utc()


def current_account(
    session_cookie: Annotated[str | None, Cookie(alias=COOKIE)] = None,
    db: Session = Depends(get_db),
) -> Account:
    session = db.get(LoginSession, _session_hash(session_cookie)) if session_cookie else None
    if session and (session.revoked_at or session.expires_at.replace(tzinfo=timezone.utc) <= now_utc()):
        session = None
    account = db.get(Account, session.account_id) if session else None
    if not account:
        raise HTTPException(401, "Sign in to continue")
    return account


@app.middleware("http")
async def browser_security_headers(request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin:
            try:
                origin_url = httpx.URL(origin)
                expected_url = httpx.URL(cfg.public_base_url) if production else httpx.URL(str(request.url))
            except (httpx.InvalidURL, ValueError):
                return Response(status_code=403, content="Cross-origin request rejected")
            same_origin = (origin_url.scheme, origin_url.host, origin_url.port) == (expected_url.scheme, expected_url.host, expected_url.port)
            if not same_origin:
                return Response(status_code=403, content="Cross-origin request rejected")
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=()"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self' https://tile.openstreetmap.org; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self' https://rc-epay.esewa.com.np https://epay.esewa.com.np"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    if production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.on_event("startup")
def validate_production_configuration() -> None:
    if not production:
        return
    missing = []
    if len(cfg.app_secret) < 32 or cfg.app_secret == "local-development-key-change-me-1234567890" or "replace-this" in cfg.app_secret.lower():
        missing.append("APP_SECRET (unique random 32+ character value)")
    if not cfg.admin_phone:
        missing.append("ADMIN_PHONE")
    if cfg.sms_provider != "twilio" or not all((cfg.twilio_verify_service_sid, cfg.twilio_api_key, cfg.twilio_api_secret)):
        missing.append("Twilio Verify credentials and SMS_PROVIDER=twilio")
    if not cfg.public_base_url.startswith("https://"):
        missing.append("PUBLIC_BASE_URL using HTTPS")
    if "*" in cfg.allowed_hosts or not cfg.allowed_hosts.strip():
        missing.append("ALLOWED_HOSTS without wildcard")
    if cfg.database_url.startswith("sqlite"):
        missing.append("PostgreSQL DATABASE_URL for production")
    if cfg.khalti_secret_key and cfg.khalti_mode not in ("sandbox", "production"):
        missing.append("KHALTI_MODE set to sandbox or production")
    if cfg.esewa_secret_key and (cfg.esewa_mode not in ("sandbox", "production") or not cfg.esewa_product_code):
        missing.append("valid ESEWA_MODE and ESEWA_PRODUCT_CODE")
    if missing:
        raise RuntimeError("Production configuration incomplete: " + ", ".join(missing))


def _twilio_verify(path: str, data: dict[str, str]) -> dict:
    url = f"https://verify.twilio.com/v2/Services/{cfg.twilio_verify_service_sid}/{path}"
    try:
        response = httpx.post(url, data=data, auth=(cfg.twilio_api_key, cfg.twilio_api_secret), timeout=8.0)
        if response.status_code >= 400:
            raise HTTPException(502, "Phone verification service rejected the request")
        return response.json()
    except httpx.TimeoutException as error:
        raise HTTPException(504, "Phone verification service timed out") from error
    except httpx.HTTPError as error:
        raise HTTPException(502, "Phone verification service is unavailable") from error
    except ValueError as error:
        raise HTTPException(502, "Phone verification service returned an invalid response") from error


def _khalti_api(path: str, payload: dict) -> dict:
    base = "https://dev.khalti.com/api/v2" if cfg.khalti_mode == "sandbox" else "https://khalti.com/api/v2"
    try:
        response = httpx.post(f"{base}/{path.strip('/')}/", json=payload, headers={"Authorization": f"Key {cfg.khalti_secret_key}"}, timeout=12.0)
        if response.status_code >= 400:
            raise HTTPException(502, "Payment provider rejected the request")
        return response.json()
    except httpx.TimeoutException as error:
        raise HTTPException(504, "Payment provider timed out") from error
    except httpx.HTTPError as error:
        raise HTTPException(502, "Payment provider is unavailable") from error
    except ValueError as error:
        raise HTTPException(502, "Payment provider returned an invalid response") from error


def _esewa_signature(fields: dict[str, str], secret: str, names: str) -> str:
    message = ",".join(f"{name}={fields[name]}" for name in names.split(","))
    digest = hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def _esewa_status(payment: Payment) -> dict:
    url = "https://rc.esewa.com.np/api/epay/transaction/status/" if cfg.esewa_mode == "sandbox" else "https://esewa.com.np/api/epay/transaction/status/"
    try:
        response = httpx.get(url, params={"product_code": cfg.esewa_product_code, "total_amount": f"{payment.amount_paisa / 100:.2f}", "transaction_uuid": payment.purchase_order_id}, timeout=12.0)
        if response.status_code >= 400:
            raise HTTPException(502, "eSewa status verification failed")
        return response.json()
    except httpx.TimeoutException as error:
        raise HTTPException(504, "eSewa status service timed out") from error
    except httpx.HTTPError as error:
        raise HTTPException(502, "eSewa status service is unavailable") from error
    except ValueError as error:
        raise HTTPException(502, "eSewa returned an invalid status response") from error


def require_role(account: Account, *roles: str) -> None:
    if account.role not in roles:
        raise HTTPException(403, "This account does not have permission for that action")


def _normalize_phone(phone: str) -> str:
    normalized = re.sub(r"[\s()-]", "", phone)
    if not re.fullmatch(r"\+[1-9]\d{7,14}", normalized):
        raise HTTPException(422, "Enter a phone number in international format, for example +97798XXXXXXXX")
    return normalized


def _otp_hash(phone: str, code: str) -> str:
    return hmac.new(cfg.app_secret.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


class OtpRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)


class OtpVerify(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    code: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=2, max_length=80)
    language: Literal["en", "ne"] = "en"


class DriverApplication(BaseModel):
    vehicle_type: Literal["auto", "electric_auto"]
    city: Literal["Mahendranagar", "Dhangadhi"]
    plate_number: str = Field(min_length=2, max_length=20)

    @field_validator("plate_number")
    @classmethod
    def clean_plate(cls, value: str) -> str:
        return value.strip().upper()


class AvailabilityInput(BaseModel):
    online: bool
    share_location: bool = False
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.longitude is None) != (self.latitude is None):
            raise ValueError("Latitude and longitude must be provided together")
        if self.share_location and (not self.online or self.latitude is None):
            raise ValueError("Turn on location sharing and provide your current location")
        return self


class RideRequest(BaseModel):
    city: Literal["Mahendranagar", "Dhangadhi"]
    pickup: str = Field(min_length=2, max_length=160)
    destination: str = Field(min_length=2, max_length=160)
    distance_km: float = Field(gt=0, le=40)
    ride_type: Literal["solo", "shared"] = "solo"
    seats: int = Field(default=1, ge=1, le=6)
    payment_method: Literal["cash"] = "cash"
    share_phone: bool = False
    pickup_latitude: float | None = Field(default=None, ge=-90, le=90)
    pickup_longitude: float | None = Field(default=None, ge=-180, le=180)
    share_pin: bool = False

    @field_validator("pickup_longitude")
    @classmethod
    def valid_pin_pair(cls, value, info):
        latitude = info.data.get("pickup_latitude")
        if (value is None) != (latitude is None):
            raise ValueError("Latitude and longitude must be provided together")
        return value

    @field_validator("seats")
    @classmethod
    def solo_one_seat(cls, value, info):
        if info.data.get("ride_type") == "solo" and value != 1:
            raise ValueError("A solo booking has one seat")
        return value


class TripCode(BaseModel):
    code: str = Field(pattern=r"^\d{4}$")


class AdminDriverDecision(BaseModel):
    status: Literal["approved", "rejected"]


class CancelRide(BaseModel):
    reason: str = Field(default="Cancelled by participant", max_length=160)


class NearbyDriversRequest(BaseModel):
    city: Literal["Mahendranagar", "Dhangadhi"]
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class PhoneConsentInput(BaseModel):
    share_phone: bool


class PaymentCallback(BaseModel):
    data: str | None = Field(default=None, max_length=8192)


class TripMessageInput(BaseModel):
    body: str = Field(min_length=1, max_length=1000)

    @field_validator("body")
    @classmethod
    def nonempty_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message cannot be blank")
        return value.strip()


class RatingInput(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=500)


class SavedPlaceInput(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    landmark: str = Field(min_length=2, max_length=160)
    city: Literal["Mahendranagar", "Dhangadhi"]


def _fare(distance_km: float, ride_type: str, seats: int) -> int:
    # The app's existing demo formula, retained explicitly for the first MVP.
    base, per_km, minimum = (40, 20, 60) if ride_type == "solo" else (25, 12, 40)
    per_unit = max(minimum, base + round(distance_km * per_km))
    raw = per_unit if ride_type == "solo" else per_unit * seats
    return int(5 * math.floor(raw / 5 + 0.5))


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_km = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi, delta_lambda = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    value = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    value = min(1.0, max(0.0, value))
    return earth_radius_km * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def _clear_stale_driver_locations(db: Session) -> None:
    cutoff = now_utc() - DRIVER_STALE_AFTER
    db.execute(update(DriverProfile).where(DriverProfile.share_location.is_(True), DriverProfile.last_seen < cutoff).values(share_location=False, latitude=None, longitude=None))
    db.commit()


def _ride_dict(ride: Ride, viewer: Account, db: Session) -> dict:
    passenger = db.get(Account, ride.passenger_id)
    driver = db.get(Account, ride.driver_id) if ride.driver_id else None
    latest_payment = db.scalar(select(Payment).where(Payment.ride_id == ride.id).order_by(Payment.created_at.desc()).limit(1))
    pin_visible = bool(ride.share_pin and ride.pickup_latitude is not None and viewer.id == ride.driver_id)
    driver_profile = db.scalar(select(DriverProfile).where(DriverProfile.account_id == viewer.id)) if viewer.role == "driver" else None
    distance_to_pickup = None
    if ride.share_pin and ride.pickup_latitude is not None and driver_profile and driver_profile.share_location and driver_profile.latitude is not None and driver_profile.longitude is not None:
        distance_to_pickup = round(_haversine_km(driver_profile.latitude, driver_profile.longitude, ride.pickup_latitude, ride.pickup_longitude), 1)
    contact_ready = bool(ride.status in ("accepted", "arrived", "started") and ride.passenger_share_phone and ride.driver_share_phone and passenger and driver)
    contact_phone = None
    if contact_ready and viewer.id == ride.passenger_id:
        contact_phone = driver.phone
    elif contact_ready and viewer.id == ride.driver_id:
        contact_phone = passenger.phone
    return {
        "id": ride.id,
        "city": ride.city,
        "pickup": ride.pickup,
        "destination": ride.destination,
        "distance_km": ride.distance_km,
        "ride_type": ride.ride_type,
        "seats": ride.seats,
        "fare_npr": ride.fare_npr,
        "payment_method": ride.payment_method,
        "payment_status": latest_payment.status if latest_payment else None,
        "status": ride.status,
        "passenger_name": passenger.display_name if passenger else "",
        "driver_name": driver.display_name if driver else None,
        "pickup_pin": {"latitude": ride.pickup_latitude, "longitude": ride.pickup_longitude} if pin_visible else None,
        "pin_shared": bool(ride.share_pin and ride.pickup_latitude is not None),
        "distance_to_pickup_km": distance_to_pickup,
        "contact_ready": contact_ready,
        "my_phone_shared": ride.passenger_share_phone if viewer.id == ride.passenger_id else ride.driver_share_phone if viewer.id == ride.driver_id else False,
        "contact_phone": contact_phone,
        "rating_stars": (rating.stars if (rating := db.scalar(select(RideRating).where(RideRating.ride_id == ride.id))) else None),
        "cancellation_reason": ride.cancellation_reason,
        "created_at": ride.created_at.isoformat(),
        "updated_at": ride.updated_at.isoformat(),
    }


@app.get("/")
def home():
    return FileResponse("frontend/index.html")


@app.get("/manifest.json")
def manifest():
    return FileResponse("frontend/manifest.json", media_type="application/manifest+json")


@app.get("/service-worker.js")
def service_worker():
    return FileResponse("frontend/service-worker.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/"})


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
    except Exception as error:
        raise HTTPException(503, "Database unavailable") from error
    sms_status = "development_code_only" if cfg.sms_provider == "development" and cfg.app_env.lower() == "development" else "twilio_verify" if cfg.sms_provider == "twilio" and cfg.twilio_verify_service_sid and cfg.twilio_api_key and cfg.twilio_api_secret else "not_configured"
    payment_providers = [name for name, configured in (("khalti", bool(cfg.khalti_secret_key)), ("esewa", bool(cfg.esewa_secret_key and cfg.esewa_product_code))) if configured]
    return {"status": "ok", "environment": cfg.app_env, "database": "connected", "sms": sms_status, "online_payments": payment_providers or ["cash"]}


@app.post("/api/auth/request-otp")
def request_otp(body: OtpRequest, request: Request, db: Session = Depends(get_db)):
    phone = _normalize_phone(body.phone)
    client_ip = request.client.host if request.client else "unknown"
    trusted_proxies = {value.strip() for value in cfg.trusted_proxy_ips.split(",") if value.strip()}
    forwarded_for = request.headers.get("x-forwarded-for", "").split(",")
    if client_ip in trusted_proxies and forwarded_for:
        try:
            client_ip = str(ipaddress.ip_address(forwarded_for[0].strip()))
        except ValueError:
            raise HTTPException(400, "Invalid client network metadata")
    _enforce_auth_rate_limit(db, "phone", phone, maximum=10, window_seconds=3600)
    _enforce_auth_rate_limit(db, "ip", client_ip, maximum=30, window_seconds=3600)
    existing_code = db.get(OtpCode, phone)
    if existing_code and (datetime.now(timezone.utc) - existing_code.created_at.replace(tzinfo=timezone.utc)).total_seconds() < 45:
        raise HTTPException(429, "Wait 45 seconds before requesting another verification code")
    provider_enabled = cfg.sms_provider == "twilio" and all((cfg.twilio_verify_service_sid, cfg.twilio_api_key, cfg.twilio_api_secret))
    if provider_enabled:
        _twilio_verify("Verifications", {"To": phone, "Channel": "sms"})
        code = None
    elif cfg.app_env.lower() == "development" and cfg.sms_provider == "development":
        code = f"{secrets.randbelow(1_000_000):06d}"
    else:
        raise HTTPException(503, "Phone verification is not configured")
    expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
    item = db.get(OtpCode, phone)
    if item:
        item.code_hash, item.expires_at, item.attempts = _otp_hash(phone, code or secrets.token_urlsafe(24)), expiry, 0
        item.created_at = now_utc()
    else:
        db.add(OtpCode(phone=phone, code_hash=_otp_hash(phone, code or secrets.token_urlsafe(24)), expires_at=expiry, attempts=0))
    db.commit()
    if code:
        # Deliberately exposed only in local development and visibly labelled in the client.
        return {"message": "Development code created. No SMS was sent.", "development_code": code, "expires_in_seconds": 300}
    return {"message": "Verification code sent by SMS.", "expires_in_seconds": 300}


@app.post("/api/auth/verify-otp")
def verify_otp(body: OtpVerify, response: Response, session_cookie: Annotated[str | None, Cookie(alias=COOKIE)] = None, db: Session = Depends(get_db)):
    phone = _normalize_phone(body.phone)
    otp = db.get(OtpCode, phone)
    if not otp or otp.attempts >= 5 or otp.expires_at.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
        raise HTTPException(401, "Code expired or unavailable. Request a new code.")
    if cfg.sms_provider == "twilio" and all((cfg.twilio_verify_service_sid, cfg.twilio_api_key, cfg.twilio_api_secret)):
        otp.attempts += 1
        db.commit()
        check = _twilio_verify("VerificationCheck", {"To": phone, "Code": body.code})
        if check.get("status") != "approved":
            raise HTTPException(401, "That code did not match or has expired")
    elif not hmac.compare_digest(otp.code_hash, _otp_hash(phone, body.code)):
        otp.attempts += 1
        db.commit()
        raise HTTPException(401, "That code did not match")
    db.delete(otp)
    account = db.scalar(select(Account).where(Account.phone == phone))
    if not account:
        account = Account(phone=phone, display_name=body.name.strip(), role="passenger", language=body.language)
        db.add(account)
        db.flush()
    account.display_name = body.name.strip()
    account.language = body.language
    if cfg.admin_phone and hmac.compare_digest(phone, _normalize_phone(cfg.admin_phone)):
        account.role = "admin"
    _revoke_session(session_cookie, db)
    session_token = _new_session_token()
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now_utc()))
    db.add(LoginSession(token_hash=_session_hash(session_token), account_id=account.id, expires_at=now_utc() + timedelta(seconds=SESSION_AGE)))
    response.set_cookie(COOKIE, session_token, httponly=True, samesite="strict", secure=production, max_age=SESSION_AGE, path="/")
    db.commit()
    return {"account": {"id": account.id, "name": account.display_name, "role": account.role, "language": account.language}}


@app.post("/api/auth/logout", status_code=204)
def logout(response: Response, session_cookie: Annotated[str | None, Cookie(alias=COOKIE)] = None, db: Session = Depends(get_db)):
    _revoke_session(session_cookie, db)
    db.commit()
    response.delete_cookie(COOKIE, path="/")


@app.get("/api/me")
def me(account: Account = Depends(current_account), db: Session = Depends(get_db)):
    driver = db.scalar(select(DriverProfile).where(DriverProfile.account_id == account.id))
    return {"id": account.id, "name": account.display_name, "role": account.role, "language": account.language,
            "driver": {"id": driver.id, "status": driver.status, "online": driver.online, "share_location": driver.share_location, "vehicle_type": driver.vehicle_type, "city": driver.city} if driver else None}


@app.post("/api/drivers/apply")
def apply_driver(body: DriverApplication, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    if account.role == "admin":
        raise HTTPException(409, "Administrator accounts cannot apply as drivers")
    profile = db.scalar(select(DriverProfile).where(DriverProfile.account_id == account.id))
    if profile and profile.status == "approved":
        raise HTTPException(409, "This driver profile is already approved")
    if profile:
        profile.vehicle_type, profile.plate_number, profile.city = body.vehicle_type, body.plate_number, body.city
        profile.status, profile.online = "pending", False
    else:
        profile = DriverProfile(account_id=account.id, vehicle_type=body.vehicle_type, city=body.city, plate_number=body.plate_number, status="pending")
        db.add(profile)
    account.role = "driver"
    db.commit()
    return {"id": profile.id, "status": profile.status, "message": "Application saved for administrator review"}


@app.get("/api/drivers")
def available_drivers(city: Literal["Mahendranagar", "Dhangadhi"] | None = None, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "passenger")
    cutoff = now_utc() - DRIVER_STALE_AFTER
    _clear_stale_driver_locations(db)
    query = select(DriverProfile).where(DriverProfile.status == "approved", DriverProfile.online.is_(True), DriverProfile.last_seen >= cutoff)
    if city:
        query = query.where(DriverProfile.city == city)
    profiles = db.scalars(query).all()
    return [{"name": db.get(Account, p.account_id).display_name, "city": p.city, "vehicle_type": p.vehicle_type, "last_seen": p.last_seen.isoformat() if p.last_seen else None} for p in profiles]


@app.post("/api/drivers/nearby")
def nearby_drivers(body: NearbyDriversRequest, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "passenger")
    cutoff = now_utc() - DRIVER_STALE_AFTER
    _clear_stale_driver_locations(db)
    profiles = db.scalars(select(DriverProfile).where(DriverProfile.status == "approved", DriverProfile.online.is_(True), DriverProfile.last_seen >= cutoff, DriverProfile.city == body.city)).all()
    items = []
    for profile in profiles:
        distance = None
        if profile.share_location and profile.latitude is not None and profile.longitude is not None:
            distance = round(_haversine_km(body.latitude, body.longitude, profile.latitude, profile.longitude), 1)
        items.append({"name": db.get(Account, profile.account_id).display_name, "city": profile.city, "vehicle_type": profile.vehicle_type, "distance_km": distance})
    items.sort(key=lambda item: item["distance_km"] if item["distance_km"] is not None else math.inf)
    return {"distance_basis": "straight_line_estimate", "drivers": items}


@app.put("/api/driver/availability")
def set_availability(body: AvailabilityInput, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    profile = db.scalar(select(DriverProfile).where(DriverProfile.account_id == account.id))
    if not profile or profile.status != "approved":
        raise HTTPException(403, "Driver approval is required before going online")
    profile.online = body.online
    profile.share_location = body.share_location and body.online
    profile.last_seen = now_utc()
    profile.latitude = round(body.latitude, 3) if profile.share_location else None
    profile.longitude = round(body.longitude, 3) if profile.share_location else None
    db.commit()
    return {"online": profile.online, "status": profile.status}


@app.post("/api/driver/heartbeat")
def driver_heartbeat(account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    profile = db.scalar(select(DriverProfile).where(DriverProfile.account_id == account.id))
    if not profile or profile.status != "approved" or not profile.online:
        raise HTTPException(409, "Only an approved online driver can send an availability heartbeat")
    profile.last_seen = now_utc()
    db.commit()
    return {"online": True, "location_shared": profile.share_location}


@app.put("/api/driver/location")
def update_driver_location(body: NearbyDriversRequest, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    profile = db.scalar(select(DriverProfile).where(DriverProfile.account_id == account.id))
    if not profile or profile.status != "approved" or not profile.online or not profile.share_location:
        raise HTTPException(409, "Location sharing must be explicitly enabled while an approved driver is online")
    if body.city != profile.city:
        raise HTTPException(422, "Location update city must match the approved driver city")
    profile.latitude, profile.longitude, profile.last_seen = round(body.latitude, 3), round(body.longitude, 3), now_utc()
    db.commit()
    return {"updated": True, "shared_with": "same-city active ride matching only"}


@app.get("/api/admin/drivers")
def admin_drivers(account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "admin")
    profiles = db.scalars(select(DriverProfile).order_by(DriverProfile.created_at.desc())).all()
    return [{"id": p.id, "account_id": p.account_id, "name": db.get(Account, p.account_id).display_name, "vehicle_type": p.vehicle_type, "city": p.city, "plate_number": p.plate_number, "status": p.status} for p in profiles]


@app.patch("/api/admin/drivers/{profile_id}")
def decide_driver(profile_id: str, body: AdminDriverDecision, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "admin")
    profile = db.get(DriverProfile, profile_id)
    if not profile:
        raise HTTPException(404, "Driver application not found")
    profile.status, profile.online = body.status, False
    db.commit()
    return {"id": profile.id, "status": profile.status}


@app.post("/api/rides", status_code=201)
def request_ride(body: RideRequest, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "passenger")
    pickup, destination = body.pickup.strip(), body.destination.strip()
    if pickup.casefold() == destination.casefold():
        raise HTTPException(422, "Pickup and destination must be different")
    code = f"{secrets.randbelow(10_000):04d}"
    has_pin = body.share_pin and body.pickup_latitude is not None
    ride = Ride(passenger_id=account.id, city=body.city, pickup=pickup, destination=destination, distance_km=body.distance_km,
                ride_type=body.ride_type, seats=body.seats, fare_npr=_fare(body.distance_km, body.ride_type, body.seats),
                payment_method=body.payment_method, status="requested", trip_code_hash=_otp_hash(account.id, code),
                pickup_latitude=body.pickup_latitude if has_pin else None, pickup_longitude=body.pickup_longitude if has_pin else None, share_pin=has_pin,
                passenger_share_phone=body.share_phone)
    db.add(ride)
    db.commit()
    return {"ride": _ride_dict(ride, account, db), "trip_code": code, "payment_state": "cash_due_at_ride_end"}


@app.get("/api/rides")
def list_rides(account: Account = Depends(current_account), db: Session = Depends(get_db)):
    if account.role == "driver":
        _clear_stale_driver_locations(db)
    if account.role == "passenger":
        rides = db.scalars(select(Ride).where(Ride.passenger_id == account.id).order_by(Ride.created_at.desc()).limit(50)).all()
        return [_ride_dict(r, account, db) for r in rides]
    if account.role == "driver":
        own = db.scalars(select(Ride).where(Ride.driver_id == account.id).order_by(Ride.created_at.desc()).limit(50)).all()
        profile = db.scalar(select(DriverProfile).where(DriverProfile.account_id == account.id))
        available = []
        if profile and profile.status == "approved" and profile.online and profile.last_seen and profile.last_seen.replace(tzinfo=timezone.utc) >= now_utc() - DRIVER_STALE_AFTER:
            available = list(db.scalars(select(Ride).where(Ride.status == "requested", Ride.city == profile.city).order_by(Ride.created_at.asc()).limit(50)).all())
            if profile.share_location and profile.latitude is not None and profile.longitude is not None:
                available.sort(key=lambda ride: _haversine_km(profile.latitude, profile.longitude, ride.pickup_latitude, ride.pickup_longitude) if ride.share_pin and ride.pickup_latitude is not None and ride.pickup_longitude is not None else math.inf)
        return [_ride_dict(r, account, db) for r in own] + [_ride_dict(r, account, db) for r in available]
    rides = db.scalars(select(Ride).order_by(Ride.created_at.desc()).limit(100)).all()
    return [_ride_dict(r, account, db) for r in rides]


def _assigned_ride(ride_id: str, account: Account, db: Session) -> Ride:
    ride = db.get(Ride, ride_id)
    if not ride:
        raise HTTPException(404, "Ride not found")
    if account.id not in (ride.driver_id, ride.passenger_id):
        raise HTTPException(404, "Ride not found")
    return ride


@app.post("/api/rides/{ride_id}/accept")
def accept_ride(ride_id: str, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    profile = db.scalar(select(DriverProfile).where(DriverProfile.account_id == account.id))
    if not profile or profile.status != "approved" or not profile.online or not profile.last_seen or profile.last_seen.replace(tzinfo=timezone.utc) < now_utc() - DRIVER_STALE_AFTER:
        raise HTTPException(403, "An approved online driver profile is required")
    changed = db.execute(update(Ride).where(Ride.id == ride_id, Ride.status == "requested", Ride.city == profile.city).values(driver_id=account.id, status="accepted", updated_at=now_utc()))
    if changed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Ride is no longer available")
    db.commit()
    return _ride_dict(db.get(Ride, ride_id), account, db)


@app.post("/api/rides/{ride_id}/arrive")
def arrive(ride_id: str, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    ride = _assigned_ride(ride_id, account, db)
    if ride.driver_id != account.id or ride.status != "accepted":
        raise HTTPException(409, "Only the assigned driver can mark arrival after accepting")
    ride.status = "arrived"
    db.commit()
    return _ride_dict(ride, account, db)


@app.post("/api/rides/{ride_id}/start")
def start_ride(ride_id: str, body: TripCode, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    ride = _assigned_ride(ride_id, account, db)
    if ride.driver_id != account.id or ride.status != "arrived":
        raise HTTPException(409, "The assigned driver must arrive before starting the ride")
    if ride.trip_code_attempts >= 5:
        raise HTTPException(429, "Trip code attempts exceeded. Ask the passenger to cancel and create a new ride.")
    if not hmac.compare_digest(ride.trip_code_hash, _otp_hash(ride.passenger_id, body.code)):
        ride.trip_code_attempts += 1
        db.commit()
        raise HTTPException(401, "Trip code does not match")
    ride.status = "started"
    db.commit()
    return _ride_dict(ride, account, db)


@app.post("/api/rides/{ride_id}/complete")
def complete_ride(ride_id: str, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    ride = _assigned_ride(ride_id, account, db)
    if ride.driver_id != account.id or ride.status != "started":
        raise HTTPException(409, "Only an active ride can be completed by its assigned driver")
    ride.status = "completed"
    ride.share_pin, ride.pickup_latitude, ride.pickup_longitude = False, None, None
    ride.passenger_share_phone = ride.driver_share_phone = False
    db.commit()
    return {"ride": _ride_dict(ride, account, db), "payment_state": "payment_due"}


@app.post("/api/rides/{ride_id}/payments/khalti")
def initiate_khalti_payment(ride_id: str, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "passenger")
    if not cfg.khalti_secret_key:
        raise HTTPException(503, "Khalti checkout is not configured")
    ride = db.get(Ride, ride_id)
    if not ride or ride.passenger_id != account.id:
        raise HTTPException(404, "Ride not found")
    if ride.status != "completed":
        raise HTTPException(409, "Pay through the app after the driver marks the ride complete")
    if ride.payment_method == "khalti":
        return {"status": "completed", "payment_url": None}
    existing = db.scalar(select(Payment).where(Payment.ride_id == ride.id, Payment.status.in_(("initiated", "pending"))).order_by(Payment.created_at.desc()).limit(1))
    if existing and existing.payment_url:
        return {"status": existing.status, "payment_url": existing.payment_url, "payment_id": existing.id}
    payment_id = str(uuid.uuid4())
    order_id = f"SS-{uuid.uuid4().hex}"
    payment = Payment(id=payment_id, ride_id=ride.id, passenger_id=account.id, purchase_order_id=order_id, amount_paisa=ride.fare_npr * 100, status="initiated")
    db.add(payment)
    db.commit()
    base_url = cfg.public_base_url.rstrip("/")
    return_url = f"{base_url}/?payment_provider=khalti&payment_id={payment_id}"
    payload = {"return_url": return_url, "website_url": base_url, "amount": payment.amount_paisa, "purchase_order_id": order_id, "purchase_order_name": f"Sajilo Sawari ride {ride.id[:8]}"}
    try:
        initiated = _khalti_api("epayment/initiate", payload)
    except HTTPException:
        payment.status = "initiation_failed"
        db.commit()
        raise
    payment_url = initiated.get("payment_url")
    payment_host = httpx.URL(payment_url).host.lower() if isinstance(payment_url, str) else ""
    allowed_hosts = {"test-pay.khalti.com"} if cfg.khalti_mode == "sandbox" else {"pay.khalti.com"}
    if not initiated.get("pidx") or payment_host not in allowed_hosts:
        payment.status = "provider_response_invalid"
        db.commit()
        raise HTTPException(502, "Payment provider returned an invalid checkout response")
    payment.pidx, payment.payment_url = initiated["pidx"], payment_url
    db.commit()
    return {"status": payment.status, "payment_url": payment.payment_url, "payment_id": payment.id}


@app.post("/api/rides/{ride_id}/payments/esewa")
def initiate_esewa_payment(ride_id: str, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "passenger")
    if not cfg.esewa_secret_key or not cfg.esewa_product_code:
        raise HTTPException(503, "eSewa checkout is not configured")
    ride = db.get(Ride, ride_id)
    if not ride or ride.passenger_id != account.id:
        raise HTTPException(404, "Ride not found")
    if ride.status != "completed":
        raise HTTPException(409, "Pay through the app after the driver marks the ride complete")
    if ride.payment_method == "esewa":
        return {"status": "completed", "form_url": None}
    existing = db.scalar(select(Payment).where(Payment.ride_id == ride.id, Payment.provider == "esewa", Payment.status.in_(("initiated", "pending"))).order_by(Payment.created_at.desc()).limit(1))
    if existing:
        payment = existing
    else:
        payment = Payment(id=str(uuid.uuid4()), ride_id=ride.id, passenger_id=account.id, provider="esewa", purchase_order_id=f"SS-{uuid.uuid4().hex}", amount_paisa=ride.fare_npr * 100, status="initiated")
        db.add(payment)
        db.commit()
    base_url = cfg.public_base_url.rstrip("/")
    return_url = f"{base_url}/?payment_provider=esewa&payment_id={payment.id}"
    fields = {"amount": f"{payment.amount_paisa / 100:.2f}", "tax_amount": "0", "total_amount": f"{payment.amount_paisa / 100:.2f}", "transaction_uuid": payment.purchase_order_id, "product_code": cfg.esewa_product_code, "product_service_charge": "0", "product_delivery_charge": "0", "success_url": return_url, "failure_url": return_url, "signed_field_names": "total_amount,transaction_uuid,product_code"}
    fields["signature"] = _esewa_signature(fields, cfg.esewa_secret_key, fields["signed_field_names"])
    form_url = "https://rc-epay.esewa.com.np/api/epay/main/v2/form" if cfg.esewa_mode == "sandbox" else "https://epay.esewa.com.np/api/epay/main/v2/form"
    payment.payment_url = form_url
    db.commit()
    return {"status": payment.status, "form_url": form_url, "form_fields": fields, "payment_id": payment.id}


@app.post("/api/payments/{provider}/{payment_id}/verify")
def verify_payment(provider: Literal["khalti", "esewa"], payment_id: str, callback: PaymentCallback = PaymentCallback(), account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "passenger")
    payment = db.get(Payment, payment_id)
    if not payment or payment.passenger_id != account.id or payment.provider != provider:
        raise HTTPException(404, "Payment not found")
    if payment.status == "completed":
        return {"status": "completed"}
    if provider == "esewa":
        if not cfg.esewa_secret_key or not cfg.esewa_product_code:
            raise HTTPException(503, "eSewa verification is not configured")
        if callback.data:
            try:
                returned = json.loads(base64.b64decode(callback.data, validate=True))
                field_names = returned.get("signed_field_names", "")
                allowed_fields = {"transaction_code", "status", "total_amount", "transaction_uuid", "product_code", "signed_field_names"}
                if not field_names or any(name not in allowed_fields for name in field_names.split(",")):
                    raise ValueError("Unexpected signed fields")
                expected_signature = _esewa_signature(returned, cfg.esewa_secret_key, field_names)
                if not hmac.compare_digest(str(returned.get("signature", "")), expected_signature):
                    raise ValueError("Signature mismatch")
                if returned.get("transaction_uuid") != payment.purchase_order_id or returned.get("product_code") != cfg.esewa_product_code:
                    raise ValueError("Payment identity mismatch")
                callback_amount = Decimal(str(returned.get("total_amount", "")).replace(",", ""))
                if callback_amount * 100 != Decimal(payment.amount_paisa):
                    raise ValueError("Payment amount mismatch")
            except (ValueError, TypeError, KeyError, json.JSONDecodeError, InvalidOperation):
                payment.status = "review_required"
                db.commit()
                raise HTTPException(401, "eSewa callback signature or transaction details are invalid")
        result = _esewa_status(payment)
        if result.get("code") == 0:
            raise HTTPException(502, "eSewa status service is temporarily unavailable")
        if result.get("product_code") != cfg.esewa_product_code or result.get("transaction_uuid") != payment.purchase_order_id:
            payment.status = "review_required"
            db.commit()
            raise HTTPException(409, "eSewa transaction details do not match this payment")
        try:
            verified_amount = Decimal(str(result.get("total_amount")).replace(",", "")) * 100
        except (TypeError, ValueError, InvalidOperation):
            verified_amount = Decimal(-1)
        if verified_amount != Decimal(payment.amount_paisa):
            payment.status = "review_required"
            db.commit()
            raise HTTPException(409, "eSewa amount does not match this payment")
        provider_status = str(result.get("status", "Unknown"))
        if provider_status == "COMPLETE":
            reference = result.get("ref_id")
            if not reference:
                payment.status = "review_required"
                db.commit()
                raise HTTPException(409, "eSewa did not return a transaction reference")
            payment.status, payment.transaction_id = "completed", str(reference)
            db.get(Ride, payment.ride_id).payment_method = "esewa"
        elif provider_status in ("PENDING", "AMBIGUOUS"):
            payment.status = provider_status.lower()
        elif provider_status in ("FULL_REFUND", "PARTIAL_REFUND", "NOT_FOUND", "CANCELED"):
            payment.status = provider_status.lower()
        else:
            payment.status = "review_required"
        db.commit()
        return {"status": payment.status}
    if not payment.pidx or not cfg.khalti_secret_key:
        raise HTTPException(409, "Payment has no active provider reference")
    result = _khalti_api("epayment/lookup", {"pidx": payment.pidx})
    if result.get("pidx") != payment.pidx:
        payment.status = "review_required"
        db.commit()
        raise HTTPException(502, "Payment reference could not be verified")
    provider_status = str(result.get("status", "Unknown"))
    if provider_status == "Completed":
        expected = (payment.amount_paisa, payment.purchase_order_id)
        actual = (result.get("total_amount"), result.get("purchase_order_id"))
        transaction_id = result.get("transaction_id")
        if actual != expected or not transaction_id:
            payment.status = "review_required"
            db.commit()
            raise HTTPException(409, "Payment details do not match this ride; support review is required")
        payment.status, payment.transaction_id = "completed", str(transaction_id)
        db.get(Ride, payment.ride_id).payment_method = "khalti"
    elif provider_status in ("Pending", "Initiated"):
        payment.status = provider_status.lower()
    elif provider_status in ("User canceled", "Expired", "Refunded", "Partially Refunded"):
        payment.status = provider_status.lower().replace(" ", "_")
    else:
        payment.status = "review_required"
    db.commit()
    return {"status": payment.status}


@app.post("/api/rides/{ride_id}/cancel")
def cancel_ride(ride_id: str, body: CancelRide, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    ride = _assigned_ride(ride_id, account, db)
    if ride.status not in ("requested", "accepted", "arrived"):
        raise HTTPException(409, "This ride can no longer be cancelled")
    if account.role == "driver" and ride.driver_id != account.id:
        raise HTTPException(403, "Only the assigned driver can cancel this ride")
    ride.status, ride.cancellation_reason = "cancelled", body.reason.strip() or "Cancelled by participant"
    ride.share_pin, ride.pickup_latitude, ride.pickup_longitude = False, None, None
    ride.passenger_share_phone = ride.driver_share_phone = False
    db.commit()
    return _ride_dict(ride, account, db)


@app.post("/api/rides/{ride_id}/phone-consent")
def set_phone_consent(ride_id: str, body: PhoneConsentInput, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    ride = _assigned_ride(ride_id, account, db)
    if ride.status not in ("accepted", "arrived", "started"):
        raise HTTPException(409, "Phone contact is available only during an active accepted ride")
    if account.id == ride.passenger_id:
        ride.passenger_share_phone = body.share_phone
    elif account.id == ride.driver_id:
        ride.driver_share_phone = body.share_phone
    else:
        raise HTTPException(403, "Only the passenger and assigned driver can consent")
    db.commit()
    return {"my_consent": body.share_phone, "mutual_consent": ride.passenger_share_phone and ride.driver_share_phone, "phone_shared": ride.passenger_share_phone and ride.driver_share_phone}


@app.get("/api/rides/{ride_id}/messages")
def list_messages(ride_id: str, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    ride = _assigned_ride(ride_id, account, db)
    if ride.status == "requested":
        raise HTTPException(409, "Trip chat opens after a driver accepts")
    messages = db.scalars(select(TripMessage).where(TripMessage.ride_id == ride.id).order_by(TripMessage.created_at.asc()).limit(200)).all()
    return [{"id": message.id, "sender_id": message.sender_id, "sender_name": db.get(Account, message.sender_id).display_name, "body": message.body, "created_at": message.created_at.isoformat()} for message in messages]


@app.post("/api/rides/{ride_id}/messages", status_code=201)
def send_message(ride_id: str, body: TripMessageInput, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    ride = _assigned_ride(ride_id, account, db)
    if ride.status not in ("accepted", "arrived", "started"):
        raise HTTPException(409, "Messages are available only while a ride is active")
    count = db.scalar(select(func.count()).select_from(TripMessage).where(TripMessage.ride_id == ride.id))
    if count >= 200:
        raise HTTPException(429, "This trip has reached its message limit")
    message = TripMessage(ride_id=ride.id, sender_id=account.id, body=body.body)
    db.add(message)
    db.commit()
    return {"id": message.id, "sender_id": account.id, "sender_name": account.display_name, "body": message.body, "created_at": message.created_at.isoformat()}


@app.post("/api/rides/{ride_id}/rating", status_code=201)
def rate_ride(ride_id: str, body: RatingInput, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    ride = _assigned_ride(ride_id, account, db)
    if account.role != "passenger" or ride.passenger_id != account.id:
        raise HTTPException(403, "Only the passenger can rate this ride")
    if ride.status != "completed" or ride.driver_id is None:
        raise HTTPException(409, "A completed, assigned ride is required before rating")
    if db.scalar(select(RideRating.id).where(RideRating.ride_id == ride.id)):
        raise HTTPException(409, "This ride already has a rating")
    rating = RideRating(ride_id=ride.id, passenger_id=account.id, driver_id=ride.driver_id, stars=body.stars, comment=body.comment.strip())
    db.add(rating)
    db.commit()
    return {"id": rating.id, "stars": rating.stars, "recorded": True}


@app.get("/api/driver/summary")
def driver_summary(account: Account = Depends(current_account), db: Session = Depends(get_db)):
    require_role(account, "driver")
    completed = db.scalars(select(Ride).where(Ride.driver_id == account.id, Ride.status == "completed")).all()
    ratings = db.scalars(select(RideRating).where(RideRating.driver_id == account.id)).all()
    return {"completed_rides": len(completed), "cash_fares_recorded_npr": sum(ride.fare_npr for ride in completed), "ratings_count": len(ratings), "average_rating": round(sum(r.stars for r in ratings) / len(ratings), 1) if ratings else None, "payment_note": "Fare totals are recorded trip amounts, not verified cash payments."}


@app.get("/api/places")
def list_saved_places(account: Account = Depends(current_account), db: Session = Depends(get_db)):
    places = db.scalars(select(SavedPlace).where(SavedPlace.account_id == account.id).order_by(SavedPlace.created_at.desc())).all()
    return [{"id": place.id, "label": place.label, "landmark": place.landmark, "city": place.city} for place in places]


@app.post("/api/places", status_code=201)
def save_place(body: SavedPlaceInput, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    place = SavedPlace(account_id=account.id, label=body.label.strip(), landmark=body.landmark.strip(), city=body.city)
    db.add(place)
    db.commit()
    return {"id": place.id, "label": place.label, "landmark": place.landmark, "city": place.city}


@app.delete("/api/places/{place_id}", status_code=204)
def delete_saved_place(place_id: str, account: Account = Depends(current_account), db: Session = Depends(get_db)):
    place = db.get(SavedPlace, place_id)
    if not place or place.account_id != account.id:
        raise HTTPException(404, "Saved place not found")
    db.delete(place)
    db.commit()


@app.get("/api/capabilities")
def capabilities():
    sms_status = "development_code_only" if cfg.sms_provider == "development" and cfg.app_env.lower() == "development" else "ready" if cfg.sms_provider == "twilio" and cfg.twilio_verify_service_sid and cfg.twilio_api_key and cfg.twilio_api_secret else "not_configured"
    esewa_ready = bool(cfg.esewa_secret_key and cfg.esewa_product_code)
    khalti_ready = bool(cfg.khalti_secret_key)
    return {"sms": sms_status, "esewa": "ready" if esewa_ready else "not_configured", "esewa_mode": cfg.esewa_mode if esewa_ready else None, "khalti": "ready" if khalti_ready else "not_configured", "khalti_mode": cfg.khalti_mode if khalti_ready else None, "other_nepal_gateways": {"fonepay": "not_implemented_requires_merchant_onboarding_and_integration_spec", "connectips": "not_implemented_requires_bank_onboarding_and_integration_spec", "nepalpay_qr": "not_implemented_requires_partner_onboarding_and_integration_spec"}, "ride_matching": "driver_acceptance", "map": "pickup pin only with explicit permission"}
