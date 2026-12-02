# Sawich Farm Supply and Tender Management System

Implementation of the SRS / design document: FastAPI + PostgreSQL backend and a React (Vite, Tailwind) front end.

```
sawich/
├── sawich-api/      FastAPI, SQLAlchemy 2, Alembic, pytest (42 tests, run on real PostgreSQL)
├── sawich-web/      React 18, React Router, TanStack Query, Tailwind
├── docker-compose.yml   db + api + web for local development
└── render.yaml          Render blueprint (managed Postgres, API, static site)
```

## Quick start (Docker)

```bash
docker compose up --build
docker compose exec api python -m app.seed      # first admin, a worker, a customer, sample products
```
Web: http://localhost:5173 · API docs: http://localhost:8000/docs

Seed logins (development only, change them): `admin@sawichfarm.co.ke / ChangeMe123!`, `worker@sawichfarm.co.ke / Worker12345`, `customer@example.com / Customer12345`.

## Quick start (without Docker)

```bash
# 1. PostgreSQL 13+ with a database "sawich" (user sawich / password sawich), or edit .env
cd sawich-api
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload            # http://localhost:8000/docs

# 2. front end (new terminal)
cd sawich-web && npm install && npm run dev   # http://localhost:5173 (proxies /api to :8000)
```

## Tests

```bash
cd sawich-api && pytest
```
Tests need PostgreSQL because the behaviour under test (row locks, CHECK constraints, the append-only trigger) does not exist in SQLite. With no `TEST_DATABASE_URL` set they start a throw-away embedded PostgreSQL through the `pgserver` package. The schema is built by running the real Alembic migration.

Covered: all four workflows (intake, order approval with reservation, delivery deduction, tender award), idempotent retries, role and ownership rules, auth (lockout, refresh rotation and reuse detection, password reset), and concurrency: 12 parallel intakes lose nothing, 6 parallel approvals of the last stock yield exactly one winner, a double delivery deducts once, opposite product orderings do not deadlock, racing idempotency keys add stock once, and the database itself rejects negative stock, over-reservation, unbalanced ledger rows and edits or deletes of `stock_logs`.

## How the key rules are enforced

| Requirement | Where |
|---|---|
| Stock never negative, reserved never above stock | CHECK constraints on `products` + `SELECT ... FOR UPDATE` (rows locked in id order) in `services/common.py` |
| Concurrent intake loses nothing | Row lock, then `previous_stock`/`new_stock` taken from the locked row (`inventory_service.record_intake`) |
| Approval checks stock **and reserves it** | `order_service.reserve_stock`; tender award reuses the same path |
| Delivery deducts exactly once | Order row locked, status checked, deduction + ledger + status change in one transaction |
| Safe retries on poor networks | `Idempotency-Key` header on intake, adjustments, order placement, approve, deliver (`run_tx`) |
| Deadlocks | Consistent lock order + automatic retry (3 attempts) |
| Append-only audit trail of stock | `stock_logs` + DB trigger refusing UPDATE/DELETE; nightly reconciliation job (sum of changes = stock) |
| Order history and audit | `order_status_history`, `audit_logs` (incl. admin overrides and IP address) |
| Auth | Argon2id, 15-min access JWT, rotating 7-day refresh tokens stored hashed, reuse detection, lockout per account (not per IP, because of shared mobile NAT) |
| Roles | Server-side dependencies (`core/deps.py`); front-end route guards are only for UX |
| Money and quantities | `NUMERIC`/`Decimal`; JSON sends them as strings. Prices are snapshotted on each order line |

API base path is `/api/v1`; every error has the shape `{"error": {"code", "message", "details"}}`.

## Deploying

* Render: `render.yaml` provisions Postgres, the API (Docker; runs `alembic upgrade head` on start) and the static site. Set `CORS_ORIGINS`, `VITE_API_URL`, `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`, then run `python -m app.seed` once from a Render shell.
* In production `SECRET_KEY` must be a strong secret (the app refuses to start with the dev default).

## Known limits (decisions for you before go-live)

* **Password-reset email/SMS is not wired up.** The reset token is generated and logged in non-production only; plug a mail or SMS provider into `auth_service.forgot_password`.
* **Offline support is partial.** Intake and delivery actions made without a connection are queued on the phone and replayed with the same idempotency key. There is a web manifest but no service worker, so the app shell itself is not cached offline.
* **Rate limiting and lockout are in memory**, which is correct for one API instance. For several instances move `core/ratelimit.py` to Redis.
* **Notifications use polling** (20 s bell, 15 s dashboard), as the spec allows, not SSE.
* **Product images** are URLs; there is no upload endpoint.
* **Payments, M-Pesa and eTIMS are out of scope** (the spec treats them as future work). Prices are shown but payment is arranged offline.
* **The React front end has been compiled and the API exercised end to end over HTTP, but the screens were not click-tested in a browser.** Expect small UI fixes.
* Nairobi time: timestamps are stored in UTC and shown in East Africa Time; tender dates are entered as EAT.
* Replace the placeholder contact details in `sawich-web/src/pages/public.jsx`.
