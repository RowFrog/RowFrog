# 0134. The 48-hour table starts with the running hour

- Date: 2026-12-21
- Status: decided (owner, 21 Dec 2026 20:40 CET (19:40 UTC), project thread "Fix club page issues in iPhone screenshot": "Agreed with the proposal")
- Where: `ios/RowFrog/NightFold.swift` (`fromRunningHour`), `ios/RowFrog/LocationPageView.swift` (`HourlyCard.tableHours`), `ios/RowFrogTests/NightFoldTests.swift`. The website already does this (`nextHours` in `web/public/app/logic.js`).

## Decision

- The app's 48-hour table leaves out the hours that have ended. Its first row is the hour running now and says "Now" (decision 0039), as on the website.
- That "Now" row stays its own row at night; the rest of the night folds after it (`NightFold.parts` never folds the table's first hour).
- The folded table's 24 hours and the "more hours" count start from the running hour.
- A file whose hours have all ended keeps them, so a stale table is never empty.

## Why

The weekly app-vs-website shots of 21 Dec 2026 showed the app's table starting with "00:00" when the clock was past 01:00, while the website started with "Now": the club file built at 00:30 begins with the hour 00:00, and the app showed every hour of the file. Once that hour had ended, no row said "Now", and at night the running hour sat inside the folded night.
