# Project status

Updated 13 December 2026.

## Implemented in this branch

- FastAPI application and responsive browser UI with passenger and driver
  accounts, driver review, ride lifecycle, participant chat, ratings, and
  consent-based location and phone sharing.
- Revocable opaque server-side login sessions, secure cookie settings,
  same-origin mutation checks, security headers, trusted-host validation,
  and database-backed OTP request throttling.
- Development-only local OTP and a Twilio Verify production adapter. In
  Twilio mode the app does not expose OTP codes.
- Optional Khalti and eSewa checkout flows with sandbox/live configuration.
  Payments are only recorded after server-side provider status verification
  and matching transaction/order/amount checks.
- Cash remains usable without an online payment account.
- Migration `0004_security_payment` adds revocable sessions, auth rate-limit
  buckets, payment records and trip-code attempt limits.
- Automated backend tests in `tests/test_security_payments.py` cover session
  revocation and cross-origin protection, passenger/driver/admin flows, OTP
  throttling, a mocked Twilio Verify interaction, and mocked Khalti/eSewa
  payment verification.

## Gateway coverage

Khalti and eSewa are implemented as optional integrations. They are not
connected to a merchant account in this repository. Local tests mock provider
responses and do not prove live checkout, settlement, refunds, or reconciliation.

Fonepay, ConnectIPS, NepalPay QR and individual Nepal bank rails are not
implemented. They require separate merchant/acquirer onboarding, current
provider specifications, and credentials. The capability API labels these as
not implemented; the UI must not present them as active. There is no universal
payment key that activates every Nepal gateway.

## Verification status

- Python test suite: **6 passed** (`.venv\Scripts\python.exe -m pytest -q tests`).
- Frontend JavaScript syntax: passed (`node --check frontend/app.js`).
- Python source compilation: passed (`compileall app migrations tests`).
- `git diff --check`: passed; only Git's line-ending normalization notices.
- Alembic migrations `0001` through `0004` applied successfully to a fresh
  temporary SQLite database.
- Runtime smoke check: local API returned 200 for the home page, `/api/health`
  reported database connected, and `/api/capabilities` correctly reported
  development OTP, cash only, Khalti/eSewa unconfigured, and other rails not
  implemented. The temporary smoke server was not a public deployment.
- No real Twilio SMS, live Khalti/eSewa transaction, bank gateway, or physical
  phone test was performed.
- No external security audit, penetration test, production TLS/domain setup,
  real driver identity review, monitoring, backups/recovery exercise, or pilot
  has been completed.
- The root `index.html` remains a separate simulated prototype; it is not the
  database-backed full-stack app.

## Launch decision

**Not ready for public launch.** The code now has a stronger authentication
foundation and provider-verified payment flows, but production needs provider
merchant accounts and secrets, tested Nepal SMS delivery, live payment
reconciliation/refund operations, deployment hardening, independent security
review, and real-device/pilot verification. No software can guarantee zero
security breaches.

See [`docs/LOCAL_DEVELOPMENT.md`](docs/LOCAL_DEVELOPMENT.md) for local setup,
provider configuration, and safety boundaries.
