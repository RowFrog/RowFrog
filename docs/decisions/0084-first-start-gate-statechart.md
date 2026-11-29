# 0084. The pages before the app follow one statechart

- Date: 2026-11-29
- Status: decided (owner, optimization map thread, 29 Nov 2026 19:27 CET (18:27 UTC): "Go" for the next statecharts, first-start gate first)
- Where: `ios/RowFrog/Charts/first-start.json`, `ios/RowFrog/FirstStartGate.swift`, `ios/RowFrog/RootView.swift`, `web/public/app/firststart.js`, `web/public/app/app.js`, `scripts/build_web.py`, `testdata/states/first-start.json`, `ios/RowFrogTests/FirstStartGateTests.swift`, `web/tests/firststart.test.mjs`, `docs/handbook.md`.

## Decision

The safety notice, the first-start tour and What's new come in the order one chart gives (D-lite, decision 0021): the notice until it is accepted, the tour once, then What's new once after an update when there is a club to show. Landing on "checking" asks the chart again, so a page that closes leads straight to the next one.

- The app keeps one gate instead of three flags (`showingSafety`, `showingTour`, `showingWhatsNew`) whose order was spread over an overlay and a sheet's condition.
- The website asks the chart on every page change; it has no What's new page, so that guard always says no there.
- The chart also goes out as a JavaScript module (`charts/first-start.js`), so the website reads it without an extra request at start.
- No change in what users see.

## Why

The state machine review (9 Nov 2026) named the first-start gate as one of the machines that was only implicit. The order was written twice, in RootView and in route(), and a shared table now checks both.

## Turned down

- Putting the tour from Settings › Help into the gate: it is a separate full-screen page in the app and a separate address on the website, and it never blocks the app.
