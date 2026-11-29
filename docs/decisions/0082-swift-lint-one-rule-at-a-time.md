# 0082. Swift lint fails CI one rule at a time

- Date: 2026-11-29
- Status: decided (owner, optimization map thread, 29 Nov 2026 19:27 CET (18:27 UTC): "Go" for Swift lint in CI one rule at a time)
- Where: `.github/workflows/ci.yml` (iOS job, step "Swift lint (enforced rules)"), `scripts/swift_lint_check.py`, `ios/swift-lint-enforced.json`, `backend/tests/test_swift_lint_check.py`, `docs/handbook.md`.

## Decision

The iOS job that decides (newest Xcode) runs swift-format's lint over the app, the widget and both test targets with the rules in `.swift-format`. Only the rules named in `ios/swift-lint-enforced.json` fail the job, each with the most findings allowed (normally 0). Every other rule is counted in the run's summary page, so the next rule can be picked from real numbers.

- The first enforced rule is `NeverUseImplicitlyUnwrappedOptionals` (no `Type!` declarations), which had no findings by a search of the code on 29 Nov.
- A new rule goes in once its findings are fixed, in its own PR, one at a time.

## Why

`scripts/lint.sh` has reported Swift findings since 12 Nov (2,838 findings then) but never failed anything, so new findings could pile up. Turning all rules into errors at once would need one very large formatting change. One rule at a time keeps each PR small.

## Turned down

- SwiftLint: one more tool to pin on GitHub and the Mac (same versions everywhere, decision 0055). swift-format comes with Xcode.
- Running it on Linux: swift-format is not installed there, and the iOS job already runs on macOS.
