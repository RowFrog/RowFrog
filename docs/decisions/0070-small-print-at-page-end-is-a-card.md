# 0070. The small print at a club page's end is a card

- Date: 2026-11-28
- Status: decided (owner, thread "Bug reports and small fixes", 28 Nov 2026: picked "4a: small print is a card" 18:12 CET (17:12 UTC); mock-ups https://claude.ai/artifact/Bp89YKTVCTbbd4awAxiehm). Extends 0064.
- Where: `ios/RowFrog/ForecastSourceView.swift`, `ios/RowFrog/LocationPageView.swift` (credits) with `cardBackground`; `web/public/app/style.css` (`.page-end > .source`, `.credits`, `footer.links`).

## Why

After 0064 the small print had the cards' plate only over a picture, with 12 px corners and 12 px inside. On the plain background it had no plate, the website footer links had 8 px corners, and the cards have 16 px. The owner asked for one standard.

## Decision

- The forecast line, the credits and the website's footer links are cards in every background mode: 16 px corners, 14 px inside, the cards' plate (frosted with "Picture blurred", solid with "No picture" and on the plain background).
- The text stays the standard secondary grey; links stay blue.
- "Arrange this page" and "How often data is updated" stay capsules on the card plate: text sits on cards, things you tap are capsules.
- Frost strength and tint are unchanged.
- App first, the website the same.

## Turned down

- 4b: the two buttons as full-width cards too: they would look like information boxes.
- Keeping the differences from 0064.
