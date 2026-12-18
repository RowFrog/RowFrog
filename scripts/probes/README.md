# Finished probes (moved aside)

One-off research scripts and workflows whose question is answered. The first ones were
moved here on 2026-11-04 (code review finding 11), the next three on 2026-12-14 (transition code T11), the Apple Silicon probe on 2026-12-18, so `scripts/` and
`.github/workflows/` show only what is still in use. Nothing in the app, the
backend or a running workflow uses them. They still run by hand (below).

| What | Answered | Result now lives in |
|---|---|---|
| `weather_maps_probe.py` and `workflows/weather-maps-probe.yml` | Which free map layers and model grids (DWD GeoServer, EUMETSAT View, ICON-D2 open data) could feed weather maps beyond the rain radar | `backend/rowfrog/sources/icon_d2_maps.py`, `ios/RowFrog/WeatherMap.swift` |
| `alpine_warnings_probe.py` and `workflows/alpine-warnings-probe.yml` | What GeoSphere Austria, MeteoSwiss, MeteoAlarm and DWD publish as warnings for Austrian and Swiss clubs | `backend/rowfrog/sources/geosphere_warnings.py`, `backend/rowfrog/sources/meteoalarm.py` |
| `jpeg_quality_probe.py` and `workflows/jpeg-quality.yml` | Which JPEG quality the satellite pictures need: the owner kept 90 after comparing 100 down to 70 (29 Oct 2026). The originals stay on `refs/probe/jpeg-quality` | `JPEG_QUALITY` in `backend/rowfrog/sources/sentinel2.py` |
| `runner_probe_report.py` and `workflows/apple-silicon-probe.yml` | Whether the Xcode 26 and iOS 18 info jobs run better on Apple Silicon than on Intel (plan row 26, 7-18 Dec 2026): about half the time, same median wait, but GitHub twice gave up for lack of an arm64 runner. The owner moved both with an Intel fallback (18 Dec 2026) | `.github/workflows/ci.yml` jobs `ios-info` and `ios-intel`, `scripts/ios_fallback_legs.py`, decision 0122 |

## Using one again

- Script: run it from the repository root, e.g. `python3 scripts/probes/weather_maps_probe.py`.
- Workflow: GitHub only runs workflows in `.github/workflows/`. Copy the file
  back there (`git mv scripts/probes/workflows/weather-maps-probe.yml .github/workflows/`)
  on a branch, then start it in the Actions tab.

## Removed

Probes whose result is built into the app's data by a workflow of its own are deleted
(readability review, 14 Dec 2026). They stay in git history; bring one back with
`git checkout 7bedd44 -- <path>`.

| What | Answered | Result now lives in |
|---|---|---|
| `river_section_probe.py`, `river_section_survey.py`, `river_section_ends.py`, `river_section_summary.py`, `water_kind_probe.py` and `workflows/river-section-survey.yml` | How far the next weir or lock is up- and downstream of every river club, and how OpenStreetMap tags club waters (Oct 2026) | `scripts/build_river_sections.py`, workflow "River sections", `data/river-sections.json` |
| `river_gauge_probe.py` and `workflows/river-gauge-probe.yml` | Which river gauges and flow forecasts could tell river clubs about current and high water (Oct 2026) | `scripts/river_gauge_survey.py`, workflow "River gauges", `data/river-gauges.json` |
