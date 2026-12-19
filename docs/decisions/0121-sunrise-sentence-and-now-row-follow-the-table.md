# 0121. The sunrise sentence and the "Jetzt" row follow the 48-hour table

- Date: 2026-12-14
- Status: accepted (owner, 14 Dec 2026, project thread "Fix sunrise "good to row" contradiction": option C, "sentence and Jetzt row only")
- Where: `ClubForecast.explanation` (`Models.swift`), `HourlyCard` (`LocationPageView.swift`); website `hourExplanation` (`shared.js`), `hourlyCard` (`app.js`). Tests `SunriseWeatherTests`, `web/tests/sunriseweather.test.mjs`.

## Decision

- **Sunrise sentence** (the red daylight line in the top tile before sunrise): it reads the light as the table's dot does, the hour's own weather held to the next hour's (pick B). "Sonnenaufgang um 07:56: ab dann gut zum Rudern." only when that is green; "… ab dann vorsichtig rudern." for amber; "Sonnenaufgang um …, aber auch danach an Land bleiben." for red. An amber sunset part under red weather says "Sonnenuntergang um …: bis dahin zurück an Land."
- **"Jetzt" row** (first row of the 48-hour table): its dot shows the light of this minute, as the top tile does, with no half-and-half dot. This only differs from before in an hour with sunrise, the last hour before sunset, or sunset.
- The night's **sun line** ("Rudern wieder ab ☀ 07:56") stays a pure sunrise line for now.

## Why

On 1 Dec 2026 (fog, table red 08:00-11:00) and 14 Dec 2026 (gusts, table amber all day, red 15:00-16:00) at MRC 1880 the top tile said "ab dann gut zum Rudern" while the table and the line below said otherwise. The sentence looked only at the sun. On 1 Dec at 07:44 the top tile was amber above a red "Jetzt" dot.

## Turned down

- Sun line names the first time the table is not red ("Rudern wieder ab 12:00", options A and "sentence and sun line"): the owner sees a wider gap between what the sun line says and the current conditions, researched in its own thread ("Research what the sun line should say") before the line changes.
- Sentence only: leaves the amber-tile-above-red-dot mismatch of 1 Dec.
