# 0083. The website enforces its Content Security Policy

- Date: 2026-11-29
- Status: decided (owner, optimization map thread, 29 Nov 2026 19:27 CET (18:27 UTC): "Go" for checking the CSP reports and enforcing the policy; check on the live site by the owner 19:43 CET (18:43 UTC))
- Where: `web/functions/_middleware.js` (`CSP_ENFORCED`), `web/public/app/index.html`, `docs/handbook.md`.

## Decision

The policy in `CSP_SOURCES` goes out as `Content-Security-Policy` instead of `Content-Security-Policy-Report-Only`. The browser now blocks scripts, styles, pictures and requests from anywhere not listed.

In the same change, two console messages the check found:
- The manifest link carries `crossorigin="use-credentials"`. Browsers fetch the manifest without cookies otherwise, so the password lock answered 401 (4 errors in the console).
- `<meta name="mobile-web-app-capable">` goes next to Apple's older tag, which Chrome calls deprecated (2 warnings). The Apple tag stays for iOS.

## Why

The good-practice plan (12 Nov) said to enforce the policy after a few days without reports. The owner opened rowfrog.com in Chrome on the Mac with the console kept across pages and clicked through a club page, the lake map, radar, satellite and settings (29 Nov 19:43 CET). There was no "Report Only" line and no issue. The browser tests have enforced the same policy since #492 and passed 111 of 111 on 29 Nov.

## Turned down

- A report address (report-to) to collect reports from every visitor: the site has one user while it is in testing, and the browser tests already catch a missing source.
- Waiting for a check in Safari on iPhone and iPad: the policy is the same text for every browser, and the pages load the same sources there. If Safari shows a block, `CSP_ENFORCED = false` turns it back to Report-Only.
