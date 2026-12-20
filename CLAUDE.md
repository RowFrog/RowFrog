# Working on RowFrog

Rules for every session (Claude or person) that changes this repository.

## Before writing code
- Read `docs/coding-guideline.md`. It applies to new and touched code.
- Owner decisions live in `docs/decisions/` (one file per decision, row in its README).
- Clean-up of untouched code goes in its own PR titled `Refactor: …, no behaviour change`.
- The app leads, the website follows: an app text or feature change needs its web side.

## Git and PRs
- Author and committer of every commit: `RowFrog <344322998+RowFrog@users.noreply.github.com>`.
- No personal data in PRs, issues, commits or comments: no names, logins or e-mail
  addresses of people, no hidden HTML comments, no "Requested by" line, no assignee,
  no review request, no @-mentions. Only the Claude Code footer and session link may stay.
  The `PR rules` workflow checks this on every PR.
- Never name the Pi's private repositories here; say "the Pi's script folder".
- Fill in the PR template's tick boxes honestly.

## Checks
- Any red CI job, even one that turns green on a re-run, needs the owner's OK before merging.
  "Green" means every check passed and the PR is mergeable.
- Tests use the offline test kit. Live services stay off unless the owner approves each case.
- A new logic file comes with its tests (decision 0092); coverage may not drop below
  `testdata/coverage-floor.json` (decision 0091).
- Changed backend and script lines of a PR are at least 80 % covered; `Refactor:` PRs only
  get the report (decision 0117).
- Readability counts in `testdata/lint-counts.json` may shrink, never grow (decision 0113).

## Facts
- Check, don't guess: every status names its source (log line, file and time, link);
  otherwise say "assumption" or "unclear". Report only what has finished.
- Times for the owner: German time first, UTC in brackets.
