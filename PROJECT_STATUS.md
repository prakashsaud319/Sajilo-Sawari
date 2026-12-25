# Project status

Updated 25 December 2026.

## Implemented on main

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

- Python test suite: **6 passed**, re-verified fresh on 25 Dec 2026 in a clean
  virtualenv before merging `codex/full-stack-mvp` into `main`
  (`python -m pytest -q tests`, Python 3.12). CI now runs the suite on every
  push to `main` and on pull requests.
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

## Repo-truth note (25 December 2026)

Until today the full-stack MVP existed only on the unmerged
`codex/full-stack-mvp` branch, while `main`, the README sprint board and the
live site (https://sajilo-sawari.vercel.app) presented the Sprint 1
simulated prototype with Sprint 2/3 marked shipped. The branch was verified
fresh (6/6 tests, JS syntax, compileall, `/api/health` and
`/api/capabilities` smoke checks) and merged into `main`. The backend is
still **local-only and not deployed**; the live site remains the simulated
prototype (`index.html`, unchanged by the merge). `vercel.json` pins the
framework to `null` so the static prototype deploy is not hijacked by
Python/FastAPI detection now that `pyproject.toml` and `app/` are on `main`.
