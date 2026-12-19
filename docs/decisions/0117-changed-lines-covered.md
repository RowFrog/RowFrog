# 0117. Changed lines of a pull request are at least 80 % covered

- Date: 2026-12-14
- Status: accepted (plan row 17, last part; combined test plan agreed by the owner 30 Nov 2026)
- Where: `scripts/check_changed_lines.py`, step "Changed lines covered" of the `backend` job in `.github/workflows/ci.yml` (pull requests only).

## Decision

- In a PR, the changed lines in `backend/rowfrog/` and `scripts/` that the tests could run must be at least 80 % run by the backend tests. Otherwise the `backend` job fails, and its summary lists the lines no test ran.
- Only lines coverage measures count: statements, not blank lines or comments, and not tests or the research scripts that `backend/pyproject.toml` leaves out.
- Fewer than 10 counted lines: only reported, because a share of a handful of lines says little.
- A PR titled "Refactor: …, no behaviour change" is only reported. Tidying untested scripts should not require tests for old code first: #974 (zip strict) touched 41 such lines, 78 % covered.
- CI checks out the PR merged into main, so the diff against main (HEAD^1) has the same line numbers that coverage measured.

## Why

The floors (0091) watch the total, and 0092 asks for a test file for a new file. Neither notices new lines in an existing large file that no test runs. This check does, for the parts with per-line coverage.

## Turned down

- The same rule for the Workers, the website and the app now: their coverage tools give no per-line data in one shape yet. Backend and scripts first, as 0092 planned.
- A lower bar or no minimum line count: one untested line in a three-line fix would fail the job.
