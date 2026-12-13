# 0106. Fog visibility: blend of ECMWF IFS and humidity

- Date: 2026-12-12
- Status: accepted (owner, 12 Dec 2026, project thread: "Go for it for now and set a reminder for a re-check")
- Where: `backend/rowfrog/sources/fog_blend.py`, `scripts/publish_static.py` (`_fog`, `_batched`, club weather from the DWD ladder, outlooks). Replaces `dwd_visibility.py` (decisions 0087, 0089).

## Why

DWD removed the visibility field (VIS) from all ICON open data after 30 Nov 2026 (DWD Open Data notice of 2 Sep 2026, section 4: the aviation weather service judges ICON's VIS unsuitable, so DWD offers it for no purpose). On the Pi, the ICON-D2-RUC VIS files stopped on 8 Dec 2026, and the app has shown "–" for visibility since. Open-Meteo's DWD models have had none since 30 Nov. DWD's MOSMIX still has visibility, but only at land stations, often km away from the water, so it was not chosen for the value on the lake.

## Decision

Each hour's visibility at the club's point is the geometric mean of two estimates; with one missing, the other alone:

1. From the forecast's own 2 m relative humidity (Gultepe & Milbrandt 2006): 95 % ≈ 10 km, 97 % ≈ 6 km, 99 % ≈ 2 km, 100 % = fog. No extra data.
2. ECMWF IFS visibility via Open-Meteo (`models=ecmwf_ifs`, one variable). Each point's series (24 h back, 168 h ahead) is kept for 12 hours in the publish state (`ifs_vis`), and points are snapped to a 0.1 degree grid (IFS is about 9 km), so a grid cell costs one call (weight 1.0) per 12 hours, whether its weather comes from Open-Meteo or the DWD ladder.

`RW_FOG_IFS=off` leaves out the IFS call (humidity alone; the tests).

## Station check (12 Dec 2026)

7 DWD stations in Bavaria (CDC hourly visibility), 30 Nov to 11 Dec 2026, 2,016 hours, 348 fog hours (< 1 km); Open-Meteo past forecasts (short lead times).

| Source | Fog caught | False fog hours | Right class (< 1 / 1-5 / > 5 km) |
|---|---|---|---|
| ECMWF IFS alone | 68 % | 404 | 49 % |
| Humidity alone | 33 % | 92 | 61 % |
| **Blend** | **44 %** | **148** | **62 %** |
| Old ICON-D2 VIS (448 h only) | 49 % | 94 | 41 % |

DMI, UKMO, KNMI and GFS scored worse. No source is good at fog; the blend balances catching it against false alarms. Re-check against stations after a few weeks (fog scoring in the model check), then adjust.

## Weather map (owner, 12 Dec 2026: "Humidity estimate")

The map's visibility layer read ICON-D2-RUC VIS (0-27 h), which DWD stopped, so it was empty from 8 Dec. It now shows the humidity estimate above for every cell and every map hour to 48 h (hourly to 24 h, then every 3 h), from the ICON-D2 2 m humidity the map already downloads (`icon_d2_maps.visibility_from_humidity`, the same formula as the club pages, capped at the layer's 25.4 km top). ECMWF IFS is not used on the map: one Open-Meteo call per grid cell would be far too many. A later step may compute ICON's own method on the grid (decision 0107).

## Fewer IFS calls (13 Dec 2026)

The Pi's call log showed the IFS part at about 3,600 Open-Meteo calls a day (1,808 by 12:30 CET on 13 Dec; total 7,095 on 12 Dec, of about 10,000 allowed). Most points were lake sample points a few hundred metres apart. Snapping to 0.1 degree cuts the lake points from 1,275 to 622 (count over the 378 lake outlines in the repository), and keeping a series 12 hours instead of 6 halves the rest. IFS runs every 6 hours, so a value can be up to one run older than before.
