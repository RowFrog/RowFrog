# 0108. Coming back to the app redraws only what changed

- Date: 2026-12-12
- Status: accepted (owner, 12 Dec 2026, project thread "Speed up app startup": "Both: B first, then A")
- Where: `ios/RowFrog/LocationStore.swift` (`ForecastStore`, `ClubLoad`), `ForecastStatus.swift` (`status`), `RootView` (return reload, `startClub`), `StartTimes.swift` (`StartTimesSteps`), `LocationPageView` (update time).

## Decision

- Each club's forecast state is watched on its own. A download for one club redraws only what shows that club. The list and the return reload still read all clubs.
- A download that brings the forecast already shown (an unchanged file answers "304") keeps the shown forecast and its worked-out copy, so the page doesn't work out the hours again for the same numbers.
- The return reload starts as soon as the app is no longer in the background (the scene is inactive), about 0.2 s before it is active. It used to wait for active.
- The root view no longer reads the forecast of the page in front for the start-up timings; the small `StartTimesSteps` modifier reads it.

## Why

Coming back reloads every saved club older than 10 minutes, and each club's state is written at least twice ("Updating…", then the result). With one dictionary for all clubs, every write redrew every built page and the root view, also for clubs not on screen. On the owner's iPhone (logs 11-12 Dec 2026, decision 0097) the page is back after about 0.21 s, but the new forecast comes 0.48 to 0.86 s after the return, and `active` comes about 0.2 s after the return began.

## Turned down

- Skipping the "Updating…" state for clubs not on screen: with each club watched on its own, those writes no longer redraw the page in front, and a swipe to such a club still shows that it is updating.
- Not decoding an unchanged file at all: needs a different answer from the API client for every caller (widget included) for a small saving; comparing the decoded forecast gives the same result on screen.

## Open

Measured with the start-up timings (decision 0097): the "back: new forecast shown" times before (0.48 to 0.86 s, iPhone, 11-12 Dec 2026) and after this change.
