# 0109. The Copernicus notices: in the page's language, and on the Land Monitoring credits too

- Date: 2026-12-12
- Status: accepted (owner, 12 Dec 2026, project thread "Localize the Copernicus satellite credit": asked "Does the data source hint need to be English even in the German version?", then "Do both fixes": German only, plus the Service information notice)
- Where: `ios/RowFrog/Localization.swift` (`trCredit`), `SatellitePicture.swift` (caption), `LocationPageView.swift` (credits), `web/public/app/i18n.js` (`credit`), `backend/rowfrog/api.py` (`SERVICE_NOTICE`, `ICE_CREDIT`, `ice_credit`), `scripts/publish_static.py` (ice map credit).

## Decision

- English pages keep the notice as the API sends it: "Contains modified Copernicus Sentinel data 2026".
- German pages show "Enthält veränderte Copernicus Sentinel-Daten 2026", the wording of the German translation of the Commission's legal notice published by the Bundesamt für Kartographie und Geodäsie (BKG).
- The credits from the Copernicus Land Monitoring Service add the legal notice for changed Service information, 'Contains modified Copernicus Service information [Year]' (German: 'Enthält veränderte Copernicus Diensteinformationen [Jahr]'): the satellite water estimate (Lake Surface Water Temperature, carried forward with the air temperatures) and the ice map (Lake Ice Extent, in the ice tile and on the satellite card). The year is the reading's or the map's.
- The ice tile's satellite check now has its own credit line; the app's satellite card shows the ice map's credit while the map is on, as the website did.
- Apps show each " · " part of a credit on its own, so the notice keeps its years in either language.
- The website's Data sources page (English) stays as it is.

## Why

- The binding rule is Commission Delegated Regulation (EU) No 1159/2013, Article 8: users "shall inform the public of the source" and, where data "has been adapted or modified", "shall clearly state this". It sets no wording and no language; the regulation is equally authentic in German (Art. 8: "geben die Nutzer der Öffentlichkeit die Quelle dieser Daten und Informationen bekannt"; "ist dies deutlich anzugeben"). https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32013R1159
- The Commission's "Legal notice on the use of Copernicus Sentinel Data and Service Information" gives the English notice 'Contains modified Copernicus Sentinel data [Year]' and says nothing about translation. https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice (same text: https://ewds.climate.copernicus.eu/licences/ec-sentinel)
- BKG's German translation of that notice gives 'Enthält veränderte Copernicus Sentinel-Daten [Jahr]' and states it is a translation of the Commission's notice. https://sg.geodatenzentrum.de/web_public/gdz/lizenz/deu/sentinel_data_legal_notice_deu.pdf
- An English line under German text reads like a mistake (owner's German iPhone screenshot, 12 Dec 2026).

## Turned down

- English only: allowed, but reads out of place on German pages.
- English and German together: the safest reading of the notice, but two lines (or one too long for the smallest iPhone) under every picture.
