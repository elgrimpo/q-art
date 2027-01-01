# `api/` — FastAPI backend

Async FastAPI app. See the repo-root `codebase/CLAUDE.md` for the overall architecture and the generation pipeline. This file covers backend-local conventions and gotchas.

## Layout

- `main.py` — the FastAPI app + **every route definition**. Routes are thin: they parse params and immediately delegate to a controller. No business logic here.
- `controllers/` — all logic lives here, one module per domain (generate, images, users, payment). See `controllers/CLAUDE.md`.
- `utils/` — pure helpers: img2img request building, watermarking, credit math, query building. See `utils/CLAUDE.md`.
- `schemas/schemas.py` — all Pydantic models (`User`, `UserAuth`, `ImageDoc`, `ControlNet`, `PaymentHistory`, …).
- `scripts/` — one-off maintenance/eval scripts. **Not part of the request path**; don't import app code expecting them to be wired in. (Cleanup tracked in SCRUM-47.)
- `tests/` — use `python3 -m pytest api/tests -m "not e2e"` in an isolated environment. See [release checks](../docs/qrcod-54-release.md) for disposable MongoDB tests.

## Conventions & gotchas

- **Add a route → add it in `main.py`, put logic in a controller.** Keep the route signature flat (FastAPI query/path params); don't grow logic in `main.py`.
- **Clients are module-level and duplicated per controller.** Each controller file re-creates its own Motor (`AsyncIOMotorClient`) and `aioboto3` session at import time. There is no shared db module. If you change connection setup, you must change it in each controller (`generate_`, `images_`, `users_`, `payment_controller.py`).
- **DB is always `QART`; collections `users` and `images`.** Accessed as module globals `db`, `users`, `images`.
- **Mongo `_id` handling:** controllers convert `ObjectId` → `str` before returning, because Pydantic models expose `id` via `Field(alias="_id")` with a `BeforeValidator(str)` (`PyObjectId`).
- **Env vars actually used by the backend** (note: some names differ from older docs):
  `MONGO_URL`, `SESSION_SECRET_KEY`, `RUNWARE_KEY`, `S3_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `STRIPE_API_KEY`, `STRIPE_ENDPOINT_SECRET`, `FRONTEND_URL`. Set `QART_HD_PAUSED=1` to pause new checkout and pending HD preparation.
- **S3 buckets** default to the existing production pair. Override both together in staging. Public marketing files live under `public/marketing`.

## Authentication and access

Next.js signs short-lived backend tokens. Check service or user scope in FastAPI. Resolve verified members by the unique email key and guests by the session subject. Enforce ownership and admin access on the server. Treat browser data as untrusted. See the [access matrix](../docs/qrcod-55-57-privacy.md) and [migration guide](../docs/qrcod-54-release.md).
