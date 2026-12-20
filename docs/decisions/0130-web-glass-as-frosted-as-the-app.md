# 0130. The website's glass is as frosted as the app's

- Date: 2026-12-20
- Status: accepted (owner, 20 Dec 2026, project thread "Mac, RasPi setup": "Glass: yes, by the general rule the website should follow the app")
- Where: `web/public/app/style.css` (`--glass-blur`, `--glass-tint`, `.glass.glass`, `.leaflet-bar`). Replaces the tint and blur of pick B (5 Nov 2026); the rim and sheen stay.

## Decision

- The website's glass controls (the page bar on a phone, the round buttons at the top, the club dots, the map buttons and the tour dots) blur what is behind by 28 px with 1.8× saturation, under a 66 % tint of the card colour (light) or of #1c1c1e (dark). Before: 8 px blur, an 18 % (light) or 28 % (dark) tint.
- Reduced transparency, and browsers without backdrop-filter, still get solid buttons.

## Why

The app uses Apple's Liquid Glass `.regular`, which blurs much more. Measured on the 20 Dec 2026 screenshot set (the settings button at the bottom left, iPhone), the brightness spread inside the button, which shows how much of the page behind comes through, was: app 2, Mobile Safari 51, Chromium 17 in light mode, and 6, 52 and 38 in dark mode. In Mobile Safari the warning text behind the button could be read through it. With this change, in Chromium over the same warning text, the spread is 8 (light) and 20 (dark, from the warning's yellow side bar, blurred). The text behind can no longer be read.

## Turned down

- Keeping pick B's clear glass: the owner's general rule is that the website follows the app.
