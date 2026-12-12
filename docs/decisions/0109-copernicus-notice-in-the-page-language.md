# 0109. The Copernicus notice speaks the page's language

- Date: 2026-12-12
- Status: proposed (owner asked 12 Dec 2026, project thread "Localize the Copernicus satellite credit": "Does the data source hint need to be English even in the German version?" and "Yes, check against the licence")
- Where: `ios/RowFrog/SatellitePicture.swift` (`SatelliteCaption.credit`), `ios/RowFrog/Localization.swift`, `web/public/app/satellite.js` (`satelliteCredit`).

## Decision

- English pages keep the notice as the API sends it: "Contains modified Copernicus Sentinel data 2026".
- German pages show "Enthält veränderte Copernicus Sentinel-Daten 2026", the wording of the German translation of the Commission's legal notice published by the Bundesamt für Kartographie und Geodäsie (BKG).
- The API, the publish script and the website's Data sources page (English) stay as they are.

## Why

- The binding rule is Commission Delegated Regulation (EU) No 1159/2013, Article 8: users "shall inform the public of the source" and, where data "has been adapted or modified", "shall clearly state this". It sets no wording and no language; the regulation is equally authentic in German (Art. 8: "geben die Nutzer der Öffentlichkeit die Quelle dieser Daten und Informationen bekannt"; "ist dies deutlich anzugeben"). https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32013R1159
- The Commission's "Legal notice on the use of Copernicus Sentinel Data and Service Information" gives the English notice 'Contains modified Copernicus Sentinel data [Year]' and says nothing about translation. https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice (same text: https://ewds.climate.copernicus.eu/licences/ec-sentinel)
- BKG's German translation of that notice gives 'Enthält veränderte Copernicus Sentinel-Daten [Jahr]' and states it is a translation of the Commission's notice. https://sg.geodatenzentrum.de/web_public/gdz/lizenz/deu/sentinel_data_legal_notice_deu.pdf
- An English line under German text reads like a mistake (owner's German iPhone screenshot, 12 Dec 2026).

## Turned down

- English only: allowed, but reads out of place on German pages.
- English and German together: the safest reading of the notice, but two lines (or one too long for the smallest iPhone) under every picture.
