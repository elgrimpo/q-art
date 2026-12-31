# HD checkout and payment recovery

QRCOD-62 and QRCOD-63 share one reservation on the image. A separate record in `QART.unlock_orders` survives deletion. Its unique MongoDB `_id` is the Stripe Checkout Session ID.

## Before enabling checkout

1. Rehearse on a disposable database with Stripe test credentials, staging-only storage and a stub HD provider. Install the pinned Python dependencies, including stripe 17.2.0. Verify `FRONTEND_URL`, `STRIPE_UNLOCK_PRICE_ID`, `STRIPE_API_KEY` and `STRIPE_ENDPOINT_SECRET` belong to the same environment. Confirm the API can create, read and update the new collection. The reconciler needs access to both collections.
2. Configure the signed snapshot webhook at `/api/stripe-webhook` for `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed` and `checkout.session.expired`. Check [webhook delivery and retry behavior](https://docs.stripe.com/webhooks). Check failed deliveries in Stripe even when the local queue is empty.
3. Pause new checkout with `QART_HD_PROVIDER=paused` and suspend deletion during cutover. Leave webhook delivery enabled. Old instances never saved open session IDs. Find pre-cutover HD sessions in Stripe, let them finish or [expire open sessions](https://docs.stripe.com/api/checkout/sessions/expire), and account for every delayed payment before reopening. Verify existing paid images and pending purchases. There is no automatic backfill of historical payments. A legacy receipt without a matching owner or with a conflicting reservation goes to review.
4. Retire old API instances and deploy the matching UI and API together. Check both gallery and detail views before restoring deletion and the selected HD provider. For rollback, pause intake again and preserve these webhook, reservation, deletion and ledger checks. Follow the [HD recovery guide](qrcod-24-runware-cutover.md) for provider changes.

## Verify in a sandbox

- Open checkout from two tabs, cancel and retry. Only one session should be payable. The cancel redirect leaves it resumable. After confirmed expiry a new attempt should work. A request interrupted before saving the ID uses the same [idempotency key](https://docs.stripe.com/api/idempotent_requests) and parameters after its 45-second lease ends. An unpublished attempt can be replaced after the fixed one-hour expiry.
- Complete a delayed checkout. While settlement is pending, owner and admin deletion and a second purchase must fail, even past the original expiry. Verify a signed failure releases only the matching session. On success, verify the owner can finish HD without another payment. Replay the events in a different order.
- Close the tab before returning from payment. Reopen the image via My Codes. Simulate an HD error, retry preparation, verify the private download and delete the image. The paid record should remain fulfilled after webhook replay. A late payment for a deleted image must enter review without recreating content.
- Interrupt database access before and after recording a payment. Expect a non-success webhook response, then replay the signed event after recovery. Confirm one order per paid session. Check the local [release tests](qrcod-54-release.md) for the same races with fake Stripe requests and temporary MongoDB.

## Reconcile interrupted writes

From the repository root, activate the application virtual environment and confirm the intended `MONGO_URL` in a secure shell. The script always uses database **QART**. Run the counts-only check first.

```sh
python3 -m api.scripts.reconcile_unlock_orders
```

The report scans outstanding orders. The fulfilled count shows repairs made during this run. To repair interrupted database writes, run the following and repeat the counts-only check.

```sh
python3 -m api.scripts.reconcile_unlock_orders --apply
```

| State | Action |
| --- | --- |
| `reconcile` | Payment was recorded before binding finished. Apply retries the conditional image update and queues a conflict for review. |
| `pending_hd` | The image is paid. The owner can retry preparation. Apply recognizes an already published image or flags a missing one. Investigate persistent failures with the HD recovery guide. |
| `review` | An operator must compare the session, payment intent, amount, payer, image binding and delivery history in restricted systems. Verify any prior refund. Arrange verified delivery or an authorized refund and record the outcome in the restricted support record. Never restore deleted art or automatically transfer a purchase. |
| `fulfilled` | HD publication was recorded. No fulfillment retry is needed. |

The script only uses MongoDB. It cannot discover an event lost before the first write. Compare outstanding payments and failed webhook deliveries in Stripe and resend missing events to the verified endpoint. The script never starts a render, creates a charge, issues a refund or resolves manual reviews. Keep payment identifiers, provider payloads, artwork and credentials out of logs and tickets.
