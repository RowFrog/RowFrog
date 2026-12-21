# Data sources and credits

The app must show these credits wherever their data appears. Since 21 Dec 2026 each club page and lake view lists only the sources its own data came from (`docs/decisions/0133`). The website's Data sources page (`/credits/`) names them all; `web/tests/creditspage.test.mjs` keeps it in step with the backend's credit texts.

| Source | Used for | Licence | Required credit |
| --- | --- | --- | --- |
| Deutscher Wetterdienst (DWD) open data, ICON models read on the Pi (DWD ladder, `docs/decisions/0096`) | Club weather since 20 Dec 2026, where the ladder has every hour of the club's launch point | CC BY 4.0 | "Deutscher Wetterdienst (DWD)" |
| Deutscher Wetterdienst (DWD), via Open-Meteo | Wind, gusts, temperature, cloud, visibility, CAPE for lake views and for clubs the ladder does not cover | CC BY 4.0; Open-Meteo free tier is non-commercial only | "Deutscher Wetterdienst (DWD) via Open-Meteo" |
| ECMWF IFS, via Open-Meteo | Visibility estimate in the fog blend (`docs/decisions/0106`) | CC BY 4.0 | "Visibility: with ECMWF IFS via Open-Meteo" |
| Open-Meteo | UV index for clubs on the DWD ladder (DWD has no UV) | CC BY 4.0 | "UV index: via Open-Meteo" |
| Deutscher Wetterdienst (DWD), GeoServer maps.dwd.de | Lake warnings (Binnenseen) and weather warnings per municipality; rain radar and 2-hour nowcast (layer dwd:Niederschlagsradar, read by the app directly) | CC BY 4.0 | "Deutscher Wetterdienst" |
| GeoSphere Austria, Warn API (warnungen.zamg.at) | Official weather warnings per Austrian municipality (wind, rain, snow, black ice, thunderstorm, heat, cold), German and English texts | CC BY 4.0 | "GeoSphere Austria" |
| MeteoSwiss, via MeteoAlarm (EUMETNET, feeds.meteoalarm.org) | Official weather warnings per Swiss warning region (wind, rain, thunderstorm, snow, heat, frost), German and English texts as MeteoSwiss wrote them | MeteoAlarm terms: reuse on terms equivalent to CC BY 4.0, changed information only together with the unchanged original; MeteoSwiss: pass warnings on promptly and unaltered | "MeteoSwiss", "MeteoAlarm" |
| OpenStreetMap | Lake outlines for the wave calculation; club positions (Nominatim geocoding) | ODbL | "© OpenStreetMap contributors" |
| Deutscher Ruderverband e.V. (rudern.de) | Club list in the search: names, short names, website, boathouse address, kinds of rowing | No open licence; imported with the owner's OK, permission to be asked | "Deutscher Ruderverband e.V." |
| Österreichischer Ruderverband (rudern.at) | Austrian clubs in the search: names, abbreviations, website, address, state (not the e-mail addresses on the list) | No open licence; imported with the owner's OK, permission to be asked (letter drafted 2026-10-23) | "Österreichischer Ruderverband" |
| Swiss Rowing (swissrowing.ch) | Swiss clubs in the search, only once Swiss Rowing agrees: names, address, website, founding year | Imprint asks for written consent before reproduction; not imported until given | "Swiss Rowing" |
| GKD Bayern (Bayerisches Landesamt für Umwelt) | Lake water temperature | CC BY 4.0 | "Gewässerkundlicher Dienst Bayern" |
| PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV) | Water temperature, river flow and level | DL-DE Zero 2.0 | "PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV)" |
| Bundesamt für Umwelt BAFU, via api.existenz.ch | Water temperature at Swiss federal stations | Not recorded here (unchecked) | "Bundesamt für Umwelt BAFU (Swiss Federal Office for the Environment), via api.existenz.ch" |
| Deutscher Wetterdienst (DWD) via Open-Meteo archive (ERA5 for the backtest) | Daily mean air temperature for the ice estimate | CC BY 4.0 | as above |
| Copernicus Land Monitoring Service | Lake Ice Extent 250 m (VIIRS) via Copernicus Data Space, checks the ice estimate on larger lakes | Copernicus data policy: free, full and open | "Copernicus Land Monitoring Service", plus "Contains modified Copernicus Service information [year]" (German: "Enthält veränderte Copernicus Diensteinformationen [Jahr]"), the year of the map; the same notice goes with the satellite water estimate from Copernicus' Lake Surface Water Temperature (`docs/decisions/0109`) |
| Copernicus Sentinel-2 (ESA), via Copernicus Data Space Ecosystem (Sentinel Hub) | Satellite pictures of the lake on the satellite card | Copernicus data policy: free, full and open | "Contains modified Copernicus Sentinel data [year]" (German: "Enthält veränderte Copernicus Sentinel-Daten [Jahr]"), the year of the picture (`docs/decisions/0109`) |
| Copernicus Land Monitoring Service, Lake Surface Water Temperature (Sentinel-3 SLSTR, 1 km), via Copernicus Data Space Ecosystem | Satellite water temperature estimate where no station measures the lake | Copernicus data policy: free, full and open | "Water temperature estimate: Copernicus Land Monitoring Service (Lake Surface Water Temperature)" plus "Contains modified Copernicus Service information [year]" (German: "Enthält veränderte Copernicus Diensteinformationen [Jahr]"), the year of the reading (`docs/decisions/0109`) |
| Landsat 8/9 Collection 2 surface temperature (U.S. Geological Survey), via Microsoft Planetary Computer | Satellite water temperature estimate on smaller lakes | Public domain | "Water temperature estimate: Landsat courtesy of the U.S. Geological Survey" |
| Windy Webcams API | Webcam images (planned) | Windy API terms | Windy credit and a link on every image |

If the app ever has ads or subscriptions, the Open-Meteo free tier no longer
applies: switch to a paid Open-Meteo plan or load DWD open data directly.
