# 0113. Putting the coding guideline into practice

- Date: 2026-12-13
- Status: accepted (owner, 13 Dec 2026, project thread "Apply Clean Code guidelines to RowFrog": "Adopt all four layers", agreed with the Pi project in the shared guideline doc)
- Where: `CLAUDE.md`, `.github/pull_request_template.md`, `.github/workflows/pr-rules.yml`, `scripts/check_pr_rules.py`, `scripts/lint_counts.py`, `testdata/lint-counts.json`

## Decision

The guideline (decision 0112) works in four layers:

1. **One source.** The shared guideline is the master; `docs/coding-guideline.md` is this repository's copy and follows changes to the common part within a week.
2. **Every session reads the rules.** `CLAUDE.md` at the top of the repository holds the short version, so each session starts with it.
3. **CI checks what must never slip, and counts the rest.**
   - Hard gate `PR rules`: a PR has no personal data (no hidden comment, no "Requested by" line, no e-mail address other than the project's, no @-mention outside code, no assignee, no review request), and every commit has the project's git identity. It runs again when the PR text is edited. The check names no person: everything not allowed fails.
   - Readability counts: ruff's complexity (C901), too-many-arguments (PLR0913), likely-bug (B) and simpler-form (SIM) findings in `backend/` and `scripts/` may shrink, never grow (`testdata/lint-counts.json`, 243 findings on 13 Dec 2026). A fix lowers the stored count.
4. **People check the rest.** The PR template has five tick boxes; the code is reviewed against the guideline every three months; the findings tables in the shared doc are the backlog.

## Why

Rules only in a chat are forgotten by the next session; the hidden attribution line slipped into PRs more than once (for example 11 Dec 2026), and nothing caught it. A gate catches it within a minute of the PR being opened or edited. Counting readability findings instead of failing on them lets the code improve step by step without one large clean-up PR.

## Turned down

- Only CLAUDE.md and reviews: the slips that can't be undone would still go unseen.
- Failing on every readability finding at once: 243 findings would block every PR.
