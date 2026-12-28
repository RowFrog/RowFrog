# Decisions

Why the app, the backend and the website are as they are: one short file per
decision, numbered in order. Read the relevant ones before changing something
they cover.

Records 1 to 18 were written on 2026-11-12 from the project's notes. Where a
reason or an alternative was not written down at the time, the record says
"Not recorded." rather than guess.

## Adding one

When the owner decides something that shapes the product or the code (a pick
from options, a rule for how work is done), add the next number:
`NNNN-short-title.md` with Date, Status, Where, and the sections Decision, Why
and Turned down. Keep it to a few lines. A later decision that replaces one
sets the old file's status to `replaced by NNNN` instead of deleting it.

Day-to-day details (test steps, switches, workflows) belong in
`docs/handbook.md`, not here.

| # | Date | Decision |
|---|---|---|
| 1 | 2026-10-18 | [iOS first, in SwiftUI, with a Python backend](0001-ios-first-in-swiftui-with-a-python-backend.md) |
| 2 | 2026-10-18 | [Southern Germany first, clubs at the Starnberger See first, an open list](0002-southern-germany-first-clubs-at-the-starnberger-see-first-an.md) |
| 3 | 2026-10-18 | [The app is free; free data sources; waves and ice are calculated](0003-the-app-is-free-free-data-sources-waves-and-ice-are-calculat.md) |
| 4 | 2026-10-18 | [Webcams only with permission](0004-webcams-only-with-permission.md) |
| 5 | 2026-10-18 | [Rowing is only advised while the sun is up](0005-rowing-is-only-advised-while-the-sun-is-up.md) |
| 6 | 2026-10-18 | [Proprietary licence, public repository](0006-proprietary-licence-public-repository.md) |
| 7 | 2026-10-20 | [Forecasts as static files, free hosting first, one address](0007-forecasts-as-static-files-free-hosting-first-one-address.md) |
| 8 | 2026-10-21 | [The app is called "Row Frog"](0008-the-app-is-called-row-frog.md) |
| 9 | 2026-10-24 | [Screenshots on demand](0009-screenshots-on-demand.md) |
| 10 | 2026-10-25 | [The website lives in this repository and follows the app](0010-the-website-lives-in-this-repository-and-follows-the-app.md) |
| 11 | 2026-10-30 | [The newest Xcode decides a merge](0011-the-newest-xcode-decides-a-merge.md) |
| 12 | 2026-11-04 | [Split very large Swift files as they are touched](0012-split-very-large-swift-files-as-they-are-touched.md) |
| 13 | 2026-11-06 | [The rowing light counts water within 1 km of the launch point](0013-the-rowing-light-counts-water-within-1-km-of-the-launch-poin.md) |
| 14 | 2026-11-06 | [Half-and-half dots in the hour of sunrise and sunset](0014-half-and-half-dots-in-the-hour-of-sunrise-and-sunset.md) |
| 15 | 2026-11-06 | [Publish schedule: all clubs four times a day](0015-publish-schedule-all-clubs-four-times-a-day.md) |
| 16 | 2026-11-11 | [One load state for everything the app loads](0016-one-load-state-for-everything-the-app-loads.md) |
| 17 | 2026-11-11 | ["No official warning" instead of naming the service](0017-no-official-warning-instead-of-naming-the-service.md) |
| 18 | 2026-11-12 | [Launch switches: one list, still on in Release](0018-launch-switches-one-list-still-on-in-release.md) |
| 19 | 2026-11-12 | [German texts in a String Catalog](0019-german-texts-in-a-string-catalog.md) |
| 20 | 2026-11-12 | [HSTS for one year right away](0020-hsts-for-one-year-right-away.md) |
| 21 | 2026-11-12 | [Statecharts as shared chart files (D-lite)](0021-statecharts-as-shared-chart-files-d-lite.md) |
| 22 | 2026-11-12 | [Route editor: every edit counts, Save as new, a real Undo](0022-route-editor-every-edit-changes-save-as-new-real-undo.md) |
| 23 | 2026-11-12 | [Club page columns: set by the window, kept when the list moves](0023-club-page-columns-set-by-the-window.md) |
| 24 | 2026-11-12 | [Satellite card opens on the clearest picture when the club is covered](0024-satellite-card-opens-on-clearest-when-club-is-covered.md) |
| 25 | 2026-11-12 | [The table finishes its last night with the coarser model](0025-night-after-48-hours-from-coarser-model.md) |
| 26 | 2026-11-12 | [The lake map's panel is a card at the bottom left on wide screens](0026-lake-map-panel-card-on-wide-screens.md) |
| 27 | 2026-11-12 | [Screen controls: round X at the top left, cards close at their top right, tinted tips](0027-screen-controls-close-x-top-left-tinted-tips.md) |
| 28 | 2026-11-12 | [All saved routes in Settings](0028-all-saved-routes-in-settings.md) |
| 29 | 2026-11-12 | [Cold-water badge: what to do, in words, no temperature](0029-cold-water-badge-words-only.md) |
| 30 | 2026-11-12 | [The lake tile shows its parts as a small table, wind with its direction](0030-lake-tile-parts-as-a-table-with-wind-direction.md) |
| 31 | 2026-11-12 | [iOS 18 or later](0031-ios-18-or-later.md) |
| 32 | 2026-11-12 | [Website tour like the app's, river tip, OpenStreetMap place card](0032-website-tour-river-place-card.md) |
| 33 | 2026-11-12 | [Screenshots cover every device, orientation, browser and scroll position](0033-screenshot-matrix-app-and-website.md) |
| 34 | 2026-11-12 | [Build numbers from the commit count, commit in About](0034-build-numbers.md) |
| 35 | 2026-11-12 | [Tip pacing and the tips audit](0035-tip-pacing-and-audit.md) |
| 36 | 2026-11-14 | [Wind, waves and visibility under the hours in the large widgets](0036-widget-hour-lines.md) |
| 37 | 2026-11-14 | [App and website detail check: the owner's picks](0037-app-web-detail-check-picks.md) |
| 38 | 2026-11-14 | [Routes reach the browser by link first, GPX export second](0038-route-links-and-gpx-export.md) |
| 39 | 2026-11-15 | [One update time, the model run by its name, "Now" for the running hour](0039-times-on-the-club-page.md) |
| 40 | 2026-11-15 | [Forecast rain starts an hour before its row, never before the radar's end](0040-rain-start-hour-before.md) |
| 41 | 2026-11-15 | [Widget: red night dot on a night band, day bars on one clock axis](0041-widget-night-dot-and-day-bars.md) |
| 42 | 2026-11-15 | [Schneeregen from rain and snowfall, asked only in the cold band](0042-schneeregen-cold-band.md) |
| 43 | 2026-11-16 | [Every hourly rain value is shown under the hour it fell](0043-rain-under-the-hour-it-fell.md) |
| 44 | 2026-11-16 | [Without internet the last forecast shows, and downloads give up sooner](0044-last-forecast-without-internet.md) |
| 45 | 2026-11-17 | [The rain chart marks where the radar hands over to the forecast](0045-radar-handover-in-rain-chart.md) |
| 46 | 2026-11-17 | [A cold start shows the last page at once; a first start shows sweeping stand-in cards](0046-cold-start-shows-the-last-page.md) |
| 47 | 2026-11-17 | [Small lake maps stand on the street map, as the lake view](0047-small-lake-maps-on-the-street-map.md) |
| 48 | 2026-11-17 | [The Row Frog icon's long-press menu: home base, lake view, rain radar, last opened club](0048-home-screen-quick-actions.md) |
| 49 | 2026-11-17 | [The tour fits the screen: Next always in sight, side by side when wider than tall](0049-tour-fits-the-screen.md) |
| 50 | 2026-11-19 | [The club list's cards: tight numbers, the text beside them gets the room](0050-club-list-cards-balance.md) |
| 51 | 2026-11-19 | [Only the real app and the website count as use](0051-only-real-use-counts.md) |
| 52 | 2026-11-20 | [Out of season the warnings card says the storm lights are off, in one fixed order](0052-storm-lights-off-season.md) |
| 53 | 2026-11-20 | [The sunset count sits at the sun, reasons go red first, a unit takes its value's colour](0053-sunset-count-at-the-sun-red-first.md) |
| 54 | 2026-11-20 | [The top of a club page has no bar: the cards blur away under the buttons](0054-soft-top-edge-on-club-pages.md) |
| 55 | 2026-11-20 | [One lock file per kind of software; every system installs from it](0055-same-versions-everywhere.md) |
| 56 | 2026-11-21 | [Where a pass took no picture, the satellite picture is grey and the "i" is filled](0056-satellite-gap-grey-with-filled-info.md) |
| 57 | 2026-11-22 | [Dependabot may be the author of its own commits on main](0057-dependabot-may-author-its-commits.md) |
| 58 | 2026-11-22 | [The app runs on Python 3.14.8](0058-app-python-3-14-8.md) |
| 59 | 2026-11-22 | [The publish state is kept in two packed files, written only when changed](0059-publish-state-in-two-packed-files.md) |
| 60 | 2026-11-22 | [Wind shows one number when mean and gust round the same; hour tables keep both](0060-wind-once-when-mean-and-gust-round-the-same.md) |
| 61 | 2026-11-22 | [One reason line per thing near the launch point; the ice line only at 3 °C or colder](0061-one-line-per-thing-and-ice-line-at-3-c.md) |
| 62 | 2026-11-22 | [In columns the warnings card spans the page, and warnings for the same place and time are one block](0062-warnings-tile-in-columns.md) |
| 63 | 2026-11-22 | [The soft blur at the top of the club pages is the app's own, with no bar per page](0063-own-soft-blur-at-the-top-of-club-pages.md) |
| 64 | 2026-11-22 | [The small print at a club page's end sits on the cards' plate over a picture](0064-small-print-on-the-card-plate.md) |
| 65 | 2026-11-27 | [The widget's day bars show the sunrise and sunset hours, part night](0065-widget-sunrise-and-sunset-hours-part-night.md) |
| 66 | 2026-11-27 | [The night reason and the info-only warning line each fit on one line](0066-short-night-and-info-only-lines.md) |
| 67 | 2026-11-28 | [The app runs on Python 3.14.10](0067-app-python-3-14-10.md) |
| 68 | 2026-11-27 | [The Mac's scripts find their tools by name, MacPorts first](0068-mac-tools-found-by-name.md) |
| 69 | 2026-11-28 | [Every outside call is logged by category, used or other, on D1 and the Pi](0069-calls-by-category.md) |
| 70 | 2026-11-28 | [The small print at a club page's end is a card](0070-small-print-at-page-end-is-a-card.md) |
| 71 | 2026-11-29 | [The forecast run logs where its time goes, stops waiting for services that are down, and paces Copernicus by the minute](0071-run-timing-outage-rule-copernicus-pacing.md) |
| 72 | 2026-11-29 | [The browser may keep the website's files, but asks each time](0072-website-files-kept-by-the-browser.md) |
| 73 | 2026-11-29 | [Costs page: limits, Day / Month switch and export](0073-costs-page-limits-month-and-export.md) |
| 74 | 2026-11-29 | [Each job run goes to the usage counter, with its failures and the network state](0074-job-runs-to-the-usage-counter.md) |
| 75 | 2026-11-29 | [Costs data kept 25 months; periods, comparison, filters and limits over time](0075-costs-retention-periods-filters.md) |
| 76 | 2026-11-29 | [What each club and lake costs, per UTC day](0076-costs-per-club-and-lake.md) |
| 77 | 2026-11-29 | [Limits kept under 70 %, Open-Meteo also by any 60 minutes and 24 hours, R2 by its billing period](0077-limit-margin-windows-r2-period.md) |
| 78 | 2026-11-29 | [The Worker tags /v1 files with R2's own tag](0078-r2-tag-for-v1-files.md) |
| 79 | 2026-11-29 | [Weather map files packed at zlib level 6](0079-map-files-zlib-level-6.md) |
| 80 | 2026-11-29 | [Four clubs' inputs load side by side](0080-club-inputs-four-at-once.md) |
| 81 | 2026-11-29 | [The publisher lists the files gone since the last run](0081-deleted-files-list-for-the-last-copy.md) |
| 82 | 2026-11-29 | [Swift lint fails CI one rule at a time](0082-swift-lint-one-rule-at-a-time.md) |
| 83 | 2026-11-29 | [The website enforces its Content Security Policy](0083-website-csp-enforced.md) |
| 84 | 2026-11-29 | [The pages before the app follow one statechart](0084-first-start-gate-statechart.md) |
| 85 | 2026-11-29 | [One swift-format pass, then the formatting rules are enforced](0085-swift-formatting-pass.md) |
| 86 | 2026-11-30 | [Two supported hooks for offline runs: RW_TRANSPORT and RW_FROZEN_NOW](0086-offline-hooks.md) |
| 87 | 2026-12-03 | [Visibility comes from DWD's own ICON-D2 and ICON-EU files](0087-visibility-from-dwd.md) |
| 88 | 2026-12-03 | [The app runs on Python 3.15.2](0088-app-python-3-15-2.md) |
| 89 | 2026-12-03 | [DWD's new folders: visibility from ICON-D2-RUC, maps from the native grid](0089-visibility-from-icon-d2-ruc.md) |
| 90 | 2026-11-30 | [Radar from DWD's open-data file; lake warning areas and ice masks kept between runs](0090-radar-file-kept-areas-and-ice-masks.md) |
| 91 | 2026-12-03 | [A coverage floor per part fails CI when coverage drops](0091-coverage-floor.md) |
| 92 | 2026-12-04 | [A new logic file comes with its tests](0092-new-file-needs-a-test.md) |
| 93 | 2026-12-04 | [Skip on every tour page; the club pages wait until the tour ends](0093-tour-skip-and-pages-after-tour.md) |
| 94 | 2026-12-04 | [The forecast run checks each file it writes against its schema (report only)](0094-forecast-run-checks-what-it-writes.md) |
| 95 | 2026-12-04 | [Lake colours and zone notes are worked out off the main thread](0095-lake-colours-off-the-main-thread.md) |
| 96 | 2026-12-05 | [Trial: club forecasts from DWD's own model runs, one model after the other](0096-dwd-ladder-trial.md) |
| 97 | 2026-12-05 | [Start-up and return timings go into the diagnosis log](0097-start-up-timings-in-the-diagnosis-log.md) |
| 98 | 2026-12-06 | [Call lines carry their bytes; DWD model files by model; R2 uploads by kind](0098-call-lines-carry-bytes-and-dwd-models.md) |
| 99 | 2026-12-06 | [Helper and thread counts follow the machine's cores](0099-helper-counts-follow-the-cores.md) |
| 100 | 2026-12-06 | [The Pi's RowFrog files get lower-case names, old months included](0100-lower-case-file-names-on-the-pi.md) |
| 101 | 2026-12-06 | [Helpers by the work expected, as a switchable trial](0101-helpers-by-expected-work.md) |
| 102 | 2026-12-09 | [A fresh start's first frame builds only what is on screen](0102-first-frame-builds-what-is-on-screen.md) |
| 103 | 2026-12-09 | [One lake green everywhere](0103-one-lake-green-everywhere.md) |
| 104 | 2026-12-09 | [Lake view inputs load side by side](0104-lake-inputs-side-by-side.md) |
| 105 | 2026-12-10 | [Satellite pictures side by side](0105-pictures-side-by-side-trial.md) |
| 106 | 2026-12-12 | [Fog visibility: blend of ECMWF IFS and humidity](0106-fog-visibility-blend.md) |
| 107 | 2026-12-12 | [Fog: keep DWD's raw values to compute visibility ourselves (test)](0107-fog-inputs-test.md) |
| 108 | 2026-12-12 | [Coming back to the app redraws only what changed](0108-coming-back-redraws-only-what-changed.md) |
| 109 | 2026-12-12 | [The Copernicus notices: in the page's language, and on the Land Monitoring credits too](0109-copernicus-notice-in-the-page-language.md) |
| 110 | 2026-12-12 | [Measuring code that has answered its question comes out](0110-measuring-code-cleanup.md) |
| 111 | 2026-12-12 | [GKD: two pages at a time](0111-gkd-two-at-a-time.md) |
| 112 | 2026-12-12 | [A coding guideline after Clean Code](0112-coding-guideline.md) |
| 113 | 2026-12-13 | [Putting the coding guideline into practice](0113-guideline-in-practice.md) |
| 114 | 2026-12-13 | [Model run check: keep the run, ask again, and a busy Open-Meteo is not down](0114-model-run-check-busy-is-not-down.md) |
| 115 | 2026-12-13 | [Transition code ends](0115-transition-code-ends.md) |
| 116 | 2026-12-13 | [Weather batches: a short wait after a busy answer, none while Open-Meteo is down](0116-weather-batch-retry-waits.md) |
| 117 | 2026-12-14 | [Changed lines of a pull request are at least 80 % covered](0117-changed-lines-covered.md) |
| 118 | 2026-12-14 | [Data bots hand in a pull request instead of pushing to main](0118-data-bots-hand-in-a-pull-request.md) |
| 119 | 2026-12-14 | [GitHub as a working backup for the Pi's forecast run](0119-github-as-backup-for-the-pi.md) |
| 120 | 2026-12-14 | [A cold start reads the first page's kept files ahead](0120-cold-start-reads-ahead.md) |
| 121 | 2026-12-14 | [The sunrise sentence and the "Jetzt" row follow the 48-hour table](0121-sunrise-sentence-and-now-row-follow-the-table.md) |
| 122 | 2026-12-18 | [The iOS info jobs run on Apple Silicon, with Intel as the fallback](0122-info-jobs-on-apple-silicon-with-intel-fallback.md) |
| 123 | 2026-12-18 | [Weather map files packed side by side](0123-map-files-packed-side-by-side.md) |
| 124 | 2026-12-18 | [Weather map tile cells kept between runs](0124-map-tile-cells-kept-between-runs.md) |
| 125 | 2026-12-18 | [Discharge limit per river gauge, and old discharge counts as missing](0125-discharge-limit-per-river-gauge.md) |
| 126 | 2026-12-20 | [DWD downloads in their own job, twice an hour](0126-dwd-downloads-in-their-own-hourly-job.md) |
| 127 | 2026-12-20 | [Lake views from the DWD ladder: a shadow first](0127-lake-views-from-the-dwd-ladder-shadow.md) |
| 128 | 2026-12-20 | [Open-Meteo: 450 calls a minute, and an hourly limit of 4,000 / 4,500](0128-open-meteo-450-a-minute-and-an-hourly-limit.md) |
| 129 | 2026-12-20 | [Feels-like as Open-Meteo works it out, with DWD's sunshine and dew point](0129-feels-like-as-open-meteo-with-dwd-sun-and-dew-point.md) |
| 130 | 2026-12-20 | [Lake warnings per part of the lake](0130-lake-warnings-per-part.md) |
| 132 | 2026-12-21 | [Dynamic helpers and eight club inputs at once by default](0132-dynamic-helpers-and-eight-club-inputs-by-default.md) |
| 133 | 2026-12-21 | [Credits name only the place's own sources](0133-credits-name-only-the-place-s-own-sources.md) |
| 134 | 2026-12-21 | [The 48-hour table starts with the running hour](0134-the-48-hour-table-starts-with-the-running-hour.md) |
| 135 | 2026-12-21 | ["Data from" and "Updated" in local time, each model's run in the update sheet](0135-data-from-and-updated-in-local-time.md) |
| 136 | 2026-12-24 | [One wind line, and a red lake names its own wind or waves first](0136-one-wind-line-and-the-lake-s-own-cause-first.md) |
| 137 | 2026-12-25 | [The Costs page counts all four Pi page addresses](0137-costs-count-all-four-pi-page-addresses.md) |
| 138 | 2026-12-26 | [DWD warn cell lookups use addresses of at most 5,000 characters](0138-dwd-lookup-addresses-at-most-5000-characters.md) |
| 139 | 2026-12-26 | [TLS key log for the map server while the Pi records its traffic](0139-tls-key-log-for-the-map-server-during-the-capture.md) |
| 140 | 2026-12-26 | [Lake warn cell lookups: several at once, every error caught](0140-lake-warn-cell-lookups-at-once-every-error-caught.md) |
| 141 | 2026-12-28 | [Club forecast schema allows the nulls the app has always written](0141-club-forecast-nulls-the-app-already-writes.md) |
