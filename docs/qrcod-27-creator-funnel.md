# QRCOD-27 Creator funnel

The [Nov 27–Dec 24, 2026 Amplitude baseline](https://app.amplitude.com/analytics/qrai/chart/new/txqpeu6o) shows 38 unique page viewers, 2 who triggered generation, and no observed preview, unlock, checkout, purchase or download in that ordered 24-hour funnel. The query excludes users tagged as internal. The baseline was collected before job outcomes and successful HD downloads were instrumented.

## Tracking contract

| Event | When it fires |
| --- | --- |
| [Amplitude] Page Viewed | Client route change with an allowlisted route template |
| Generate Image | The main Generate button submits the form |
| QR Generation Submission Unconfirmed | The browser could not confirm acceptance |
| QR Generation Started | The backend accepts and persists a new job |
| QR Generation Retried | Runware reconciliation, accepted Retry Save or a new job linked to a prior job |
| QR Preview Visible | The staged or saved watermarked preview paints in the viewport of a visible tab |
| QR Generation Settled | The job saves successfully or reaches a final failure, including expiration of the Retry Save window |
| Unlock Image Clicked, Checkout Started, Purchase Completed | The creator requests unlock, Stripe returns a checkout session, and the app returns an unlocked image, respectively |
| Download Image, Download Image Failed | The app retrieves the owner's unlocked PNG and hands it to the browser, or the request fails |

Job events carry the job ID, provider, style and entry page. Settled jobs include the outcome, elapsed server time and the app's score band. Previews include the score band and click-to-preview duration from the browser's monotonic clock. Timing is available when the document that submitted the job is still open. Purchases and downloads link to the original job when the image has a generation job ID. Prompts, QR destinations, Stripe session IDs, and asset URLs are excluded from these event payloads.

The backend commits the start and terminal events with their job transitions. It sends them to Amplitude HTTP V2 with stable insert IDs and persists pending deliveries until acknowledged or the job's 24-hour retention expires. A duplicate generation request uses the existing job ID. A recoverable storage failure can still reach one terminal outcome after the creator retries or the recovery window expires. The browser emits at most one preview milestone per job and sends a stable insert ID.

## Rollout and reporting

Use the same Amplitude project for browser and server events. The backend uses the existing NEXT_PUBLIC_AMPLITUDE_API_KEY when it is available at runtime, or AMPLITUDE_API_KEY when configured. On staging, use the staging project key and Stripe test mode. Production charts should require traffic_type = production for every step and exclude users with is_internal = true. On a production-host QA browser, open a page with ?internal=1 before testing to tag the browser.

Save a 24-hour, ordered acquisition funnel with Page Viewed → QR Generation Started → QR Preview Visible. Save a separate 24-hour ordered funnel from Started → Preview Visible → Unlock Image Clicked → Checkout Started → Purchase Completed → Download Image, holding job_id constant. Use Starts and Settled grouped by outcome to report job completion independently of visibility. A staged preview can paint before final save. Include accepted, completed, failed and still-open jobs, completion rate, p50 and p95 click_to_preview_ms, successful download events, and unique downloading jobs in the scheduled weekly Review QR-AI growth brief. Flag partial rollout coverage and immature cohorts. The brief can query the same event sequences directly while a saved chart is pending.

Amplitude has the baseline draft. Saving the production funnels and reporting on release data require the first ingestion of the new events and properties.

## Local verification

- Desktop Chrome and a Pixel 7 mobile profile completed generation, displayed the preview and the app score, paid through Stripe Sandbox, unlocked the image, and downloaded a 2048×2048 PNG. The fixture used local MongoDB, simulated Runware, storage and upscale responses, and captured analytics locally.
- Mobile touch submission could not be verified. In both iPhone 13 and Pixel 7 browser emulation, the hosted Stripe Pay button stayed outside the viewport after the card fields were filled and the runner attempted to scroll it into view. Keyboard submission completed the Pixel 7 run.
- Each verified journey captured one of each expected milestone after Amplitude insert-ID deduplication. Browser and server shared the job and device IDs. Captured payloads excluded the test prompt, QR destination, and checkout session ID.
- Local verification passed 234 backend tests, 272 frontend tests, and frontend lint. Production ingestion and rollout are pending.
