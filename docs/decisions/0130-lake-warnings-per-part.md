# 0130. Lake warnings per part of the lake

- Date: 2026-12-20
- Status: accepted (owner, 20 Dec 2026: "each club should get its appropriate and local warnings", and "Starnberger See itself (so the lake itself) has an own warning area additionally to the local warnings of the locations/towns on its shore. So this should be taken into account as well where and if possible and available")
- Where: `backend/rowfrog/sources/dwd_warnings.py` (`fetch_lake_cells`), `backend/rowfrog/lake_view.py` (`shore_runs`, `LakeWarnings`, `_zone_wide`, `_floored`), `backend/rowfrog/api.py` (`lake_warnings`, `zoneWide` in the view), `scripts/publish_static.py` (`lake_warnings`, `lake_cell_warnings`); app `LakeHour.zoneWide`, `LakeWarningBanners`, `LakeZoneTable`; website `zoneWarning`, `lakeWideBanners`, `zoneTable` in `web/public/app/lake.js` and `lakeview.js`

## Context

A lake view took the local DWD warnings of the lake's first club (Starnberger See: Starnberg in the north) and showed them for the whole lake. The owner's iPhone shot of 7 Dec 2026, 08:22 CET said "Ganzer See: Nebelwarnung" while only the north was coloured; an amber warning for the whole lake only drew faint stripes, so the green squares stayed green. A DWD query that day (owner's one-off OK) found that the warnings differ along the shore (Glätte only in the northern towns) and that Starnberger See has its own warn cell, 809188451 "gemeindefreies Gebiet Starnberger See".

## Decision

1. A German lake's own warn cell (the one cell its water points lie in) holds for the whole lake.
2. The shore towns' cells count for the part of the lake they border (the outline next to the part's water cells); the lake's own cell is not a shore town.
3. Where every part has the same warning, it becomes a warning for the whole lake.
4. Official warnings (DWD lake, strong-wind and weather warnings) make the water they hold for at least as bad as the warning: an amber warning turns green squares amber. A red whole lake keeps greying its squares, as before. Sunset, cold water and info-only warnings (frost, Glätte) colour nothing.
5. The banner has one line for the whole lake and one per part with a warning of its own ("Norden: Nebelwarnung"); the parts table marks such a part with ⚠ and says the warning under it; the headline names it ("Nebelwarnung im Norden, sonst gut zum Rudern").
6. A lake whose cells are not known yet, or outside Germany, takes each club's own local warnings for the part nearest its launch point. DWD's lake warnings stay per lake area, as before.
7. The lake's own warn area counts on the pages of the clubs on its shore too (owner, 20 Dec 2026: "a warning for 'gemeindefreies Gebiet Starnberger See' also is displayed in the clubs which sit on its shore"): the warnings card lists it with the area's name, as it does the town's, and it counts for the club's light. The run reads the lake's cells with the clubs' local warnings, and the lake views of the same run reuse that read.
8. The cells are looked up once (at most 40 lakes a run) and kept like the clubs' warn cells; their warnings come in the clubs' bulk query, so no extra Open-Meteo calls and a few DWD requests a run.

## Turned down

- Any shore town's warning for the whole lake: it would colour all of Starnberger See for Glätte in Starnberg.
- Keeping the first club's warnings and only saying which town they are from.
- Stripes per part on the maps: the colours per part already show where the warning holds; stripes stay for the whole lake.
