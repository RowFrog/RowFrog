# 0120. A cold start reads the first page's kept files ahead

- Date: 2026-12-14
- Status: accepted (owner, 14 Dec 2026, project thread "Speed up app startup": cold start step A, together with a later Instruments run)
- Where: `ios/RowFrog/KeptPrefetch.swift` (new), `APIClient` (`keptNow`, `keptForecastNow`, `keptKey`), `ColdStart.prime`, `RowFrogApp.init`, `RootView.init`, `StartTimes` (two new steps).

## Decision

- At the start of `RowFrogApp.init`, a side thread reads and decodes the kept files the first page shows: the country list, the clubs of the saved countries and the phone's country, the home base's forecast (also for a picked model), then that forecast's lake view and satellite list.
- `ColdStart.prime` still asks for each file as before. A file that was read ahead is taken from the side thread, waiting for it if it isn't done (at most 2 s); anything else is read as before. Each read is used once, and what prime didn't take is dropped when prime ends, so no later read gets an old copy.
- A read ahead is named by the kept files' folder and the file's address, so a test's client never takes the app's read.
- The start-up timings get two more steps, `app set up` (end of `RowFrogApp.init`) and `root view begins`, and the `kept page read` line names each part of prime ("catalog 20 ms, forecast 15 ms, …").

## Why

The owner's iPhone logs (12-14 Dec 2026, decision 0097): of about 330 ms to the first frame, about 70 ms pass between our code beginning and reading the kept page, and the read takes about 55 ms on the main thread (about 70 ms on the iPad). Reading during the setup lets the two overlap. The finer steps show where the 70 ms go and which part of prime is the largest, for the next cut and the Instruments run that follows.

## Turned down

- Moving all of prime to a side thread: the stores it fills belong to the main thread, and the satellite pictures and background picture need the store's lake data first.
- A first frame without the kept page: it would bring back the stand-in cards (decision 0046).

## Open

Measured with the start-up timings: the `kept page read` time and the first frame, before (iPhone median about 330 ms, build 1554) and after.
