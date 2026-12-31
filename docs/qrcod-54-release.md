# QRCOD-54 release checks

These steps cover the [identity and media changes](qrcod-55-57-privacy.md), account keys, login codes, test isolation, the public asset split and [checkout and payment recovery](qrcod-62-63-checkout.md). Keep Next.js and FastAPI on matching versions. Complete a staging rehearsal before production. Never run the generation worker against an existing database as a test.

## Verify the branch locally

Use Python 3.11 with the root requirements in a virtual environment, Node dependencies from `npm ci`, and `mongod` on PATH.

```sh
python3 -m pytest api/tests -m "not e2e"
python3 -m pytest api/tests/e2e -m "e2e and not runware" --timeout=30
npm run lint
npm run test:frontend -- --runInBand
node scripts/check-signing-boundary.mjs
NEXT_PUBLIC_BACKEND_URL=http://127.0.0.1:1 NEXTAUTH_URL=http://localhost:3000 NEXTAUTH_SECRET=build-only-placeholder GOOGLE_CLIENT_ID=build-only-placeholder npm run next-build
```

The signing check expects Next to reject a client import. Tests override application credentials and disable dotenv. Each Mongo test starts a temporary server. CI sets `QART_TEST_MONGO_PORT` to the port of its disposable loopback service and drops a random database per test. No application database is needed. The test suite fails if MongoDB is unavailable.

The billed smoke test is excluded from default collection. It requires explicit `--run-paid-generation`, the `runware` marker selection, a separate `QART_TEST_RUNWARE_KEY` and a local mongod. CI and inherited database or bucket targets are refused. It uses the real provider with mocked object storage. Keep it separate from release verification.

## Prepare accounts before enabling sign-in

1. Confirm the intended database host in a secure shell. The application uses **QART** regardless of the URI database name. Take a restorable snapshot. Run `python3 -m api.scripts.migrate_email_keys` with the target MONGO_URL for a counts-only preflight. The key trims whitespace and lowercases the complete verified email. No alias, dot or plus-address rules apply.
2. Stop on invalid accounts, conflicting keys or duplicates. Resolve identity and ownership with the account owner before any consolidation. The script never merges users, moves purchases or changes stored email addresses.
3. Pause account writes and retire old writers. Rerun the preflight, then run `python3 -m api.scripts.migrate_email_keys --apply`. Repeat the dry run and expect zero missing keys. Verify the unique `users.email_key` index named `unique_verified_email`. The migration is resumable. Empty development databases initialize on first login. Existing databases without the index refuse account bootstrap.
4. Check Google and email sign-in, a mixed-case returning user, guest transfer, private artwork and a prior purchase. The new `login_code_state` collection replaces `login_codes`. Pending old codes require a fresh request and the rolling quota starts fresh at cutover. Allow the old ten-minute codes to expire with old sign-in routes disabled. A new challenge lasts ten minutes, allows five guesses, and shares a rolling limit of five sends per hour with a one-minute cooldown.
5. For rollback keep the new key, unique index and ownership checks. Disable sign-in while repairing a failed migration. Reverting to a writer that omits the key can strand accounts. Preserve guest cookies and verified purchase records.

## Separate public content and private storage

The app serves 36 placement photos and 13 watermarked QR AI samples from `public/marketing`. The inventory test compares these files with the static catalog. The Generate hero and social card reuse a floral sample. Nine named styles use matching gallery samples. Papercut, Ghibli and Cyberpunk use their placement photos pending review of the former thumbnails. The 14 former originals are excluded. No generated object is copied automatically. Treat every new public file as permanent publication and confirm rights and destination before adding it.

1. Provision two **separate** staging buckets in us-west-1. Set both `QART_ORIGINAL_BUCKET` and `QART_PREVIEW_BUCKET` for the application and checks. Omitting both selects the existing production pair. Restrict staging permissions to the staging pair. Confirm the database and all provider credentials are staging-only.
2. With an audit identity, run `python3 -m api.scripts.check_image_storage`. This is read-only and checks the four bucket block flags, bucket policy status and bucket group grants. Review effective policies, access points, object ACLs, IAM grants, account restrictions, custom domains, CDN origins and signed URL paths separately. See [AWS Block Public Access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html).
3. Verify all static marketing assets, styles, use cases and the social card signed out. Deploy the matching API and frontend together, drain old instances and invalidate cached pages, JSON, old optimizer results and CDN copies. Confirm all four block settings are enabled on both private buckets. Resolve any remaining public grants. Repeat the audit. Keep production changes behind staging sign-off.
4. In staging with the application role run `python3 -m api.scripts.check_image_storage --staging-objects`. It writes random bytes to fresh synthetic keys in the original, versioned HD and preview layouts, checks signed reads and unsigned AccessDenied responses, and requests cleanup in a finally block. It refuses the default production buckets. Confirm no synthetic objects remain, including versions after interruptions. A versioned bucket requires permission to remove the specific test version. Review any nonzero exit before continuing.
5. Follow the [access matrix](qrcod-55-57-privacy.md) and [HD rollback checks](qrcod-24-runware-cutover.md). Verify generation, deletion, legacy and versioned purchases, admin access, sharing withdrawal, direct denial and private no-store media with synthetic fixtures. Repeat approved read-only checks after release. Roll back to the last private build or suspend gallery and media access. Keep storage private and the static asset bundle available throughout.

## Evidence remaining

Record environment, build, UTC time, audit results, access matrix outcomes, invalidation completion and rollback rehearsal. Omit object keys, credentials, artwork, email addresses, URLs and raw provider responses.

| Check | Staging | Production |
| --- | --- | --- |
| Account preflight and migration | Pending | Pending |
| S3 and CDN review, direct access denial and cleanup | Pending | Pending |
| Checkout cutover, delayed payments and recovery | Pending | Pending |
| Signed-out assets, sharing and paid downloads | Pending | Pending |
| Old instances retired, caches purged and rollback checked | Pending | Pending |
