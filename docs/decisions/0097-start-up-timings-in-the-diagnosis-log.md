# 0097. Start-up and return timings go into the diagnosis log

- Date: 2026-12-05
- Status: accepted (owner, 5 Dec 2026, project thread "Speed up app startup": measure on the iPhone first, then fix)
- Where: `ios/RowFrog/StartTimes.swift` (new), `RowFrogApp.init`, `RootView` (after `ColdStart.prime`, `StartTimesSteps`), `DiagnosisLog` (foreground and active steps, MetricKit payloads).

## Decision

- A fresh start writes to the diagnosis log, in milliseconds since iOS started the process: when our code begins (the time before it is iOS loading libraries and the Swift runtime), when the kept page was read (and how long that took), the first frame, the club page with a forecast, and the new forecast shown.
- Coming back to the app writes the same from "UIKit will enter foreground": active, club page with forecast, new forecast shown (none when the forecast was younger than 10 minutes and nothing loaded).
- For 15 s after a start or return, a watcher asks the main thread every 20 ms to run a tiny block and notes how late it ran. One summary line gives the longest main-thread block and how many blocks were over 250 ms.
- iOS's own daily start, resume and hang numbers (MetricKit `applicationLaunchMetrics`, `applicationResponsivenessMetrics`) are written too; before, only the exit counts were kept.
- Nothing on screen changes. The log stays on the phone until the user shares it (Settings > Developer).

## Why

All start-up numbers so far came from the Mac's simulator (Instruments, 4 Dec 2026: 3.0 s main thread busy in Release, 1.6 s of it library loading), which exaggerates library loading and does not show the iPhone's own speed. The owner wants both a fresh start and coming back to be faster; measuring on the phone first shows which fix is felt.

## Turned down

- Instruments on the phone over Xcode: needs the Mac and a cable, and a start with the debugger attached is slower than a Home-screen start.
- os_signpost only: visible only with Instruments attached, not in normal use.

## Open

Fixes follow once the owner's log has a few days of starts and returns. The watcher and lines may be removed with the diagnosis log before an App Store release (owner decision of 12 Nov 2026 on the diagnosis log).

## Changes

- 9 Dec 2026 (owner's iPhone and iPad logs of 5-7 Dec): iOS also sends "will enter foreground" during a fresh start, which restarted the clock, so every fresh start was written as `back:` and timed from that moment. It now counts as part of the start. The watcher's summary is written when the app is left within the 15 s, so the app switcher's picture and the time away are not counted as blocks (`until leaving after … s`).
