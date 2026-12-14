# 0092. A new logic file comes with its tests

- Date: 2026-12-04
- Status: accepted (plan row 17, second half; combined test plan agreed by the owner 30 Nov 2026)
- Where: `scripts/check_new_code_tests.py`, CI job `new-files` (pull requests only).

## Decision

- A PR that adds a code file (backend package, scripts, Cloudflare Workers, website JavaScript, app and widget Swift) fails the `new-files` job unless a test file of the same part names it: its file name without the extension or, in Swift, a type it declares, as a whole word.
- Not counted: `__init__.py`, the research scripts coverage leaves out (`backend/pyproject.toml`), vendor folders, tests, and Swift files that declare a SwiftUI View (row 20 moves logic out of views one file at a time).
- A file that needs no test says why in a line `No test needed: <reason>` near its top. The reason shows in the run summary, so the exception stays visible.
- Only added files count: the files that were there on 4 Dec 2026 are covered by the floors (0091) and the plan's test rows. `--all` lists them (28 then, mostly CI gate scripts: plan row 1).

## Why

The floors (0091) catch a drop in the total, but a small new file without tests barely moves a large total. Naming the file in a test is a cheap, language-independent sign that someone wrote one.

## Turned down

- Changed lines at least 80 % covered (diff coverage): needs per-line coverage from every part (pytest, Node, V8 browser, xccov) mapped to the diff. Planned as a later step, backend and scripts first. Built for backend and scripts in 0117.
- A fixed test file name per source file: the tests are grouped by topic (TipPacingTests covers two files), so a name rule would force splits.
