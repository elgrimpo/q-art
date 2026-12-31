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

1. Inventory approved marketing assets separately. The style catalog, Generate page, default social card and use-case examples reference the same buckets as generated files. Move approved public assets to a dedicated public origin or explicitly isolate them from generated objects. Verify the app role can read both private buckets. Verify anonymous access is denied for synthetic original, versioned HD and watermarked objects in staging. Do not grant public access to a whole bucket to restore a marketing asset.
2. Replace old application instances and purge any cached gallery JSON, rendered pages, image optimizer output and CDN objects. The bundled Next optimizer is disabled because it can forward cookies to local image routes and cache the result by URL. Assess marketing image sizes before enabling a separate public-only optimizer.
3. The session codec rejects old member cookies. Members must sign in again. Legacy guest cookies retain only the immutable guest ID and receive fresh guest claims. Keep the current NextAuth secret for guest continuity. Allow pre-release backend tokens to expire (five minutes) after retiring old instances, or rotate the shared backend signing secret on both services together.
4. The migration runs on read. Only an explicit Boolean `is_shared: true` grants publication. Missing or false values stay private, even on featured, hero and purchased records. Leave prior purchases, object keys and ownership unchanged. Existing public links and Explore entries remain unavailable until owners opt in. No bulk consent backfill is needed.
5. In staging, test an owner, a separate account, a guest, an administrator and a signed-out visitor. Verify social cards and Explore before sharing, after sharing and after withdrawal. Confirm previews use the watermarked bucket, owner HD uses authenticated downloads and both legacy and versioned purchases work. Check no-store headers and verify that object paths never reach page data. Follow the [HD recovery runbook](qrcod-24-runware-cutover.md) for provider changes.

## Rollback

Keep the access checks and storage restrictions in place. If necessary, temporarily disable public galleries, sharing and public preview reads while restoring the affected component. Avoid restoring the old serializers or accepting retired member cookies. Preserve sharing decisions and existing payment and HD records.
