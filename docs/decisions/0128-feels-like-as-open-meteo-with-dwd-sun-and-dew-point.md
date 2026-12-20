# 0128. Feels-like as Open-Meteo works it out, with DWD's sunshine and dew point

- Date: 2026-12-20
- Status: accepted (owner, 20 Dec 2026, 22:37 and 22:44 CET; plan row 12 follow-up)
- Where: `backend/rowfrog/sources/open_meteo.py` (`apparent_temperature`, `HOURLY`, `ForecastHour.shortwave_wm2`), `backend/rowfrog/sources/dwd_ladder.py` (`COMMON`, `_sunshine`, rows `dew_point_2m` and `shortwave_radiation`), `backend/rowfrog/sources/icon_d2_maps.py` (`feels_like`).

## Decision

- Feels-like uses Open-Meteo's formula (`Meteorology.apparentTemperature` in its source, read 20 Dec 2026): T + 0.348 e − 0.70 × (0.75 × wind at 10 m) + 0.70 × Q / (wind at 2 m + 10) − 4.25, where e is the vapour pressure (hPa) and Q = 0.1 × (sunshine − 550 W/m²), at least 0. Without sunshine Q is 0. That keeps club values comparable with Open-Meteo, whether Open-Meteo serves clubs again (fallback or by choice) or not. The app's own places already took Open-Meteo's value.
- The DWD ladder downloads three more fields for all four models: `TD_2M` (the model's own dew point, used as the dew point instead of working it out from humidity) and `ASWDIR_S` + `ASWDIFD_S` (direct and diffuse sunshine). Both sunshine fields are averages since the run began: step k times its value minus step k−1 times its value is the hour's mean (checked on the ICON-D2-RUC 06 UTC run of 20 Dec 2026: about 0 after dark). Between 3-hourly steps each hour gets the stretch's mean, as Open-Meteo's `shortwave_radiation` holds the hour before its time stamp.
- Open-Meteo requests for clubs (now only the fallback) ask for `shortwave_radiation` too: 15 variables, 1.5 calls per club instead of 1.4.
- The weather maps' feels-like uses the same formula without the sunshine term; the maps download no sunshine fields.

## Cost

Measured from DWD's file listings on 20 Dec 2026 (newest run of each model, over the steps the ladder keeps): 2.35 GB a day more than the 12.95 GB of today (+18 %; RUC 0.98, D2 0.41, EU 0.50, global 0.46 GB), about 3,300 more files a day. On the RUC 17 UTC run the three fields came at the same time as `T_2M`, so a run is not complete later because of them. Time and memory on the Pi are measured once it runs.

## Why

Until now the app used the Australian Bureau of Meteorology's shaded form (T + 0.33 e − 0.70 × wind at 10 m − 4.0, no sun), up to about 1.6 °C colder than Open-Meteo in strong wind, and its comment wrongly called it Open-Meteo's formula. No ICON model publishes a feels-like value (DWD's file lists of 20 Dec 2026).

## Next (owner, 20 Dec 2026)

A two-week side-by-side test with DWD's own perceived temperature (Klima-Michel, `climate_environment/health/forecasts/`, ICON-EU grid, hourly 0–72 h, 00 UTC run only, 130 MB a day). If the app later takes DWD's value for 0–72 h, the sunshine fields can go for ICON-D2-RUC and ICON-D2 only (about 0.78 GB a day); ICON-EU after 72 h and ICON global still need them for days 4–7, and `TD_2M` stays.
