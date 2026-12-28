# 0141. Club forecast schema allows the nulls the app has always written

- Date: 2026-12-28
- Status: proposed (waits on the owner's OK on the merge card)
- Where: `testdata/schema/v1/club-forecast.schema.json`, `testdata/schema/v1/frozen.json`.
- Corrects: decision 0094 (schema check of each published file) and the frozen list of 12 Nov 2026.

## Decision

- `warnings.items[].onset`, `warnings.items[].expires` and `waterLevel.now` may be null in `/v1/clubs/{id}/forecast`. The schema and the frozen list say so.
- This is the one kind of change to `frozen.json` allowed without a `/v2` path: adding `null` to a field that the backend has written as null, and that the installed app and the website have read as optional, since before the list was frozen.

## Why

- `api.py` writes `onset` and `expires` as null when the warning service leaves them out, and `lake_level.to_json` writes `now` as null when the gauge's last reading is too old. Both date from October 2026 (#34, #187). The app reads them as optional (`Models.swift` `expires: Date?`, `RiverModels.swift` `now: LakeLevelReading?`), and so does the website (`app.js`, `lakelevel.js`).
- The schemas were built on 12 Nov 2026 from the files of that day, and none of them had these nulls, so the schema says "string" and "object".
- The Pi's schema check reported these files as not fitting: Gaienhofen `warnings.items[0].expires` null on 24 Dec 2026 at 11:00 and 17:00 CET, and Forggensee `waterLevel.now` null on 27 Dec 2026 at 11:00 CET. Source: the first weekly schema check of the Pi's run info, 21 to 28 Dec 2026.

## Effect

- These files count as fitting. No installed app or website changes, because both already accept null.
