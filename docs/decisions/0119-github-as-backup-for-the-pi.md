# 0119. GitHub as a working backup for the Pi's forecast run

- Date: 2026-12-14
- Status: accepted (owner, 14 Dec 2026)
- Where: `.github/workflows/publish-backend.yml`, handbook ("Publish forecasts", "GitHub as backup for the Pi")

## Decision

GitHub stays a backup for the Raspberry Pi's forecast run, disabled while the Pi
publishes. The "Publish forecasts" workflow, retired on 29 Nov 2026 because it
wrote to the removed `gh-pages` branch, uploads to the same R2 bucket as the Pi
instead, so enabling it really takes over. Every run first lists the club files
on R2 and stops while the newest is less than 75 minutes old, so a forgotten
switch never makes two publishers use Open-Meteo's daily calls twice. It never
deletes on R2 beyond the files its own run removed (`deleted_files.txt`).

## Why

The owner wants GitHub as a fallback while the Pi is the only publisher, and the
old workflow could no longer stand in for it. The other disabled GitHub
workflows (Usage limits, Model check, Forecast timer, Usage counter, Live data
check, Place suggestions, OSM club places) stay as they are, disabled.

## End

Review when the forecast server move (Pi or a rented server) is decided.
