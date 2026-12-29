# `api/controllers/` — request logic

One module per domain. Routes in `api/main.py` call these. Each function is `async` and raises `HTTPException` on failure (FastAPI turns it into the HTTP response).

## Modules

- `runware_jobs.py` queues renders, polls Runware, scores and watermarks images, uploads both variants to S3, and publishes the Mongo image record.
- `images_controller.py` — CRUD + listing: `get_images()` (paginated/filtered/sorted), `get_image()`, `create_image_doc()`, `update_image()`, `upload_image_to_s3()`, `delete_image()`, `toggle_like()`.
- `users_controller.py` — `get_user_info()`, `authenticate_user()` (upsert on login, transfers guest images), `increment_user_count()` (usage counters + credit decrement), `add_user_payment()`.
- `payment_controller.py` — `create_checkout_session()` (Stripe Checkout) and `stripe_webhook()` (grants credits on `checkout.session.completed`).

## Patterns

- **Error handling idiom:** inner `try/except` per stage raising a specific `HTTPException`, wrapped in an outer `try` that re-raises `HTTPException` and converts anything else to a generic 500. Follow this shape for new code.

## Gotchas — read before editing

- **Error paths must `raise HTTPException`, never `return (dict, int)`** — FastAPI ignores the int and serializes the tuple as a 200-OK array, so error responses look successful. `toggle_like` used to do this; fixed in QRAI-42.
- **`get_user_info` and several handlers leak `str(e)`** to the client and use `print()` for logging (SCRUM-46). Prefer generic client messages + real logging.
- **Stripe webhook trusts client-supplied `credit_amount`** (passed through checkout metadata) and always returns 200 with no idempotency (SCRUM-35, SCRUM-36). Any change here is payment-critical — see epic SCRUM-28.

No auth layer exists; treat `user_id`/`email` args as untrusted (epic SCRUM-27).
