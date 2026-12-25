# 0136. One wind line, and a red lake names its own wind or waves first

- Date: 2026-12-24
- Status: decided (owner, 24 Dec 2026 12:17 CET (11:17 UTC), project thread "Fix club page issues in iPhone screenshot": "Yes, as a PR after 1043" on the proposal made after the MRC 1880 shots of 09:32 and 09:33 CET)
- Where: `ios/RowFrog/Models.swift` (`Reason.joiningWind`, `ForecastHour.shownReasons`), `ios/RowFrog/LakeView.swift` (`redHeadline`, `ownRedCause`), `ios/RowFrog/LakeViewCard.swift` and `LakeMapScreen.swift` (`LakeWarningBanners.alsoOfficial`), `ios/RowFrog/Localization.swift`; website `web/public/app/logic.js` (`shownReasons`, `joiningWind`), `shared.js`, `lake.js` (`headline`, `ownRedCause`), `lakeview.js` (`lakeWideBanner`).

## Decision

1. When mean wind and gusts are both over the app's limits, the club page shows one line, in the colour of the stricter one: "Mittlerer Wind und Böen liegen über den Grenzwerten." / "Mean wind and gusts are above the limits." The short "Why" list says "Wind und Böen". When only one is over, or one of them is the user's own limit, the lines stay as before. The light itself does not change.
2. When the whole lake is red (an official warning) and every part is also red from its own wind, the lake headline says "Zu viel Wind auf dem ganzen See: nicht rudern" / "Too much wind on the whole lake: stay ashore" ("Zu hohe Wellen …" / "Waves too high …" when the waves do it instead). The official warning line then reads as an addition: "Zusätzlich amtlich: Regenwarnung für den ganzen See" / "Also official: rain warning for the whole lake". When only the warning makes the lake red, the tile stays as before.

## Why

On 24 Dec 2026 at 09:32 CET the MRC 1880 page showed two red lines for gusts and mean wind above the official rain warning. The lake tile said "Auf dem ganzen See nicht rudern" with only "Ganzer See: Regenwarnung" as its reason, while the wind was red in all three parts (7–15 m/s). The owner found both odd.
