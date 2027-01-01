# QRCOD-24 Runware cutover and recovery

## Deployment

Previews use Runware with the versioned recipe allowlist in
`api/config/runware-recipes.json`. Set `RUNWARE_KEY` or `RUNWARE_API_KEY` on
the backend. Keep dedicated keys per environment. Stripe, MongoDB and the
original and watermarked S3 buckets remain application dependencies.

Runware serves previews and paid HD. Rehearse the QRCOD-91 cutover with a
Runware key, Stripe test mode, and isolated MongoDB and S3. Test a pending
paid order, an existing Runware task and downloads for both old and new
purchases. Retire old API instances before removing the former HD selector
and fal credentials from deployment configuration. Check other consumers
before revoking credentials. If HD must stay paused across deployment, apply
`QART_HD_PAUSED=1` to the new release before serving traffic. This stops new
checkout and pending preparation while signed webhooks and prior downloads
remain available.

Runware Real-ESRGAN `runware:504@1` returns a 4× lossless PNG. The adapter
validates provider output and resamples the normal 768 px original to a
2048 × 2048 PNG. The worker uses an owner-scoped MongoDB lease and a durable
Runware UUID. After verifying the versioned S3 object, it publishes the new
URL and dimensions. Legacy unlocked records keep their in-place S3 path.
The same owner-only download endpoint serves both. Historical Iterate uses
the current style with the same available ID or exact recorded title. Images
without a current match require a style choice. Preserve original style,
provider and recipe fields in MongoDB.

## Recovery and operations

- For a Runware preview outage, set `QART_PREVIEWS_PAUSED=1` to stop new
  requests. Existing jobs and save retries can continue. Record the release,
  decision time, operator and affected job counts. Clear the setting after
  verifying a synthetic preview and its final save.
- For an HD outage, set `QART_HD_PAUSED=1` and keep the version-aware
  download routes serving existing purchases. Resume after checking
  Runware and storage with a synthetic order. Pending orders keep their
  payment and any existing Runware task UUID.
- For an interrupted paid export, retry preparation on the image page.
  Reconcile its `hd_task_id` in Runware and check the versioned S3 object and
  MongoDB `unlock_pending` field. A retry uses the same UUID and reuses a
  verified stored result if publication was interrupted. Outside the
  one-minute ambiguous submission recovery window, reconcile the original
  UUID with the provider before an operator authorizes a new attempt.
  Verify the workspace's UUID deduplication and inline result retrieval
  windows in staging. Preserve the Stripe payment and never ask the
  customer to pay again for recovery.
- Remove a style from the bundled recipe allowlist and the generation
  picker in the same release. Keep historical image metadata, thumbnails
  and downloads. Verify already accepted jobs still have their saved recipes.
- The deployment operator owns provider keys, balance alerts, spend reviews
  and the pause controls. Before opening traffic, record a named owner,
  alert destination and threshold, approved cost limits, and a review date
  in QRCOD-39. Check Runware preview and HD spend separately. Monitor
  pending Stripe purchases, storage failures and retry age, even when
  generation is paused.

## Retirement evidence

The current repository has no Novita or Modal runtime route, worker,
container or package. The checked-in deployment starts the Next.js frontend
and FastAPI backend on one Heroku web dyno type. The Runware reconciler runs
in FastAPI. The fal HD rollback route and SDK are retired from the application under QRCOD-91.
Old plans and benchmark artifacts are historical evidence. A source audit alone cannot establish which external resources
or credentials other services still use.

Before retiring provider resources, record the live Heroku config variable
names and deployed revision, worker and scheduler inventory, external model
storage, provider requests and invoices, other consumers, and outstanding
jobs and Stripe purchases. Reconcile pending preview saves and HD payments
before changing credentials. With retirement approved, disable each unused
endpoint or worker, verify recovery and prior-purchase downloads, observe
traffic and billing over the agreed window, then revoke unneeded keys and
remove dependencies and resources. Keep provider evidence under the
project retention policy. Record the owner, actual retained costs and next
review date in the ticket.

Heroku CLI access returned an expired OAuth token. Live routes, work queues,
credential consumers and billing could not be checked from this workspace.

The local Stripe replay and concurrent HD recovery checks use isolated
MongoDB and simulated provider/storage failures. One live synthetic Runware
request returned a 2048 × 2048 PNG in 9.83 s at a reported provider cost
of $0.0006. In a second synthetic comparison both providers produced a
2048 × 2048 PNG with app structural score 100/100. Runware took 21.41 s
at a reported $0.0006 and fal took 21.76 s. The fal response did not report
a per-task cost. QRCOD-23's
commercial review, representative quality comparison, staged Stripe/S3
verification and production observation remain release gates.

[QRCOD-23](https://biedermannchris.atlassian.net/browse/QRCOD-23) ·
[QRCOD-39](https://biedermannchris.atlassian.net/browse/QRCOD-39) ·
[Runware Real-ESRGAN](https://runware.ai/docs/models/real-esrgan) ·
[Upstream Real-ESRGAN license](https://github.com/xinntao/Real-ESRGAN/blob/master/LICENSE) ·
[Runware task recovery](https://runware.ai/docs/models-api/task-polling)
