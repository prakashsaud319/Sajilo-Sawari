# Sajilo Sawari architecture

## Current local MVP

- **Web client**: responsive HTML, CSS and JavaScript in `frontend/`, served by
  the same-origin FastAPI application. A small service worker caches only the
  application shell; API records are never claimed to work offline.
- **API**: FastAPI routes in `app/main.py`; interactive docs at `/docs` and
  OpenAPI at `/openapi.json`.
- **Persistence**: SQLAlchemy with an Alembic initial migration. SQLite is the
  default for local development. Docker Compose runs PostgreSQL.
- **Authentication**: opaque high-entropy HttpOnly cookies with hashed,
  server-side revocable sessions; Secure in production and SameSite strict.
  OTP supports development-only codes or an optional Twilio Verify adapter.
  Requests are rate limited by phone and client IP; OTP attempts are capped.
- **Roles**: passengers, drivers and administrators. A configured development
  administrator phone is promoted on OTP sign-in. Driver applications require
  an administrator approval before the driver can appear online.
- **Trips**: persisted requests, city-specific driver acceptance, passenger
  trip code, arrival, start, completion and cancellation transitions. Fare is
  calculated server-side from the existing demo formula and entered distance.
- **Additional flows**: participant-only trip messages, one passenger rating
  per completed ride, driver aggregates, and account-owned saved landmarks.
- **Map and proximity**: Leaflet with attributed online OpenStreetMap tiles.
  The map supports pickup/destination pin selection and explicit browser GPS
  capture. Pin sharing is off by default; the assigned driver receives a
  passenger pin only after accepting. Approved drivers independently opt in to
  live location; the browser refreshes it every 20 seconds and stale sessions
  expire from availability after 60 seconds. Matching uses server-side
  Haversine distance and exposes the estimate without exposing driver
  coordinates. This is straight-line proximity, not road routing or ETA.
- **Phone contact**: passenger consent may be recorded at request time and each
  participant can change their own consent for an active accepted ride. The API
  returns the other party's number only while both consent and the ride remains
  active. Cancellation clears location and contact consent.

## Not yet implemented / not production verified

- Production SMS delivery has not been verified. Twilio Verify is an optional
  adapter, but real service credentials, Nepal sender configuration and
  delivery tests are required. Account recovery and device-level abuse controls
  are not implemented.
- Khalti and eSewa have optional checkout and server-side status verification;
  merchant credentials and live transactions have not been verified. Fonepay,
  ConnectIPS, NepalPay QR, and other bank/payment integrations are not
  implemented and need partner onboarding and provider-specific specs. Cash
  remains available; a recorded cash fare is not independently verified.
- Geocoding, road routing, ETA, push notifications or automatic dispatch. A
  driver must accept a request explicitly. Community OSM tiles are online only
  and must not be treated as an offline or guaranteed production tile service.
- Driver document collection and identity/vehicle verification. Local admin
  approval is an internal review event only.
- End-to-end encrypted trip messages, production privacy review, backups,
  retention jobs, monitoring, deployment and Android/TWA packaging.
- Full Nepali translation. The language toggle currently translates the main
  navigation and sign-in strings; many booking and driver strings remain English.
- Independent security review, live SMS/payment reconciliation, production
  deployment, operational support, monitoring and tested backups/recovery.

## Product data model

- `accounts`: phone identity, display name, role and language.
- `otp_codes`: short-lived verification state with an attempt count.
- `login_sessions`: hashed opaque session tokens with expiry and revocation.
- `auth_rate_buckets`: hashed, time-windowed OTP request counters.
- `payments`: provider-specific checkout and verified transaction state.
- `driver_profiles`: city, vehicle type, plate, review status, online state and
  optional device location fields.
- `rides`: passenger, accepted driver, manually entered pickup/destination,
  distance estimate, fare, lifecycle, one-way hashed trip code, and opt-in pin.
- `trip_messages`: short participant-only chat messages.
- `ride_ratings`: one passenger rating per completed ride.
- `saved_places`: account-owned text landmarks, without precise coordinates.

The original root `index.html` remains a clearly labelled simulated prototype.
It is not connected to this database or API.
