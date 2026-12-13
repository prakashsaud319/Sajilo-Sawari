# Sajilo Sawari — सजिलो सवारी

Built by **Prakash Saud** — B.Arch. student at Far-Western University, Mahendranagar, Nepal. Portfolio: https://www.saudprakash.com.np · LinkedIn: https://www.linkedin.com/in/prakashsaud

**The auto rickshaw booking platform for Mahendranagar & Dhangadhi.**

In Kanchanpur and Kailali there are no taxis — the auto rickshaw *is* the taxi. Thousands of autos run in Mahendranagar and Dhangadhi, yet there is no valid platform connecting them with passengers. People wait and walk; drivers circle empty. Sajilo Sawari fixes the matching: book an auto for a short city trip in a few taps, see a fixed fare before you ride, and watch your auto come to you on a live map.

## The problem

- **Passengers** wait at chowks and bazaars with no idea when an auto will come, then haggle over the fare.
- **Auto owners/drivers** burn fuel circling for customers instead of being matched to the nearest waiting passenger.
- **The cities** have thousands of autos and zero digital infrastructure for them.

## Product goals

These describe the intended service; they are not all available in the current local build.

- **Landmark-to-landmark booking** — pickups the way people actually speak: "bus park gate", "hospital", "campus chowk", "bazaar"
- **Short intra-city trips** — 1–6 km hops across Mahendranagar and Dhangadhi
- **Fixed transparent fares** — zone + distance pricing shown before booking; no haggling
- **Shared-seat option** — per-seat pricing for shared rides, full-auto price for private
- **Live map** — see nearby autos, your assigned driver, and your trip in real time
- **Driver mode** — go online, accept nearby requests, earnings dashboard, demand heat zones
- **Cash-first payments** — pay the driver in cash; eSewa/Khalti integration in a later sprint
- **Nepali-first UI** with English toggle; light enough for budget Android phones
- **Safety** — driver photo + plate before pickup, share-trip, SOS

## Current implementation status

The root `index.html` is a **demonstration prototype**. Its drivers, trips,
availability and earnings are simulated. It is not a production service.

The first local full-stack MVP is implemented under `app/` and `frontend/`.
It stores accounts, driver applications, ride lifecycle records, trip chat,
ratings and saved places in SQLite or PostgreSQL. A manual local workflow using
fictional accounts completed a ride. OTP codes are shown only in development
mode; this does not send SMS. Driver approval is an administrator action.
Online payment providers, production SMS, route calculation and Google Play
packaging are not implemented or enabled.

| Area | Status in this repository |
| --- | --- |
| Passenger and driver prototype | Demo only; `index.html` |
| Local API and database | Implemented; FastAPI + SQLAlchemy + Alembic |
| Phone OTP | Development-only code; no SMS transmission |
| Booking and driver acceptance | Local persisted lifecycle |
| Cash | Recorded as cash due after completion; no payment processing |
| eSewa / Khalti | Not implemented |
| Live routing / map | Not implemented; pickup pin sharing is opt-in |
| Android / Play Store | Not implemented |
| Real-world pilot | Not conducted |

## Run locally

See [`docs/LOCAL_DEVELOPMENT.md`](docs/LOCAL_DEVELOPMENT.md). The local API
serves the frontend at `http://127.0.0.1:8000`, API documentation at `/docs`,
and its generated OpenAPI schema at `/openapi.json`. SQLite is the default;
Docker Compose provides a local PostgreSQL database. Bindings stay on loopback.

Do not use the development OTP mode for real accounts or rides. Do not enter
real driver identity documents, payment credentials, or sensitive passenger
information in this prototype.

## Founder

**Prakash Saud** — B.Arch. student, Far Western University, Mahendranagar, Nepal. Built for the cities he lives and studies in.
Portfolio: https://www.saudprakash.com.np

## Status

🚧 Full-stack local MVP work is underway. This repository's existing public
prototype is still simulated. No external service, payment, SMS gateway, live
pilot or production deployment has been verified.
