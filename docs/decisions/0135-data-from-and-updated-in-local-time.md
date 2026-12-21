# 0135. "Data from" and "Updated" in local time, each model's run in the update sheet

- Date: 2026-12-21
- Status: decided (owner, 21 Dec 2026, project thread "Replace model run UTC in club header": option A picked 15:46 CET (14:46 UTC) with "Aktualisiert" capitalised and the run written into the picked-model files; "Fertig" is when the model run was done, not when it reached the Pi, 15:55 CET (14:55 UTC); "go ahead" 22:07 CET (21:07 UTC)). Replaces the header part of decision 0039.
- Where: `ios/RowFrog/LocationPageView.swift` (`updatedLine`), `ios/RowFrog/UpdateCycles.swift` (`RunsSection`), `ios/RowFrog/Models.swift` (`WeatherRun.runs`, `WeatherRun.Part`); website `web/public/app/app.js` (`updatedLine`, `updateCyclesBody`, `runsTable`); backend `backend/rowfrog/sources/dwd_store.py` (`published`), `backend/rowfrog/sources/icon_native.py` (`fetch_dated`), `scripts/publish_static.py` (`ladder_runs`, `_keep_ladder_club`, `picked_run`, `State.picked_runs`).
- Mock-ups: Design canvas "Club header time line: options" (https://claude.ai/artifact/W97Q7wY1DUHKx375hZ4jMd).

## Decision

- The club page header (app and website) says "Daten von 14:00 · Aktualisiert 15:00" ("Data from 14:00 · Updated 15:00"): when the run behind the first hours started, and when the server last built the club's file (`generatedAt`), both in local time. A run from another day gets its weekday. Without a known run: "Aktualisiert 15:00", as before.
- "Data from" is the first model's run: ICON-D2-RUC on the DWD ladder, Open-Meteo's ICON-D2 run for clubs on Open-Meteo, and the picked model's run in the model picker (the server now writes `weatherRun` into `clubs/<id>/models/<model>/forecast`, from that model's meta.json on Open-Meteo, asked once with its weather).
- "Updated" stays the server's build time, not the time the phone loaded the file: that is the same for everyone and says how fresh warnings, water and gauges are; the load time stays in the update sheet.
- The update sheet lists each model run with its start and its "ready" time and the hours it gives (ladder: ICON-D2-RUC 0–27 h, ICON-D2 27–48 h, ICON-EU 2–5 days, ICON global 5–7 days). "Ready" is when the source published the run: for the ladder the Last-Modified time of the newest file of the run on DWD's server, kept by the run store (`published.txt`); for Open-Meteo its `last_run_availability_time`. Unknown: "–".
- The widget is unchanged: its clock is the build time (decision 0039).

## Why

With the DWD ladder (decision 0096) several models with their own runs make up one forecast, so one "Modelllauf 13 UTC" no longer describes it, and the UTC hour next to a local update time read as two hours old when the data was one (owner's screenshot, 21 Dec 2026 15:15 CET). For ladder clubs the sheet's "ready at" was the Pi's build time, not DWD's.

## Turned down

- "Modelllauf 14:00" (the old word with a local time): forecasters expect a run named by its UTC hour.
- Only "Aktualisiert 15:00": the header would no longer show when the weather itself is older than the file.
- "Ready" as the time the run reached the Pi: the owner wants when the model run was done.
