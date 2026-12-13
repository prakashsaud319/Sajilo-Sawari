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
To sign in, type any fictional number in international format such as
`+9779800000001`, enter a name, select **Get a development code**, then enter
the six-digit code shown on the page. This is a local development OTP only:
no SMS or phone ownership check occurs. Do not enter a real personal number.
The number configured as `ADMIN_PHONE` gets the admin role; all other new
numbers get passenger accounts. To test driver features, apply from a separate
fictional account, approve it from the admin account, then sign in as that
driver and open **Driver**.

For a booking, choose a pickup and destination by clicking the map, or enter
landmark descriptions. **Use my location** asks the browser for permission only
after a click. A pickup pin is local until **Share my pickup pin** is checked;
the assigned driver receives it after accepting. The passenger and the driver
can each separately consent to phone sharing on an accepted trip. Neither side
sees a number until both consent; **Call** opens the device's dialer and never
places a call automatically. Trip messages remain available as an alternative.

Drivers can go online without sharing location. To support nearest-driver
estimates, check **Share my live location** before going online and approve the
browser prompt. The app updates the shared position every 20 seconds while the
driver is online and sharing; if updates stop, the server marks availability
stale after 60 seconds. The passenger sees only an approximate straight-line
distance, not the driver's coordinates. Drivers see opted-in pickup requests
ranked by straight-line distance; an exact pickup pin is revealed to the
assigned driver only after acceptance. No street routing or road distance API
is connected. The passenger-entered/estimated road distance affects the fare.

The map uses online OpenStreetMap raster tiles and displays the required
attribution. Internet access is needed to load tiles; the standard community
tile endpoint is not an offline map or a guaranteed production service. Do not
prefetch its tiles for offline use. Use a contracted tile provider or a
self-hosted service before production.

## Run with Docker Compose

Copy `.env.example` to `.env`, set a unique `APP_SECRET` and optionally
`ADMIN_PHONE`, then run `docker compose up --build`. The API is bound to
`127.0.0.1:8000`; PostgreSQL data is stored in the named Compose volume.

## Current boundaries

- OTP is generated locally only when `APP_ENV=development`; production login
  returns unavailable until a real SMS delivery adapter is implemented.
- Only cash rides can be requested. The API records cash due after the trip;
  it does not verify a payment.
- Passenger and driver location sharing are off by default. Browser location is
  requested only after an explicit control. Passenger pins reach only the
  assigned driver after acceptance. Driver positions are used for distance
  estimates and are not included in the public driver listing.
- Phone contact is per-trip mutual consent; numbers are returned only to the
  two trip participants during an accepted/arrived/started trip.
- Map proximity is a Haversine straight-line estimate. Road routes, GPS quality
  guarantees, and offline tiles are not available.
- Ride requests are visible to approved, online drivers in the same city.
  A trip is accepted only after a driver explicitly accepts it.
- The prototype root `index.html` remains a simulated demo and is separate from
  this database-backed app.
