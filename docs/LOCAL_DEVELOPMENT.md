# Local development and gateway setup

Sajilo Sawari is a local development MVP, not a launch-ready transport
service. Use fictional accounts and rides. This guide describes the current
implementation; a provider is not live merely because its code path exists.

## Run locally with SQLite

From the repository root in PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
Copy-Item .env.example .env
```

Set a unique development `APP_SECRET` (at least 32 characters) and optionally
`ADMIN_PHONE` in `.env`. Keep provider secrets out of Git and chat. Then:

```powershell
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`; API documentation is at `/docs`. In development
only, `SMS_PROVIDER=development` displays the one-time code in the app. Use
fictional phone numbers. New accounts are passengers; a driver application
must be reviewed by an administrator before driver availability is enabled.

Run checks with:

```powershell
python -m pytest -q
node --check frontend/app.js
```

## Phone verification

The production adapter uses Twilio Verify via API key authentication. Configure
`SMS_PROVIDER=twilio`, `TWILIO_VERIFY_SERVICE_SID`, `TWILIO_API_KEY`, and
`TWILIO_API_SECRET` in a secret manager or an untracked local `.env`. The
application does not return a code in this mode. Configure and test a real
Verify service and Nepal-capable sender ID with Twilio before inviting users.
Twilio's Nepal guidance calls out sender registration and carrier restrictions;
delivery and pricing depend on the account and destination.

## Online payment integrations

Cash remains available. Khalti and eSewa can be enabled independently by
configuring their merchant credentials in the server environment. Both default
to sandbox mode. Only after a completed ride can its passenger open a checkout.
The server verifies the transaction with the provider and matches the amount
and order before recording the gateway as paid. Browser redirects alone never
prove payment. Set `KHALTI_MODE=production` and/or `ESEWA_MODE=production` only
after completing provider merchant onboarding and testing the live account.

Supported variables:

- Khalti: `KHALTI_MODE`, `KHALTI_SECRET_KEY`.
- eSewa: `ESEWA_MODE`, `ESEWA_PRODUCT_CODE`, `ESEWA_SECRET_KEY`.

There is no universal “all gateways” credential or protocol. Fonepay,
ConnectIPS, NepalPay QR and individual bank integrations are not implemented
or connected. Their capability entries explicitly report this. Each requires
merchant/acquiring-bank onboarding, current integration documentation,
credentials, and provider-specific verification. Do not enable a gateway by
guessing request parameters or trusting a client callback. Keep cash available
until each integration has passed sandbox and live reconciliation.

## Docker Compose

Copy `.env.example` to `.env`, set unique `APP_SECRET` and `POSTGRES_PASSWORD`
values (use URL-safe characters for the password), then run:

```powershell
docker compose up --build
```

The app and database ports are for local use; the API is bound to loopback.
The Compose database password no longer has a built-in default. Do not expose
this configuration directly to the internet. A production deployment still
needs TLS termination, a managed secret store, hardened database/backups,
monitoring, recovery procedures, rate-limit review, and an operational support
plan.

## Safety and launch boundaries

- There is no promise of zero security incidents. The app has revocable opaque
  server-side sessions, same-origin checks, security headers, host validation,
  OTP throttling, and server-verified gateway lookups, but needs independent
  security review and operational hardening before real riders use it.
- Admin approval is not identity or vehicle verification. Do not onboard real
  drivers until an appropriate verification and dispute process exists.
- Location sharing is opt-in. Proximity is a straight-line estimate, not road
  routing or ETA. Community OpenStreetMap tiles are online only and are not a
  guaranteed production tile service.
- Trip chat is not end-to-end encrypted. The service cannot guarantee a ride,
  emergency response, payment refund, phone/SMS delivery, or real-world help.
- Payment and OTP automated tests use mocked provider calls. No live SMS,
  payment transaction, physical-device scenario, or production deployment was
  verified as part of those tests.
