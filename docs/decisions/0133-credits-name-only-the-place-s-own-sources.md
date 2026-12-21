# 0133. Credits name only the place's own sources

- Date: 2026-12-21
- Status: decided (owner, 21 Dec 2026 15:18 CET (14:18 UTC), project thread "Make data source footer club-specific": "the footer with the data source should be place/club specific, so a club should show where its data comes from, and not a 'general' footer")
- Where: `backend/rowfrog/club_forecast.py` (`place_credits`, `_club_credits`, the `*_CREDIT` constants), `backend/rowfrog/api.py` (lake view credits), `backend/rowfrog/prepared.py` and `scripts/publish_static.py` (`weather_from_dwd`), `scripts/check_translations.py`, `scripts/build_web.py`, `ios/RowFrog/Localization.swift`, `backend/tests/test_credits.py`.

## Decision

The credit lines at the end of a club page and of a lake view list only the sources that place's own data came from:

| Line | Shown when |
|---|---|
| Weather: DWD, CC BY 4.0 | the club's weather came from the DWD ladder (decision 0096) |
| Weather: DWD via Open-Meteo, CC BY 4.0 | the weather came from Open-Meteo (all lake views, clubs outside the ladder) |
| Weather: (picked model) via Open-Meteo | a model the user picked |
| Visibility: with ECMWF IFS via Open-Meteo | the fog blend asks IFS (decision 0106; off only with `RW_FOG_IFS=off`) |
| UV index: via Open-Meteo | ladder weather with an outlook (DWD has no UV) |
| Warnings: DWD / GeoSphere Austria / MeteoSwiss | by the club's country, one service only |
| Lake outlines / River outlines: OpenStreetMap | the water has an outline |
| Water temperature: GKD / PEGELONLINE / BAFU | a station of that network measured the water shown |
| Satellite water estimate, ice map, river level, lake level | as before, when used |

## Why

The list was the same for every club: a club on the Außenalster in Hamburg credited the Gewässerkundlicher Dienst Bayern for its water temperature, which it does not have (it shows a Landsat estimate). Austrian and Swiss clubs credited DWD warnings as well as their own service's. Clubs on the DWD ladder still read "DWD via Open-Meteo", and the ECMWF visibility in the fog blend had no credit. Of 611 clubs, 18 have a GKD station; all others showed the GKD line.

The German texts of the PEGELONLINE, BAFU, river level and lake level credits were missing, so those lines stayed English in German; both translation scripts now read every `*_CREDIT` constant.
