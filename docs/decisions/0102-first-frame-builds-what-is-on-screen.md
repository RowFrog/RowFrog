# 0102. A fresh start's first frame builds only what is on screen

- Date: 2026-12-09
- Status: accepted (owner, 9 Dec 2026, project thread "Speed up app startup": "Fix log, then speed up first build")
- Where: `ios/RowFrog/FirstFrameCards.swift` (new), `LocationPageView` (`heldOrDrawnCard`, `pageCard`, first-frame `onAppear`), `RootView` (saves the places on leaving the app).

## Decision

- Each club page notes where its cards sit inside the page (per column count) and keeps that when the app is left.
- Until the first frame of a launch is on screen, the page in front builds only the cards that were on screen last time; a card that started below the screen holds its place with empty space of its last height. The pages beside it hold the place of every card.
- About 10 ms after the first frame, every card is built as before. A card without a kept place (first start, new club, changed layout) is always built at once.
- Nothing changes on screen: held cards are out of sight and keep their height, so nothing moves.

## Why

The owner's iPhone and iPad logs (5-7 Dec 2026, decision 0097): building and drawing the club page for the first frame is the largest part of a fresh start, about 0.29 s on the iPhone 17 Pro and 0.52 s on the iPad mini 6. The neighbouring pages (built by the swipe paging) and the cards below the screen are part of that work although nobody sees them in that frame.

## Turned down

- A lazy stack for the cards: it would change how the two-column layout balances and keeps scroll places (BalancedColumns, CardSpots).
- Holding cards until they are scrolled to: a card would appear late if scrolled to quickly.

## Open

The effect is measured with the start-up timings (decision 0097) on the owner's devices; if the first frame does not get faster, this is taken out again.
