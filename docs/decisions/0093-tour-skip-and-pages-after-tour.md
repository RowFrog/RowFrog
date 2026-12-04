# 0093. Skip on every tour page; the club pages wait until the tour ends

- Date: 2026-12-04
- Status: accepted (owner, 4 Dec 2026, thread "Speed up the club page in UI tests")
- Where: `ios/RowFrog/Tutorial.swift` (Skip), `ios/RowFrog/RootView.swift` (pages behind the tour), `TapTests.testFirstStartLeadsToTheHomeBasePage`.

## Decision

- The tour's Skip button stays in its place on every page. It used to vanish on both club choice pages (home base and more clubs), even with the home base picked. On the home base page it is greyed until a club is picked, because skipping still needs a home base.
- While the tour shows, the club pages are not built behind it. Before this change, picking the home base built the first club page at once, with its forecast and radar downloads, under the tour that covers the whole screen.

## Why

The probe in #804 measured 17.5 s of main-thread work on the iOS 18 CI simulator right after the home base was picked (4 Dec 2026, 17:11:43 to 17:12:00 UTC). It covered the Next tap, and the test failed with "Next did not go to Page 3" (6 times on iOS 18 since 29 Nov). On a phone the same work was shorter, but nobody saw it. The page now loads when the tour ends.

## Turned down

- Keeping the page and only delaying its downloads: the long stall came after the forecast had arrived, while the page drew it, so the page itself is the cost.
