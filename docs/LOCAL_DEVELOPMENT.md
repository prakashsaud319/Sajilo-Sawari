# Local development

This build is a development MVP. It does not send SMS, process online payments,
calculate road routes, dispatch emergency help, or represent a live driver
network. Use fictional test accounts and do not enter real identity documents
or sensitive passenger information.

## Run with SQLite

From the repository root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
Copy-Item .env.example .env
```

Edit `.env` and set `APP_SECRET` to a new random value of at least 32 characters.
To make an administrator account, set `ADMIN_PHONE` to a development phone
number in international format, such as `+9779800000000`. The code shown in
the browser is a local-only development OTP; no SMS is sent. Do not use a real
personal account in this mode.

Initialize the database and start the service:

```powershell
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. API docs are at `http://127.0.0.1:8000/docs`.
For a local development flow, sign in as the configured admin and a separate
passenger/driver in a private browser window. Approve the driver from the Admin
tab, then sign in as that driver and go online before sending a passenger ride
request. Trip data is persisted in `sajilo-sawari.db`.

## Run with Docker Compose

Copy `.env.example` to `.env`, set a unique `APP_SECRET` and optionally
`ADMIN_PHONE`, then run `docker compose up --build`. The API is bound to
`127.0.0.1:8000`; PostgreSQL data is stored in the named Compose volume.

## Current boundaries

- OTP is generated locally only when `APP_ENV=development`; production login
  returns unavailable until a real SMS delivery adapter is implemented.
- Only cash rides can be requested. The API records cash due after the trip;
  it does not verify a payment.
- Pickup pins are off by default. Browser location is requested only after the
  user presses **Use my location**, and a pin is sent only when the checkbox is
  enabled. Only the assigned driver receives the coordinates.
- Ride requests are visible to approved, online drivers in the same city.
  A trip is accepted only after a driver explicitly accepts it.
- The prototype root `index.html` remains a simulated demo and is separate from
  this database-backed app.
