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

## Boundaries and outstanding work

- The root `index.html` is still a simulation. It is separate from the new app.
- Only a local development OTP is available; no SMS is sent. Real accounts
  cannot sign in until a production SMS provider is implemented.
- Cash is the only selectable method. Cash completion is recorded as a trip
  event, not independently verified payment.
- No map, geocoding, route distance, live driver tracking, push service,
  document verification or production dispatch exists yet. Ride distance is
  entered by the passenger and affects the estimated fare.
- Admin driver approval is not proof of identity or vehicle documents.
- Trip chat is not end-to-end encrypted. The local database should contain
  fictional development records only.
- Docker/PostgreSQL startup, browser UI flows, mobile layouts, external
  integrations and deployment have not been verified in this session.
- No tests were added. The API smoke workflow was performed manually.

## Run

Follow [`docs/LOCAL_DEVELOPMENT.md`](docs/LOCAL_DEVELOPMENT.md). The local
preview database and `.env` are ignored by Git and are not part of the branch.
