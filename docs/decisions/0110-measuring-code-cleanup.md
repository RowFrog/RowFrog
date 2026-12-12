# 0110. Measuring code that has answered its question comes out

- Date: 2026-12-12
- Status: accepted (owner, 12 Dec 2026, project thread "List measurement and test code in production": "Do all four steps")
- Where: `scripts/publish_static.py` (club inputs), `ios/RowFrog/DiagnosisLog.swift` (leaving context), `ios/RowFrog/SettingsView.swift` and `Backgrounds.swift` (`PowerState`), `docs/handbook.md`.

## Decision

An inventory of code in production that is there only to measure or test (12 Dec 2026, project file `measuring-code/measuring-and-test-code-2026-12-12.md`) sorted it into four groups:

1. **Out now** (this change):
   - The forecast run's `club inputs: X of Y the same as when last built` line and the `club_inputs` fingerprints in the state file (#627, 22 Nov 2026). They were meant to decide whether club forecasts could be reused. Taking them out also saves the work of hashing every club's inputs each run.
   - The diagnosis log's `on leaving:` line: window, layer, blur and glass counts, layer kinds, heat and debugger (13 Nov 2026). The watchdog kills on return were traced to runs started from Xcode with the debugger attached, and the Home-screen test passed on 17 Nov 2026.
   - The developer switch "Draw as in Low Power Mode" (#366, 6 Nov 2026), the test for those kills. A value it saved is dropped at launch. `-RWLowPower YES` stays as a screenshot switch.
2. **Trials end at their own reviews:** the DWD ladder shadow compare when the switch-on PR is merged (0096); `GKD_AT_ONCE` (owner's review 12 Dec 2026); `RW_HELPERS=alternate` (21 Dec 2026, 0101); `PICTURES_AT_ONCE` (review Thu 17 Dec 2026, 0105).
3. **Decided before the App Store launch:** the diagnosis log with its start-up timings (owner, 12 Nov 2026; 0097), the launch switches behind `#if DEBUG` or not (0018), and the website's `?stayLoading`.
4. **Kept:** `X-RowFrog-Test` (0051), the backend sample switches and the Open-Meteo tape, the bytes in call lines (0098), and the Pi's `times gate:` and `times shell:` lines. The timing logs (0071) go down to the summary level once the Pi speed work ends.

## Why

The owner asked what in production only measures or tests, and when each part should go.
