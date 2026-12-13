from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import math
import re
import secrets
import uuid
from typing import Annotated, Literal

from fastapi import Cookie, Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Account, DriverProfile, OtpCode, Ride, RideRating, SavedPlace, TripMessage, now_utc


cfg = settings()
if cfg.app_env.lower() == "production" and (len(cfg.app_secret) < 32 or cfg.app_secret == "local-development-key-change-me-1234567890"):
    raise RuntimeError("APP_SECRET must contain at least 32 characters in production")
app = FastAPI(title="Sajilo Sawari API", version="0.1.0", description="Local-first booking and trip lifecycle. SMS and online payments require configured providers.")
app.mount("/static", StaticFiles(directory="frontend"), name="static")

COOKIE = "sajilo_session"
SESSION_AGE = 60 * 60 * 24 * 14
DRIVER_STALE_AFTER = timedelta(seconds=60)


def _sign(value: str) -> str:
    return hmac.new(cfg.app_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def _session_value(account_id: str) -> str:
    expires = str(int(datetime.now(timezone.utc).timestamp()) + SESSION_AGE)
    value = f"{account_id}.{expires}"
    return f"{value}.{_sign(value)}"


def _read_session(value: str | None) -> str | None:
    if not value:
        return None
    try:
        account_id, expires, signature = value.split(".", 2)
        signed = f"{account_id}.{expires}"
        if int(expires) < int(datetime.now(timezone.utc).timestamp()):
            return None
        return account_id if hmac.compare_digest(signature, _sign(signed)) else None
    except (ValueError, TypeError):
        return None


def current_account(
    session_cookie: Annotated[str | None, Cookie(alias=COOKIE)] = None,
    db: Session = Depends(get_db),
) -> Account:
    account_id = _read_session(session_cookie)
    account = db.get(Account, account_id) if account_id else None
    if not account:
        raise HTTPException(401, "Sign in to continue")
    return account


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
    return {"status": "ok", "environment": cfg.app_env, "database": "connected", "sms": "development_code_only" if cfg.app_env.lower() == "development" else "not_configured", "online_payments": "not_implemented"}


@app.post("/api/auth/request-otp")
def request_otp(body: OtpRequest, db: Session = Depends(get_db)):
    if cfg.app_env.lower() != "development":
        raise HTTPException(503, "SMS sign-in is unavailable until an SMS provider is configured")
    phone = _normalize_phone(body.phone)
    existing_code = db.get(OtpCode, phone)
    if existing_code and (datetime.now(timezone.utc) - existing_code.created_at.replace(tzinfo=timezone.utc)).total_seconds() < 45:
        raise HTTPException(429, "Wait 45 seconds before requesting another development code")
    code = f"{secrets.randbelow(1_000_000):06d}"
    expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
    item = db.get(OtpCode, phone)
    if item:
        item.code_hash, item.expires_at, item.attempts = _otp_hash(phone, code), expiry, 0
        item.created_at = now_utc()
    else:
        db.add(OtpCode(phone=phone, code_hash=_otp_hash(phone, code), expires_at=expiry, attempts=0))
    db.commit()
    # Deliberately exposed only in local development and visibly labelled in the client.
    return {"message": "Development code created. No SMS was sent.", "development_code": code, "expires_in_seconds": 300}


@app.post("/api/auth/verify-otp")
def verify_otp(body: OtpVerify, response: Response, db: Session = Depends(get_db)):
    phone = _normalize_phone(body.phone)
    otp = db.get(OtpCode, phone)
    if not otp or otp.attempts >= 5 or otp.expires_at.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
        raise HTTPException(401, "Code expired or unavailable. Request a new code.")
    if not hmac.compare_digest(otp.code_hash, _otp_hash(phone, body.code)):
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
    response.set_cookie(COOKIE, _session_value(account.id), httponly=True, samesite="strict", secure=cfg.app_env.lower() == "production", max_age=SESSION_AGE, path="/")
    db.commit()
    return {"account": {"id": account.id, "name": account.display_name, "role": account.role, "language": account.language}}


@app.post("/api/auth/logout", status_code=204)
def logout(response: Response):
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
def available_drivers(city: Literal["Mahendranagar", "Dhangadhi"] | None = None, db: Session = Depends(get_db)):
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
    if account.id not in (ride.driver_id, ride.passenger_id) and account.role != "admin":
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
    if not hmac.compare_digest(ride.trip_code_hash, _otp_hash(ride.passenger_id, body.code)):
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
    return {"ride": _ride_dict(ride, account, db), "payment_state": "cash_due_at_ride_end"}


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
    return {"sms": "development_code_only" if cfg.app_env.lower() == "development" else "not_configured", "esewa": "not_implemented", "khalti": "not_implemented", "ride_matching": "driver_acceptance", "map": "pickup pin only with explicit permission"}
