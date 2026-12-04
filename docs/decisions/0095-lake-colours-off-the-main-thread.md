# 0095. Lake colours and zone notes are worked out off the main thread

- Date: 2026-12-04
- Status: accepted for now (owner, 4 Dec 2026, project thread; mock-ups https://claude.ai/artifact/7QpHy2epjnggX2kwjJX9cv). The owner wants to think again about how the colours appear, above all while moving through time.
- Where: `LakeRaster.drawn` and `drawAhead` (`ios/RowFrog/LakeView.swift`), `LakeMiniMap`, `LakeViewCard` ("Colours coming…"), `LakeZoneTable`, `LakeMapScreen` (`LakeMapView.updateUIView`), `SatelliteOverlay`, `LakeInterpolation.prepare`.

## Decision

- The lake tile shows at once with the lake's outline, the wind arrows and the club marks. Its colours are drawn off the main thread and fade in (a quarter second) the first time. If that takes longer than 0.3 s, "Colours coming…" shows under the headline.
- The zone notes under the tile's table are worked out off the main thread too, once per lake view, hour and boat. If that takes longer than 0.3 s, a short grey line holds the place of a note.
- The lake's interpolation weights are worked out off the main thread as soon as a lake view is loaded or read from the kept file.
- Big lake map: when the hour or layer changes, the last hour's colours stay until the new ones are there, then switch without a fade. The hours on either side are drawn ahead. Satellite picture: the photo and shore show first, then the colours (no fade).

## Why

Time Profiler, club page cold start, iPhone 18 Pro simulator on the Mac, Debug build: the colours (`LakeRaster`) held the main thread for 662 ms inside one 993 ms freeze, the zone notes for 140 ms and the interpolation for 105 ms. On GitHub's Intel simulators the first frame blocked for 11 to 28 s. After the change, the same run shows 0 ms of these on the main thread and no stretch over 217 ms after loading. In Release on a phone the colours take about 7 ms, so the outline-only moment is hardly visible.

## Turned down

- Keeping the spinner until everything is drawn: simpler, but on slow devices the tile shows nothing for longer.
- Leaving the note line out until the note is ready: the table would grow by a line.

## Open

The owner does not like colours that fade in or appear later, above all while moving through the hours, and also at start-up, both a fresh start and coming back to the app (4 Dec 2026). To be thought through more deeply later; this may be changed back. Start-up speed itself is looked at in its own thread.
