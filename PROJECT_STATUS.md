# Project status

Updated 13 December 2026.

## Verified in this working copy

- Repository: `prakashsaud319/Sajilo-Sawari`, branch `codex/full-stack-mvp`.
- Added a same-origin FastAPI backend and responsive browser frontend under
  `app/` and `frontend/`.
- Added SQLAlchemy models and an Alembic initial migration for accounts,
  development OTPs, driver applications, rides, trip messages, ratings and
  saved places.
- Added a development-only OTP flow, signed HttpOnly session cookie, admin
  driver review, approved-driver availability, persisted ride status changes,
  trip-code start check, participant chat, passenger rating, and saved places.
- A manual local API workflow using fictional accounts completed the ride
  from driver application and approval through acceptance, trip-code start,
  chat, completion and rating. That workflow used an isolated temporary SQLite
  database and did not contact SMS or payment services.
- Python syntax compilation and JavaScript syntax check passed.
- The local development preview is running at `http://127.0.0.1:8010`.
- Added a Leaflet map centered approximately on Mahendranagar/Dhangadhi, map
  clicks for pickup/destination, and explicit browser GPS capture. OpenStreetMap
  tiles include attribution and require internet access.
- Passenger pickup sharing and driver live-location sharing are independent,
  off-by-default opt-ins. The driver browser sends a fresh position while
  online; stale drivers expire after 60 seconds. Nearby estimates are
  straight-line distances and do not expose driver coordinates to passengers.
- Added per-ride mutual phone consent. Only after both passenger and assigned
  driver agree during an active ride does the API reveal their respective
  phone number and show a dialer link.
- Applied Alembic migration `0003_location_contact` to the local development
  database. A temporary fictional-account API smoke flow passed for GPS opt-in,
  nearby distance, pickup-pin visibility after acceptance, and mutual phone
  sharing. Temporary test data was isolated and removed.
- Re-ran `node --check frontend/app.js` and Python `compileall` successfully.

## Boundaries and outstanding work

- The root `index.html` is still a simulation. It is separate from the new app.
- Only a local development OTP is available; no SMS is sent. Real accounts
  cannot sign in until a production SMS provider is implemented.
- Cash is the only selectable method. Cash completion is recorded as a trip
  event, not independently verified payment.
- Map tiles are online OpenStreetMap community tiles; there are no offline map
  downloads, geocoding, street routing, route ETA, guaranteed GPS accuracy,
  push service, document verification or production dispatch. Ride fare uses
  a rough distance estimate entered/derived by the passenger, not a routed
  distance.
- Admin driver approval is not proof of identity or vehicle documents.
- Trip chat is not end-to-end encrypted. The local database should contain
  fictional development records only.
- Docker/PostgreSQL startup, real-device browser location, mobile layouts,
  external SMS integrations and deployment have not been verified in this
  session. Automated UI test coverage has not been added.
- No tests were added. The API smoke workflow was performed manually.

## Run

Follow [`docs/LOCAL_DEVELOPMENT.md`](docs/LOCAL_DEVELOPMENT.md). The local
preview database and `.env` are ignored by Git and are not part of the branch.
