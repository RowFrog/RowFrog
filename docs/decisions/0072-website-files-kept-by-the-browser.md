# 0072. The browser may keep the website's files, but asks each time

- Date: 2026-11-29
- Status: decided (owner, language and speed research thread, 29 Nov 2026 01:45 CET (00:45 UTC): "D) Do it.")
- Where: `web/functions/_middleware.js` (`guarded`), `web/tests/middleware.test.mjs`.

## Decision

Every reply behind the website's password says `Cache-Control: private, no-cache` instead of `private, no-store`. The browser keeps its copy of the scripts, styles and Leaflet, and asks for each one again on every load. Cloudflare Pages answers "304 Not Modified" while the file is unchanged ([Serving Pages](https://developers.cloudflare.com/pages/configuration/serving-pages/): Pages sends an ETag on every 200 and answers a matching If-None-Match with 304). Every request still goes through the password check, so the lock holds as before, and no shared cache keeps a reply (`private`, `Vary: Cookie, Authorization`).

## Why

The speed review of 29 Nov 2026 found that each visit downloaded about 310 KB (compressed) of the site's own files again, because `no-store` lets the browser keep nothing.

## Turned down

- A long `max-age` for the files: a deploy would then not reach a browser at once, and a locked-out browser could still show its kept copy.
- Leaving `no-store`.
