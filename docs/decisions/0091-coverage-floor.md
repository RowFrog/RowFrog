# 0091. A coverage floor per part fails CI when coverage drops

- Date: 2026-12-03
- Status: accepted (plan row 17 of the optimization map, combined test plan agreed by the owner 30 Nov 2026)
- Where: `testdata/coverage-floor.json`, `scripts/coverage_summary.py --floor`, the coverage steps in `.github/workflows/ci.yml` and `website.yml`.

## Decision

- Each part has a floor, in percent of lines run by the tests: backend 92, scripts 34, Cloudflare Workers 83, website (unit and browser tests together) 78, iOS app (unit and tap tests together, the deciding job) 50. Set just below the totals of 3 Dec 2026: 92.5, 34.8, 83.8, 79.0 and 51.
- A job fails when its total is more than 0.5 points below the floor, so a small refactor that moves a few lines doesn't fail it. Both backend tables are written before the job fails.
- A PR that adds tests raises the floor to just below the new total. A floor is lowered only with a decision record saying why.
- No numbers (the tests did not run, the iOS tap tests failed) means no check: the failed tests already fail the job.

## Why

The numbers were information only, so coverage could drop unnoticed. A floor keeps what the tests reach today and makes every drop a visible choice.

## Turned down

- One floor for everything: the parts differ too much (scripts 35 %, backend 92 %).
- A floor on the iOS unit tests alone: the app is judged by unit and tap tests together.
- The website's Node table: it counts blank and comment lines and leaves out the browser tests.
- Still to come (row 17's second half): a new logic file comes with its test file (0092), and changed lines at least 80 % covered (0117).
