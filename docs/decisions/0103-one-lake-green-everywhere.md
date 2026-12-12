# 0103. One lake green everywhere

- Date: 2026-12-09
- Status: accepted (owner, 9 Dec 2026, project thread "Match green in small lake view": "Fix it and use one green strength")
- Where: `LakeRaster.waterOpacity` and `LakeRaster.drawnFor` (`ios/RowFrog/LakeView.swift`), `LakeMiniMap`, `SatellitePicture`, `LakeMapScreen`, `LakeRenderer`; website `COLOUR_OPACITY` in `web/public/app/lakeview.js`, used by the tile and `satellite.js`.

## Decision

- The lake's colours cover the map at 72 % on the lake map, the club page's tile and the satellite card (before: 72 %, 85 % and 55 %).
- The tile's plain blue water shows only until the colours are there, not under them.
- A kept lake picture is redrawn when the hour's whole-lake light changes, not only when the hour does: the sunrise hour turns from "sun down" (greyed squares) to green inside the hour.

## Why

The owner's iPhone shots of 9 Dec 2026, 07:54 CET: the tile showed a grey-green lake after sunrise (07:51) while the lake map showed green. The tile had kept the greyed picture drawn before sunrise, as it was kept by the hour's time alone (since the colours were drawn off the main thread on 4 Dec, decision 0095). The different opacities made the greens differ a little even without that.

## Turned down

- Fixing only the kept picture and keeping each surface's own opacity (the owner chose one strength).
