# QRCOD-55–57 rollout

Deploy Next.js and FastAPI together. Old clients use a different gallery contract.
The application changes do not alter bucket policies, purge caches or modify existing rows.

## Read access

| Viewer | Gallery and detail | Original |
| --- | --- | --- |
| Anonymous or another user | Explore and style examples require both explicit sharing and selection by an admin. A shared detail link works without selection. | None |
| Guest owner | Own saved previews and generation results. Sign in to transfer ownership and manage sharing. | Only an existing purchase on that identity |
| Member owner | My Codes, private detail, prompt, destination and purchase status. Only the owner can publish or withdraw. | Authenticated download after unlock |
| Administrator | Separate browse scope, preview and limited diagnostics. Selection cannot grant consent. | Explicit admin download, including locked records |

Public responses include the image ID, preview route, dimensions, style title, structural score, hero and sharing flags, like count and the viewer's own like state. The QR itself can reveal its destination. Sharing excludes the prompt, destination text, owner ID, liker identities, job data, purchase status and original. Withdrawing clears both curation flags and denies subsequent public reads. Copies already saved by third parties cannot be recalled.

## Migration and release checks

1. Complete the [account migration, public asset inventory and private storage checks](qrcod-54-release.md). Verify staging before production.
2. Replace old application instances and purge any cached gallery JSON, rendered pages, image optimizer output and CDN objects. The bundled Next optimizer is disabled because it can forward cookies to local image routes and cache the result by URL. Assess marketing image sizes before enabling a separate public-only optimizer.
3. The session codec rejects old member cookies. Members must sign in again. Legacy guest cookies retain only the immutable guest ID and receive fresh guest claims. Keep the current NextAuth secret for guest continuity. Allow pre-release backend tokens to expire (five minutes) after retiring old instances, or rotate the shared backend signing secret on both services together.
4. The migration runs on read. Only an explicit Boolean `is_shared: true` grants publication. Missing or false values stay private, even on featured, hero and purchased records. Leave prior purchases, object keys and ownership unchanged. Existing public links and Explore entries remain unavailable until owners opt in. No bulk consent backfill is needed.
5. In staging, test an owner, a separate account, a guest, an administrator and a signed-out visitor. Verify social cards and Explore before sharing, after sharing and after withdrawal. Confirm previews use the watermarked bucket, owner HD uses authenticated downloads and both legacy and versioned purchases work. Check no-store headers and verify that object paths never reach page data. Follow the [HD recovery runbook](qrcod-24-runware-cutover.md) for provider changes.

## QRCOD-90 public assets

Serve the approved stock photos, example QR codes and catalog thumbnails from
`public/marketing`. The Generate page and default social card use the same
watermarked catalog file. These copies remain public independently of Explore.
Remove a static copy from the release and its references if it must be retired.
Never copy newly featured images to this directory automatically.

Explore serves watermarked previews through the application. For this cutover
the operator approved the existing 86 featured entries on their own account.
Check the reviewed ID set, owner, preview paths and missing sharing values before
recording that decision. Never infer consent from a featured flag or overwrite
a withdrawal. Verify the public gallery and catalog before blocking S3 reads.

Use the [runtime IAM policy](qrcod-90-app-s3-policy.json) for the application.
Use a separate administrator for bucket configuration and storage audits.
Keep all four S3 Block Public Access settings enabled on both buckets.

## Rollback

Keep the access checks and storage restrictions in place. If necessary, temporarily disable public galleries, sharing and public preview reads while restoring the affected component. Avoid restoring the old serializers or accepting retired member cookies. Preserve sharing decisions and existing payment and HD records.
