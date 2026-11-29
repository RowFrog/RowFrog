# 0078. The Worker tags /v1 files with R2's own tag

- Date: 2026-11-29
- Status: decided (owner, language and speed research thread, 29 Nov 2026 14:12 CET (13:12 UTC): "C: does it break or hurt when we fix it? If not, I would fix it to have head room later when we need it.")
- Where: `cloudflare/usage/src/index.js` (`fromBucket`, `bucketTag`), `cloudflare/tests/usage.test.mjs`.

## Decision

A `/v1/` file from the R2 bucket gets the ETag `W/"rf2-<R2 etag>"`. R2 keeps that tag for every object (the MD5 of its bytes for a normal, single-part upload, which is how the Pi uploads), so a file whose bytes did not change keeps its tag when a publish uploads it again. When the app sends `If-None-Match` with an `rf2-` tag, the Worker asks R2 with `onlyIf: { etagDoesNotMatch }`: an unchanged file comes back without its body and the Worker answers 304 without reading it. Files from the GitHub fallback keep the content tag `W/"rf-…"` as before.

## Why

The speed review of 29 Nov 2026 found that the Worker read every file in full and hashed it (SHA-256) on each request, also for a 304. Measured, that cost at most 0.34 ms CPU per file today (largest published file 354 KB), so it was not urgent; the owner chose to fix it for head room when files or traffic grow.

## What changes once

The tag text changes from `rf-` to `rf2-`, so every app and browser downloads each file one extra time after the deploy; after that 304s work as before.

## Turned down

- Leaving the SHA-256 tag (works, but reads and hashes the whole file for every request).
- Storing our own hash as R2 custom metadata (needs a change on the Pi's upload; R2's etag already does the job).
