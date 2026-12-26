#!/usr/bin/env python3
"""Write the backend's answers as static files, which api.rowfrog.com serves.

Usage (from the repository root, after `pip install -e backend`):
    python3 scripts/publish_static.py OUT_DIR [--clubs confirmed|all] [--state FILE]

Calls the same functions the FastAPI app serves (no web server or test client)
and writes each answer at its API path, without a file extension:
    OUT_DIR/lakes/index                 = GET /lakes/index (the lake list)
    OUT_DIR/countries/index             = GET /countries/index (countries with clubs)
    OUT_DIR/countries/<cc>/lakes        = GET /countries/<cc>/lakes (one country's waters and clubs)
    OUT_DIR/lakes/<id>/view             = GET /lakes/<id>/view
    OUT_DIR/clubs/<id>/forecast         = GET /clubs/<id>/forecast
    OUT_DIR/clubs/<id>/models/<m>/forecast  the same with another weather model,
                                        for the confirmed clubs (hidden model picker)
So the app reads the files with the same paths as from a live backend, and
moving to a real server later only changes where api.rowfrog.com points.
With the Copernicus account (CDSE_CLIENT_ID / CDSE_CLIENT_SECRET) it also
writes Sentinel-2 pictures of each lake and, in winter, the satellite ice map:
    OUT_DIR/lakes/<id>/satellite        dates, cloud, picture box, credit
    OUT_DIR/lakes/<id>/satellite-latest.jpg, satellite-clearest.jpg, ice.png
    OUT_DIR/lakes/<id>/satellite-<kind>-tiles/<row>-<col>.jpg   10 m tiles of lakes too big for one picture
    OUT_DIR/lakes/<id>/satellite-<kind>-overview.jpg            2500 px overview of the biggest ones
After each new ICON-D2 run (every 3 hours) it also writes the weather maps
from DWD's open model data (rowfrog.sources.icon_d2_maps), no Open-Meteo calls:
    OUT_DIR/maps/index, OUT_DIR/maps/<tile>/<value>

"confirmed" rebuilds the clubs people use (when the usage counter is missing or does not
answer, the clubs in data/locations.json), "all" every club in the catalogs too.
Warnings, water temperatures and, for the clubs people use, DWD's rain
radar (the widget's radar line) are fresh in every file, but weather is
loaded only when the weather model
has a new run for it (WEATHER_HOURS), to stay within Open-Meteo's free
10,000 calls a day; between loads the --state file (kept between runs)
holds the last forecast. A club whose forecast fails keeps its
previous file, which still shows when it was made.

Which clubs and lakes are "used" comes from the usage counter in front of
api.rowfrog.com (rowfrog.usage); when it is missing or silent, the
confirmed clubs count as used and the rest follow the fixed schedule.
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import dataclasses
import functools
import gzip
import hashlib
import json
import logging
import lzma
import math
import multiprocessing
import os
import pickle
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import httpx

from rowfrog import (
    api,
    call_log,
    club_forecast,
    file_schema,
    helper_plan,
    ice,
    lake_view,
    limits,
    locations,
    outage,
    outlines,
    place_log,
    run_state,
    sleet,
    source_status,
    timing,
    water_estimate,
    water_log,
    water_stations,
    weather_models,
)
from rowfrog.api import LOCAL
from rowfrog.errors import Unavailable
from rowfrog.plain_json import plain
from rowfrog.sources import (
    dwd_radar,
    dwd_warnings,
    fog_blend,
    gkd,
    lake_ice_satellite,
    lake_temperature_satellite,
    open_meteo,
    sentinel2,
)

try:  # the usage counter (PR #15) may not be part of this checkout yet
    from rowfrog import usage
except ImportError:
    usage = None

# Offline runs only (Pi simulator, tests): RW_TRANSPORT answers every request with sample data,
# RW_FROZEN_NOW fixes the clock (rowfrog/offline.py, decision 0086). Unset, this does nothing.
# Here at import, so the "spawn" worker processes install them too.
import contextlib

from rowfrog import offline  # noqa: E402

offline.install()

# Points per Open-Meteo request. Loading forecasts in batches takes a few
# requests instead of one per point; single requests from GitHub's shared
# runners often timed out or were refused.
BATCH = 50
# Waits before retrying a failed batch, in seconds. After "429 too many requests" past Open-Meteo's
# per-minute limit; after a 503 or a timeout only briefly: from 23 Nov to 13 Dec 2026 (985 runs) a
# batch failed once in 3 runs, always a 503 or timeout, and the next attempt always worked.
RETRY_WAITS = (65, 120)
BUSY_RETRY_WAITS = (10, 30)
# Hours loaded per forecast: two days from now, the longest wait for the next load and the
# night after the two days (api.FETCH_HOURS).
FETCH_HOURS = api.FETCH_HOURS

# ICON-D2 runs every 3 hours (00, 03, ... UTC) and its forecast is ready
# about READY_AFTER later. Loading more often brings nothing new.
READY_AFTER = timedelta(hours=2, minutes=30)
# Model runs noted in the availability log (v1/status/model-runs): two weeks.
MODEL_RUNS_KEPT = 112
# A "newest" run older than this is not believed (a new ICON-D2 run comes every 3 hours, ready
# about 1.5 hours after it starts): the runs fall back to the clock, as when Open-Meteo can't be asked.
# Open-Meteo's meta.json for dwd_icon_d2 stayed at the 30 Nov 15 UTC run, and no weather loaded until 2 Dec.
MODEL_RUN_MAX_AGE = timedelta(hours=6)
# Open-Meteo answers meta.json with 503 now and then at the full hour (14 of 704 runs, 29 Nov to
# 13 Dec 2026, all at :00, the :30 run always got through). After a 503 or a timeout the check asks
# again, at these seconds from its start; an ask that ran past its time is followed at once, and
# no ask waits beyond MODEL_RUN_CHECK_S, so the check never holds a run longer than that.
# A 503 to these asks does not count toward the outage rule's "down" for Open-Meteo (outage.py,
# point 8); a timeout does, so the check stops one short of DOWN_AFTER_TIMEOUT counted failures:
# the check alone never takes Open-Meteo down for the run's weather calls.
MODEL_RUN_ASKS_AT_S = (0, 10, 30)
MODEL_RUN_CHECK_S = 40
WEATHER_HOURS = {"used": 3, "other": 6, "other with usage": 12}
# Finding 10 of the code review (2026-11-04): anyone can request forecasts,
# so someone could mark hundreds of different clubs as used, which moves them
# all to 3-hourly loads and uses up Open-Meteo's free calls. When this is above
# 0, at most this many clubs (and lakes) newly count as used per day, the most
# loaded first; clubs used on earlier days are never held back.
# OFF (0) FOR NOW. Owner decision: switch it on before launch (e.g. 50).
NEW_USED_PER_DAY = 0
# The 8-day outlook for the conditions charts costs about 2.4 calls per club
# (14 variables plus a UV call), so it is loaded for used clubs only, after
# every model run (3 hours): about 19 calls a day per used club.
OUTLOOK_HOURS = 3
# The model a club's weather run names when its weather came from the DWD ladder (its first, finest model).
LADDER_MODEL = "ICON-D2-RUC"

# With the DWD ladder, an outlook may end this many hours short of 168 (decision 0096).
OUTLOOK_SHORT_OK = 3
# Lakes nobody uses are loaded twice a day, in the first run from these UTC hours: not an all-clubs run
# (04, 10, 16, 22 UTC) and not a weather maps run (every 3 h at :30), so no single run takes too many calls
# (decision 0126 step 5, 23 Dec 2026; until then about 04:30 and 16:30 UTC, with the D2 maps).
LAKE_OTHER_LOOKS = (5, 17)

# The satellite ice map comes once a day from an afternoon pass; it is looked
# for in the morning and the evening (UTC).
ICE_MAP_LOOKS = (6, 18)

# Satellite lake temperatures (Copernicus LSWT, Landsat) are looked for once a day, from this hour (UTC).
WATER_SATELLITE_HOUR = 6

# How often a lake is looked at for new Sentinel-2 pictures, and how many lakes one run looks at.
PICTURE_REFRESH = {"used": timedelta(days=1), "other": timedelta(days=5)}
# Bumped when the search changes, so every lake is looked at again on the next run.
PICTURE_SEARCH_VERSION = 4
# Lakes looked at with versions before this one get the long first search.
PICTURE_FIRST_SEARCH_BEFORE = 3
PICTURES_PER_RUN = 40
# Requests for sharp tiles per run (Bodensee takes 40 a picture), so the first
# run after they came, or a run with many new passes, doesn't run too long.
# Pictures left without tiles get them in the next runs.
SHARP_TILES_PER_RUN = 100
SHARP_RETRY = timedelta(hours=3)

# Each club's DWD warn cell (its municipality) is looked up once and again
# after this many days; then a few queries read the local warnings of every
# club, instead of one query per club and run. The cell is kept with the launch
# point it was looked up for: a club whose launch point moves is looked up again
# in the next run, so it never gets another town's warnings (stale copies audit #9).
WARN_CELL_DAYS = 90
# Cells kept before the launch point was stored (Dec 2026) are looked up again a
# few per run, so the first run after the change isn't slowed by every club at once.
WARN_CELL_RENEW_OLD = 64
# Cell lookups at the same time (only the first run looks up every club).
WARN_CELL_LOOKUPS = 8


# A lake view whose weather was loaded longer ago than this counts as old in
# the run's log line: the 12-hour schedule for lakes nobody uses plus an hour.
VIEW_WEATHER_OLD = timedelta(hours=13)


class RunCounts:
    """What one run did, for the log lines after each step and the run summary
    at the end (run_summary). Club and lake ids map to the last state they had
    in the run, so a lake built in both parts of an all-clubs run counts once."""

    def __init__(self) -> None:
        self.clubs: dict[str, str] = {}  # club -> "fresh", "kept" or "none" (its weather)
        self.lakes: dict[str, str] = {}  # lake -> the same
        self.views: list[str] = []  # lake views written
        self.empty_views: list[str] = []  # written with no wind or no waves in any hour
        self.old_views: list[str] = []  # written from weather older than VIEW_WEATHER_OLD
        self.forecasts = 0  # club forecasts written
        self.no_water: dict[str, int] = {"no station": 0, "station without reading": 0}
        self.old_water = 0  # club forecasts with a water reading older than gkd.MAX_AGE
        self.sleet_clubs: set[str] = set()  # clubs asked for rain and snowfall (sleet.py)
        self.sleet_calls = 0.0  # what that cost in Open-Meteo calls, also inside open_meteo.calls_counted
        # The ICON-D2 run Open-Meteo named (its start, ISO), "unknown" when it could not be asked,
        # "too-old" when the run it named was older than MODEL_RUN_MAX_AGE; None when not asked.
        self.model_run: str | None = None


class PublishRun:
    """What one publish run knows while it runs, in one place instead of module globals.
    main() fills it in; the steps read it and add to it (finding 2 of the code review).
    A plain class: the tests load this script without a module entry, which dataclasses need."""

    def __init__(self) -> None:
        # Open-Meteo's newest ICON-D2 run, asked at the start of each run (meta.json).
        # With it a run loads weather only once the new model run is really there,
        # however late it comes; without it (the question failed) READY_AFTER is assumed.
        self.model_run: open_meteo.ModelRun | None = None
        self.counts = RunCounts()
        # The ladder of this run (RW_DWD_LADDER=on: loaded before the club weather; shadow: at the end).
        self.ladder: LadderWeather | None = None
        # Sentinel-2 tiles the run may still load for sharp lake pictures.
        self.sharp_tiles_left = SHARP_TILES_PER_RUN
        # The run's State.file_prints; None writes as before, comparing with each published file in full.
        self.file_prints: dict[str, tuple[str, int, int]] | None = None
        # The output folder; the prints are kept by path inside it, so they stay short in the state file.
        self.file_prints_root: Path | None = None
        # Each changed /v1 file is checked against its schema before it is written (decision 0094).
        self.schema_check: file_schema.Checker | None = None
        self.schema_seconds = 0.0
        self.schema_skipped = 0
        # Sends each written file to R2 while the run goes on (PUBLISH_UPLOAD); None when not set.
        self.uploader: Uploader | None = None
        # Lakes whose pictures Copernicus refused twice (429) in a run: first in the next run.
        self.deferred_pictures: Path | None = None
        # Folder of the long-running water temperature log (water_log.py); set next to --state, else no log.
        self.water_log: Path | None = None
        # Folder of the weather maps' kept tile cells (decision 0124); set next to --state, else none kept.
        self.map_cells: Path | None = None
        # What this run's saves wrote: (file, bytes), and the seconds spent reading and saving the state.
        self.state_writes: list[tuple[str, int]] = []
        self.state_seconds = {"load": 0.0, "save": 0.0}

this_run = PublishRun()


def _utc(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%d %b %H:%M UTC")


class Load(NamedTuple):
    """One weather load: the ids that were due, those that came fresh and the forecast points asked."""

    due_ids: list[str]
    fresh: set[str]
    points: int


def weather_line(what: str, load: Load, saved: dict, ids: list[str]) -> str:
    """One line on a weather load: how many were due, came fresh, failed, kept
    their earlier forecast (and how old the oldest is) or have none at all.
    `saved` is the state's id -> (loaded, ...) after the load."""
    due_ids, fresh, points = load
    kept = [i for i in ids if i not in fresh and i in saved]
    oldest = min((saved[i][0] for i in kept), default=None)
    none = [i for i in ids if i not in saved]
    return (
        f"  {what} weather: {len(due_ids)} due, {len(fresh)} loaded fresh ({points} points),"
        f" {len(due_ids) - len(fresh)} failed, {len(kept)} kept from earlier"
        f"{f' (oldest {_utc(oldest)})' if oldest else ''}, {len(none)} with none"
    )


def view_is_empty(body: dict) -> bool:
    """A lake view with no wind speed or no wave height in any hour: the map would show nothing."""
    hours = body.get("hours") or []
    wind = any(w.get("speedMs") is not None for h in hours for w in h.get("wind") or [])
    waves = any(h.get("wavesMm") for h in hours)
    return not (wind and waves)


def count_club_water(club: locations.Club, body: dict, now: datetime, lakes: dict[str, locations.Lake] | None = None) -> None:
    """Counts the club forecasts without a measured water temperature (with or
    without a station) and those whose reading is older than gkd.MAX_AGE."""
    this_run.counts.forecasts += 1
    water = body.get("waterTemperature")
    if water is None:
        # Reading the catalog again for every club cost about 0.3 s of Pi CPU per club.
        lake = (lakes if lakes is not None else locations.load().lakes).get(club.lake_id)
        station = water_stations.for_club(club, lake) if lake else None
        this_run.counts.no_water["station without reading" if station else "no station"] += 1
    elif now - datetime.fromisoformat(water["measuredAt"]) > gkd.MAX_AGE:
        this_run.counts.old_water += 1


def water_lines() -> list[str]:
    """One line per water network (GKD, PEGELONLINE, BAFU): what its stations did this run."""
    return [api.run.water_counts[n].line(n) for n in run_state.WATER_NETWORK_NAMES]


def run_summary(started: datetime, finished: datetime) -> str:
    """The run in one line, last in the log, so `journalctl -u rowfrog-publish | grep "run summary"` lists every run."""

    def states(d: dict[str, str]) -> str:
        values = list(d.values())
        return f"{values.count('fresh')} fresh/{values.count('kept')} kept/{values.count('none')} none"

    water = ", ".join(
        f"{name} {len(api.run.water_counts[n].readings)}/{len(api.run.water_counts[n].asked)}"
        for n, name in run_state.WATER_NETWORK_NAMES.items()
    )
    minutes = (finished - started).total_seconds() / 60
    return (
        f"run summary ({_utc(started)}, {minutes:.1f} min): clubs {states(this_run.counts.clubs)} · lakes {states(this_run.counts.lakes)}"
        f" · water with a value/asked {water}"
        f" · forecasts {this_run.counts.forecasts}, {sum(this_run.counts.no_water.values())} without water"
        f" · lake views {len(this_run.counts.views)}, {len(this_run.counts.empty_views)} empty, {len(this_run.counts.old_views)} older than"
        f" {VIEW_WEATHER_OLD.total_seconds() / 3600:.0f} h"
    )


def run_counts() -> dict:
    """The run summary's figures as data, for the run's row on the Costs page (call_log.run_info)."""

    def states(d: dict[str, str]) -> dict[str, int]:
        values = list(d.values())
        return {k: values.count(k) for k in ("fresh", "kept", "none")}

    return {
        "clubs": states(this_run.counts.clubs),
        "lakes": states(this_run.counts.lakes),
        "forecasts": this_run.counts.forecasts,
        "without_water": sum(this_run.counts.no_water.values()),
        "views": len(this_run.counts.views),
        "empty_views": len(this_run.counts.empty_views),
        "old_views": len(this_run.counts.old_views),
        "model_run": this_run.counts.model_run,
        "water": {name: [len(api.run.water_counts[n].readings), len(api.run.water_counts[n].asked)]
                  for n, name in run_state.WATER_NETWORK_NAMES.items()},
    }


def last_ready(now: datetime, every_hours: int, offset: timedelta = timedelta()) -> datetime:
    """When the newest forecast run (every `every_hours` from 00 UTC) became ready."""
    delay, latest = READY_AFTER, now
    if this_run.model_run and this_run.model_run.available <= now:
        # Nothing newer than Open-Meteo's newest run counts, and its delay stands for the older runs too.
        delay, latest = max(this_run.model_run.available - this_run.model_run.started, timedelta()), this_run.model_run.available
    base = latest - delay - offset
    run = base.replace(hour=base.hour - base.hour % every_hours, minute=0, second=0, microsecond=0)
    return run + delay + offset


def seconds_now() -> float:
    """The clock the model run check keeps its times by (a function so the tests can step it)."""
    return time.monotonic()


def busy(error: httpx.HTTPError) -> bool:
    """A failure worth asking again: a server error (5xx) or no answer in time. Not a failed
    connect (the outage rule checks the network then) and not a request the rule held back."""
    if outage.is_down(error):
        return False
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code >= 500
    return isinstance(error, httpx.TimeoutException) and not isinstance(error, httpx.ConnectTimeout)


def counts_for_outage(error: httpx.HTTPError) -> bool:
    """Whether the outage rule counts this failed ask toward "down" (a 5xx of the check does not, outage.py point 8)."""
    return not isinstance(error, httpx.HTTPStatusError)


def last_seen_run(state: State, now: datetime) -> open_meteo.ModelRun | None:
    """The newest run noted in an earlier publish, while not older than MODEL_RUN_MAX_AGE.
    One failed ask of Open-Meteo's meta.json then keeps the club page's "Model run" line
    and the loads by run; on 13 Dec 2026 12 UTC a failed ask loaded the used clubs again
    by the clock and wrote their files without the run (decision 0039)."""
    if not state.model_runs:
        return None
    last = state.model_runs[-1]
    run = open_meteo.ModelRun(datetime.fromisoformat(last["started"]), datetime.fromisoformat(last["available"]))
    return run if now - run.started <= MODEL_RUN_MAX_AGE else None


def check_model_run(state: State, now: datetime) -> None:
    """Asks Open-Meteo for its newest ICON-D2 run and notes when each run came,
    so the timer can later be set to when the runs really arrive."""

    async def ask() -> open_meteo.ModelRun:
        start, counted = seconds_now(), 0
        async with httpx.AsyncClient() as client:
            for n, at in enumerate(MODEL_RUN_ASKS_AT_S):
                await asyncio.sleep(max(at - (seconds_now() - start), 0))
                left = MODEL_RUN_CHECK_S - (seconds_now() - start)
                try:
                    return await open_meteo.newest_run(client, timeout=min(open_meteo.META_TIMEOUT_S, left),
                                                       busy_is_not_down=True)
                except httpx.HTTPError as e:
                    asks_left = MODEL_RUN_ASKS_AT_S[n + 1:]
                    counted += counts_for_outage(e)
                    # Never the failure that would take Open-Meteo down for the run's weather calls.
                    if (not asks_left or not busy(e) or seconds_now() - start >= MODEL_RUN_CHECK_S
                            or counted >= outage.DOWN_AFTER_TIMEOUT - 1):
                        raise
                    what = f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else e.__class__.__name__
                    print(f"  newest model run: {what} after {seconds_now() - start:.0f} s, asking again at {asks_left[0]} s")

    try:
        this_run.model_run = asyncio.run(ask())
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        this_run.counts.model_run = "unknown"
        this_run.model_run = last_seen_run(state, now)
        if this_run.model_run:
            print(f"  newest model run unknown ({e!r}); keeping the run seen last, {this_run.model_run.started:%d %b %H:%M}Z")
        else:
            print(f"  newest model run unknown ({e!r}); assuming each is ready {READY_AFTER} after it starts")
        return
    run = this_run.model_run
    print(f"  ICON-D2 run {run.started:%d %b %H:%M}Z on Open-Meteo since {run.available:%H:%M}Z "
          f"({(run.available - run.started).total_seconds() / 3600:.2f} h after it started), asked {now:%H:%M}Z")
    if now - run.started > MODEL_RUN_MAX_AGE:
        this_run.model_run = None
        this_run.counts.model_run = "too-old"
        print(f"  WARNING: that run is {(now - run.started).total_seconds() / 3600:.1f} h old, more than "
              f"{MODEL_RUN_MAX_AGE.total_seconds() / 3600:.0f} h; not believed, assuming each is ready {READY_AFTER} after it starts")
        return
    this_run.counts.model_run = run.started.isoformat()
    if not state.model_runs or state.model_runs[-1]["started"] != run.started.isoformat():
        state.model_runs.append({"started": run.started.isoformat(), "available": run.available.isoformat(),
                                 "seen": now.replace(microsecond=0).isoformat()})
        del state.model_runs[:-MODEL_RUNS_KEPT]


def due(loaded: datetime | None, now: datetime, every_hours: int, offset: timedelta = timedelta()) -> bool:
    return loaded is None or loaded < last_ready(now, every_hours, offset)


def ice_map_due(checked: datetime | None, now: datetime) -> bool:
    return due_at(checked, now, ICE_MAP_LOOKS)


def due_at(checked: datetime | None, now: datetime, hours: tuple[int, ...]) -> bool:
    """Whether a look last made at `checked` is older than the latest of the fixed UTC `hours` before `now`."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    looks = [midnight + timedelta(days=d, hours=h) for d in (-1, 0) for h in hours]
    return checked is None or checked < max(t for t in looks if t <= now)


class State:
    """What one run leaves for the next: the last forecasts, satellite looks
    and water temperatures."""

    def __init__(self, path: Path | None):
        self.path = path
        self.clubs: dict[str, tuple[datetime, list]] = {}
        self.lakes: dict[str, tuple[datetime, int, list]] = {}  # loaded, points, weather per point
        self.ice_map: tuple[datetime | None, dict[str, list]] = (None, {})
        self.outlooks: dict[str, tuple[datetime, list]] = {}
        self.models: dict[str, tuple[datetime, list]] = {}  # "<club>@<model>" -> loaded, weather
        # Satellite lake temperature: day looked, LSWT files read (name -> readings per lake), readings per lake.
        self.water_satellite: tuple[date | None, dict, dict[str, list]] = (None, {}, {})
        # What the water temperature log (water_log.py) has written, so nothing is written twice.
        self.water_logged: dict[str, str] = {}
        # Landsat scene ids read by the satellite water look, with the day each was taken.
        self.landsat_read: dict[str, str] = {}
        # club -> (looked up, DWD warn cell or None, launch point "lat,lon" it was looked up for)
        self.warn_cells: dict[str, tuple] = {}
        # lake -> (looked up, grid key, dwd_warnings.LakeCells as (lake cell, cells per part)), decision 0130
        self.lake_cells: dict[str, tuple] = {}
        # The ICON-D2 run the weather maps were last made from.
        self.maps_run: datetime | None = None
        # When each ICON-D2 run started, came to Open-Meteo and was first seen by a run.
        self.model_runs: list[dict[str, str]] = []
        # Per club, the model run its saved forecast came from ({"started", "available"}).
        self.club_runs: dict[str, dict[str, str]] = {}
        # Per "<club>@<model>" of the model picker, the run its saved forecast came from (decision 0135).
        self.picked_runs: dict[str, dict[str, str]] = {}
        # Fingerprints of what save() last wrote (or load found), so an unchanged part is not written again.
        self._written: dict[str, str] = {}
        # Per published file, a print of what it says apart from its build time, and its size and
        # modification time once written (this_run.file_prints), so the next run need not read it back.
        self.file_prints: dict[str, tuple[str, int, int]] = {}
        # DWD's lake warning areas (fixed shapes) and when they were loaded, so not every run asks for them.
        self.lake_areas: tuple[datetime | None, list] = (None, [])
        if path and path.exists():
            try:
                started = time.perf_counter()
                saved = self._load(path)
                this_run.state_seconds["load"] += time.perf_counter() - started
                self.clubs, self.lakes, self.ice_map = saved["clubs"], saved["lakes"], saved["ice_map"]
                self.outlooks = saved.get("outlooks", {})
                self.models = saved.get("models", {})
                self.water_satellite = saved.get("water_satellite", (None, {}, {}))
                self.water_logged = saved.get("water_logged", {})
                self.landsat_read = saved.get("landsat_read", {})
                self.warn_cells = saved.get("warn_cells", {})
                self.lake_cells = saved.get("lake_cells", {})
                self.maps_run = saved.get("maps_run")
                self.model_runs = saved.get("model_runs", [])
                self.club_runs = saved.get("club_runs", {})
                self.picked_runs = saved.get("picked_runs", {})
                fog_blend.CACHE.clear()
                fog_blend.CACHE.update(saved.get("ifs_vis", {}))
                self.file_prints = saved.get("file_prints", {})
                self.lake_areas = saved.get("lake_areas", (None, []))
                helper_plan.load(saved.get("helpers"))
                api.prepared.last_water.update(saved.get("water", {}))
                api.prepared.last_levels.update(saved.get("levels", {}))
                api.prepared.last_warnings.update(saved.get("warnings", {}))
                api.prepared.ice_temps.update(saved["ice_temps"])
            except Exception as e:  # an old or broken state only means loading everything again
                print(f"  state not readable, starting afresh: {e!r}")

    def weather_path(self) -> Path:
        """The weather parts (clubs, lakes, ice temperatures, outlooks, models, club runs) live in their own file next to the state file."""
        assert self.path
        return self.path.with_name(f"{self.path.stem}_weather{self.path.suffix}")

    def _load(self, path: Path) -> dict:
        """The saved state as one dict, from its two files."""
        saved = _unpack(path.read_bytes())
        if saved.get("format") != STATE_FORMAT:
            raise ValueError(f"state format {saved.get('format')!r}, this code reads {STATE_FORMAT}")
        weather = _unpack(self.weather_path().read_bytes())
        self._written = {"weather": saved.get("weather_print", ""), "rest": _print(saved)}
        return {**saved, **weather}

    def save(self, weather: bool = True) -> None:
        """`weather=False`: only the small rest can have changed since the last save (as after the weather
        maps), so the weather parts are not even packed up to compare."""
        started = time.perf_counter()
        self._save(weather)
        this_run.state_seconds["save"] += time.perf_counter() - started

    def _save(self, with_weather: bool) -> None:
        """Writes the state for the next run. The weather parts (about 95 % of the bytes) change only in
        runs that load weather, so their file is written only when they changed; the small rest every run
        it changed. Each file goes to a temporary name first and is then renamed, so a power cut during a
        save leaves the last complete file, never half a one."""
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        weather = {
            "clubs": self.clubs,
            "lakes": self.lakes,
            "ice_temps": api.prepared.ice_temps,
            "outlooks": self.outlooks,
            "models": self.models,
            "club_runs": self.club_runs,
            "picked_runs": self.picked_runs,
            "ifs_vis": fog_blend.CACHE,  # per point, ECMWF IFS visibility and when it was asked (decision 0106)
        }
        rest = {
            "format": STATE_FORMAT,
            "ice_map": self.ice_map,
            "water_satellite": self.water_satellite,
            "water_logged": self.water_logged,
            "landsat_read": self.landsat_read,
            "water": api.prepared.last_water,
            "levels": api.prepared.last_levels,
            "warnings": api.prepared.last_warnings,
            "warn_cells": self.warn_cells,
            "lake_cells": self.lake_cells,
            "maps_run": self.maps_run,
            "model_runs": self.model_runs,
            "file_prints": self.file_prints,
            "lake_areas": self.lake_areas,
            "helpers": helper_plan.HISTORY,  # per-item and start CPU of the last runs (decision 0101)
        }
        if with_weather or "weather" not in self._written or not self.weather_path().exists():
            blob = pickle.dumps(weather, protocol=5)
            weather_print = hashlib.blake2b(blob, digest_size=16).hexdigest()
        else:
            weather_print = self._written["weather"]
        if weather_print != self._written.get("weather") or not self.weather_path().exists():
            _write_whole(self.weather_path(), _pack(blob))
            this_run.state_writes.append(("weather", self.weather_path().stat().st_size))
            self._written["weather"] = weather_print
        rest["weather_print"] = weather_print
        rest_print = _print(rest)
        if rest_print != self._written.get("rest"):
            _write_whole(self.path, _pack(pickle.dumps(rest, protocol=5)))
            this_run.state_writes.append(("rest", self.path.stat().st_size))
            self._written["rest"] = rest_print


# The state file's layout: 2 = the small rest in --state, the weather parts in <stem>_weather<suffix>.
STATE_FORMAT = 2
# How the state files are packed: "gzip1" (default), "lzma0" or "none"; reading takes any of them.
STATE_PACK = os.environ.get("STATE_PACK", "gzip1")


def state_line() -> str:
    """One line on what the state cost this run: time to read and write it, and the files written."""
    wrote = ", ".join(f"{name} {size / 1e6:.2f} MB" for name, size in this_run.state_writes) or "nothing"
    return (f"  state: read {this_run.state_seconds['load']:.2f} s, saves {this_run.state_seconds['save']:.2f} s, wrote {wrote}"
            f" (packed {STATE_PACK})")


def _print(body: dict) -> str:
    return hashlib.blake2b(pickle.dumps(body, protocol=5), digest_size=16).hexdigest()


def _pack(blob: bytes) -> bytes:
    if STATE_PACK == "gzip1":
        return gzip.compress(blob, compresslevel=1, mtime=0)
    if STATE_PACK == "lzma0":
        return lzma.compress(blob, preset=0)
    return blob


def _unpack(data: bytes) -> dict:
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    elif data[:6] == b"\xfd7zXZ\x00":
        data = lzma.decompress(data)
    return pickle.loads(data)


def _write_whole(path: Path, data: bytes) -> None:
    """Writes `data` to a temporary file next to `path`, flushes it to the card and renames it over `path`."""
    tmp = path.with_name(f".{path.name}.tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _without_visibility(hourly: list[str]) -> list[str]:
    """icon_seamless has had no visibility of its own since 30 Nov 2026; it is blended in (fog_blend)."""
    return [v for v in hourly if v != "visibility"]


def _fog(points: list[tuple[float, float]], forecasts: list[list | None]) -> list[list | None]:
    """Visibility for the hours: blend of ECMWF IFS and the forecast's own humidity (fog_blend, decision 0106)."""
    return asyncio.run(_fog_async(points, forecasts))


async def _fog_async(points: list[tuple[float, float]], forecasts: list[list | None]) -> list[list | None]:
    return fog_blend.fill(forecasts, await fog_blend.ifs_for(points))


def batch_retry_wait(error: Exception, attempt: int) -> float | None:
    """Seconds before the next attempt at a failed batch, or None for no next attempt: none
    while Open-Meteo counts as down (outage rule, or its own count in open_meteo), and none after the last."""
    if attempt >= len(RETRY_WAITS) or outage.is_down(error) or open_meteo.resting():
        return None
    if isinstance(error, open_meteo.HourLimit):  # the hour does not free up within these waits
        return None
    too_many = isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 429
    return (RETRY_WAITS if too_many else BUSY_RETRY_WAITS)[attempt]


async def _batched(points: list[tuple[float, float]], hourly: list[str]) -> tuple[list[list | None], list[str]]:
    """Forecasts for `points` in batches of BATCH, visibility blended (fog_blend); None where a batch failed."""
    out: list[list | None] = []
    problems = []
    hourly = _without_visibility(hourly)
    async with httpx.AsyncClient() as client:
        for start in range(0, len(points), BATCH):
            batch = points[start : start + BATCH]
            forecasts = None
            for attempt in range(1 + len(RETRY_WAITS)):
                try:
                    forecasts = await open_meteo.fetch_many(client, batch, FETCH_HOURS, hourly)
                    break
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    detail = e.response.text[:200] if isinstance(e, httpx.HTTPStatusError) else ""
                    problems.append(f"batch {start // BATCH + 1} attempt {attempt + 1}: {e!r} {detail}")
                    wait = batch_retry_wait(e, attempt)
                    if wait is None:
                        break
                    await asyncio.sleep(wait)
            out += forecasts if forecasts else [None] * len(batch)
    return await _fog_async(points, out), problems


def count_sleet(clubs: list[locations.Club], hours: int) -> None:
    """Notes the clubs asked for rain and snowfall and what the two values cost:
    Open-Meteo counts each point by its number of variables (call_weight)."""
    if not clubs:
        return
    days = hours / 24
    base = len(open_meteo.HOURLY)
    extra = open_meteo.call_weight(base + len(sleet.HOURLY), 1, days) - open_meteo.call_weight(base, 1, days)
    this_run.counts.sleet_clubs.update(c.id for c in clubs)
    this_run.counts.sleet_calls += extra * len(clubs)


def sleet_line() -> str:
    """The run's Schneeregen line: how many clubs were in the cold band and what it cost."""
    if not sleet.enabled():
        return "  Schneeregen: off (RW_SLEET=off)"
    low, high = sleet.band()
    return (
        f"  Schneeregen: {len(this_run.counts.sleet_clubs)} clubs in the cold band ({low:g} to {high:g} °C),"
        f" +{this_run.counts.sleet_calls:.1f} Open-Meteo calls"
    )


def club_weather(state: State, clubs: list[locations.Club], used: set[str], with_usage: bool, now: datetime) -> None:
    """Loads the forecasts that are due and hands every club's last forecast to the API."""
    other = WEATHER_HOURS["other with usage" if with_usage else "other"]
    from_ladder = _ladder_weather(state, clubs, now) if this_run.ladder is not None else {}
    stale = [
        c for c in clubs
        if c.id not in from_ladder and due(state.clubs.get(c.id, (None,))[0], now, WEATHER_HOURS["used"] if c.id in used else other)
    ]
    points = 0
    if stale:
        stale, points = _load_due_points(state, clubs, stale, used, now)
    fresh = {c.id for c in stale if state.clubs.get(c.id, (None,))[0] == now} | set(from_ladder)
    stale = stale + [c for c in clubs if c.id in from_ladder]
    ids = [c.id for c in clubs]
    print(weather_line("club", Load([c.id for c in stale], fresh, points), state.clubs, ids))
    for i in ids:
        this_run.counts.clubs[i] = "fresh" if i in fresh else "kept" if i in state.clubs else "none"
    for club in clubs:
        if club.id in state.clubs:
            api.prepared.weather[club.id] = state.clubs[club.id][1]
    # Kept weather counts too: club_runs keeps the ladder's model until Open-Meteo's next forecast replaces it.
    api.prepared.weather_from_dwd = set(from_ladder) | {
        c.id for c in clubs if c.id in state.clubs and state.club_runs.get(c.id, {}).get("model") == LADDER_MODEL
    }


def _ladder_weather(state: State, clubs: list[locations.Club], now: datetime) -> dict[str, list]:
    """The DWD ladder (RW_DWD_LADDER=on, decision 0096): every club whose launch point has all its hours
    from DWD takes them, in every run (no Open-Meteo call); the others go to Open-Meteo as before.
    Stores them in `state` and returns them by club id."""
    from_ladder = {}
    for c in clubs:
        hours = this_run.ladder.full((c.launch_point.lat, c.launch_point.lon), FETCH_HOURS)
        if hours is not None:
            from_ladder[c.id] = hours
    if from_ladder:
        ids = list(from_ladder)
        spots = [next((c.launch_point.lat, c.launch_point.lon) for c in clubs if c.id == i) for i in ids]
        with call_log.part(True):
            foggy = _fog(spots, [from_ladder[i] for i in ids])
        from_ladder = dict(zip(ids, foggy, strict=True))
    for c in clubs:
        if c.id in from_ladder:
            _keep_ladder_club(state, c.id, from_ladder[c.id], now)
    print(f"  club weather from the DWD ladder: {len(from_ladder)} of {len(clubs)} clubs, the rest from Open-Meteo")
    return from_ladder


def _keep_ladder_club(state: State, club_id: str, hours: list, now: datetime) -> None:
    """Stores a club's ladder hours and the DWD run they come from. Hours that did not change (the same
    run and hour, as in the :30 run after the :00 one) keep the time they came, and a run seen before keeps
    the time it was first seen, so the weather state file (about 6 MB) is not written again for nothing:
    since the ladder went live it was written in every run, before only when weather was loaded (Pi
    journal 18-21 Dec 2026: 13 of 48 runs a day before, every run after)."""
    kept = state.clubs.get(club_id)
    if kept is None or pickle.dumps(kept[1], protocol=5) != pickle.dumps(hours, protocol=5):
        state.clubs[club_id] = (now, hours)
    run, seen = this_run.ladder.run, state.club_runs.get(club_id, {})
    if run is None:
        return
    # When DWD finished the run, not when we built the file (decision 0135).
    published = this_run.ladder.runs.get(LADDER_MODEL, (run, None))[1]
    want = {"started": run.isoformat(), "model": LADDER_MODEL}
    if published is not None:  # unknown when DWD sent no Last-Modified: the app shows "–"
        want["available"] = published.isoformat()
    if seen != want:
        state.club_runs[club_id] = want


Spot = tuple[float, float, bool]


def _club_spot(state: State, c: locations.Club, now: datetime) -> Spot:
    """A club's launch point and whether it is in the cold band. Clubs in the cold band also get
    rain and snowfall, for Schneeregen (sleet.py); the others cost nothing extra."""
    return (c.launch_point.lat, c.launch_point.lon, sleet.in_cold_band(state.clubs.get(c.id, (None, None))[1], now))


def _load_due_points(state: State, clubs: list[locations.Club], stale: list[locations.Club], used: set[str],
                     now: datetime) -> tuple[list[locations.Club], int]:
    """Asks Open-Meteo for the launch points of the `stale` clubs and stores what came back.

    Clubs that share a launch point share one forecast: each point is asked once, and a club
    that is not due yet comes along with a due one at its point (same cold band), for free.
    Returns every club that was asked for (riders included) and the number of points asked.
    """
    at: dict[Spot, list[locations.Club]] = {}
    for c in clubs:
        at.setdefault(_club_spot(state, c, now), []).append(c)
    due_spots = list(dict.fromkeys(_club_spot(state, c, now) for c in stale))
    riders = {c.id for s in due_spots for c in at[s]} - {c.id for c in stale}
    forecasts, problems = _load_points(due_spots, at, used)
    count_sleet([at[s][0] for s in due_spots if s[2]], FETCH_HOURS)
    this_run.counts.sleet_clubs.update(c.id for s in due_spots if s[2] for c in at[s])
    for line in problems:
        print("  weather", line)
    if riders:
        print(f"  club weather: {len(riders)} not yet due came along with a club at the same launch point")
    asked = [c for s in due_spots for c in at[s]]
    # Each club's share of its launch point's cost (decision 0076): clubs at one point share it.
    point_share = {c.id: 1 / len(at[s]) for s in due_spots for c in at[s]}
    for club in asked:
        weather = forecasts.get(_club_spot(state, club, now))
        if weather is not None:
            state.clubs[club.id] = (now, weather)
            place_log.note("club", club.id, club.id in used, point_share[club.id])
            _note_model_run(state, club.id, now)
    return asked, len(due_spots)


def _load_points(due_spots: list[Spot], at: dict[Spot, list[locations.Club]],
                 used: set[str]) -> tuple[dict[Spot, list | None], list[str]]:
    """Loads the forecasts of `due_spots` from Open-Meteo, with the problems it reported.

    Used and other points go in batches of their own, so the call log can tell their costs apart
    (decision 0069); a point counts as used when any club there is used.
    """
    forecasts: dict[Spot, list | None] = {}
    problems: list[str] = []
    for cold in (True, False):
        for in_use in (True, False):
            group = [s for s in due_spots if s[2] == cold and any(c.id in used for c in at[s]) == in_use]
            if group:
                hourly = open_meteo.HOURLY + sleet.HOURLY if cold else open_meteo.HOURLY
                with call_log.part(in_use):
                    loaded, trouble = asyncio.run(_batched([(s[0], s[1]) for s in group], hourly))
                forecasts.update(zip(group, loaded, strict=True))
                problems += trouble
    return forecasts, problems


def _note_model_run(state: State, club_id: str, now: datetime) -> None:
    """Which model run a club's new forecast is from, for the app's "Forecast from" line
    (unknown when Open-Meteo was not asked)."""
    if this_run.model_run and this_run.model_run.available <= now:
        state.club_runs[club_id] = {"started": this_run.model_run.started.isoformat(),
                                    "available": this_run.model_run.available.isoformat()}
    else:
        state.club_runs.pop(club_id, None)


def warn_point(club: locations.Club) -> str:
    """The launch point a warn cell was looked up for, to about 10 m."""
    return f"{club.launch_point.lat:.4f},{club.launch_point.lon:.4f}"


def local_warnings(state: State, clubs: list[locations.Club], now: datetime) -> None:
    """Reads the local DWD warnings of all `clubs` in a few queries and hands them to the API.

    A club whose cell could not be looked up, or every club when the warnings
    query fails, asks DWD itself as before.
    """

    # DWD's warn cells cover Germany only; the API skips local warnings elsewhere.
    clubs = [c for c in clubs if c.country == "de"]
    looked, by_cell = asyncio.run(_load_local_warnings(state, clubs, now))
    if by_cell is None:
        return
    primed = 0
    for club in clubs:
        if club.id in state.warn_cells:
            cell = state.warn_cells[club.id][1]
            api.prepared.local_warnings[club.id] = [] if cell is None else by_cell.get(cell, [])
            primed += 1
    queries = -(-len(by_cell) // dwd_warnings.CELLS_PER_QUERY)
    print(f"  local warnings for {primed} of {len(clubs)} clubs in {queries} DWD queries ({looked} warn cells looked up)")


def lake_warnings(state: State, lake_ids: list[str], now: datetime) -> None:
    """The local DWD warnings of the clubs on each lake, in the bulk query of local_warnings, for
    clubs this run has not loaded yet. The first club's give the view DWD's lake warnings; every
    club's count for its part of the lake while the lake's own warn cells are unknown (decision
    0130). Called right before the lake views load, so the warnings are as fresh as when each lake
    asked DWD on its own: in a lake reload run that was about 314 requests of up to 30 s each
    (20 Dec 2026). A first club whose cell is unknown, or when the query fails, still asks DWD itself."""
    catalog = locations.load()
    on_lakes = [c for lake_id in lake_ids for c in catalog.clubs_on(lake_id) if c.country == "de"]
    todo = list({c.id: c for c in on_lakes if c.id not in api.prepared.local_warnings}.values())
    if todo:
        local_warnings(state, todo, now)


# Lakes whose warn cells (decision 0130) one run looks up at most: 1 + parts queries each, so the
# first fill of about 314 German lakes spreads over a few runs.
LAKE_CELL_LOOKUPS = 40
# Lake cell lookups run WARN_CELL_LOOKUPS at once, like the clubs'; one run waits for them at most this
# long, and lakes not done by then stay due for the next run (decision 0140: one after another, a slow
# DWD made the 18:00 CET reload runs of 25 and 26 Dec 2026 wait about 10 min for 40 lakes).
LAKE_CELL_BUDGET_S = 120
# What a lake's lookup may fail with: a broken TLS record (ssl.SSLError) is an OSError.
LOOKUP_ERRORS = (httpx.HTTPError, OSError, ValueError, KeyError)


def _lake_cells_due(state: State, lake_id: str, key: str, now: datetime) -> bool:
    kept = state.lake_cells.get(lake_id)
    return kept is None or kept[1] != key or now - kept[0] > timedelta(days=WARN_CELL_DAYS)


def lake_cell_warnings(state: State, lake_ids: list[str], now: datetime) -> None:
    """The local DWD warnings of each German lake's own warn cells (decision 0130, owner 20 Dec 2026):
    the cell its water lies in, for the whole lake, and the shore towns per part of the lake.
    Looks up the cells that are due (kept WARN_CELL_DAYS, again when the lake's grid changes), then
    reads the warnings of all cells in the bulk query, and hands them to the API
    (prepared.lake_cell_warnings). A lake without cells takes each club's warnings for its part."""
    catalog = locations.load()
    read = api.prepared.lake_cells_read
    german = [i for i in dict.fromkeys(lake_ids) if read.get(i) != now and any(c.country == "de" for c in catalog.clubs_on(i))]
    if not german:
        return
    for lake_id in german:  # a failed query below must not leave an older run's warnings
        api.prepared.lake_cell_warnings.pop(lake_id, None)
        read[lake_id] = now
    grids, due = _lake_grids(state, german, now)
    by_cell = asyncio.run(_load_lake_cells(state, grids, due, now))
    if by_cell is None:
        return
    primed = 0
    for lake_id, (_grid, key) in grids.items():
        if lake_id not in state.lake_cells or state.lake_cells[lake_id][1] != key:
            continue
        cells = _lake_cells(state, lake_id)
        whole = by_cell.get(cells.lake, []) if cells.lake is not None else []
        api.prepared.lake_cell_warnings[lake_id] = (whole, [[w for c in part for w in by_cell.get(c, [])] for part in cells.parts])
        primed += 1
    print(f"  lake warnings for {primed} of {len(german)} lakes ({len(due)} lakes' warn cells looked up)")


def _lake_grids(state: State, lake_ids: list[str], now: datetime) -> tuple[dict, list[str]]:
    """Each lake's grid and grid key, and the lakes whose warn cells are due (at most LAKE_CELL_LOOKUPS)."""
    grids, due = {}, []
    for lake_id in lake_ids:
        try:
            grid = api.lake_grid(lake_id, outlines.load(lake_id))
        except (OSError, ValueError, TypeError):
            continue
        key = lake_view.grid_key(grid)
        grids[lake_id] = (grid, key)
        if _lake_cells_due(state, lake_id, key, now):
            due.append(lake_id)
    return grids, due[:LAKE_CELL_LOOKUPS]


async def _load_lake_cells(state: State, grids: dict, due: list[str], now: datetime) -> dict[int, list] | None:
    """Looks up the due lakes' warn cells, then reads the warnings of every kept cell in bulk; None when that fails."""
    async with httpx.AsyncClient() as client:
        await _look_up_lake_cells(client, state, grids, due, now)
        cells = {c for i in grids if i in state.lake_cells for c in _lake_cells(state, i).all()}
        try:
            return await dwd_warnings.fetch_local_warnings_for_cells(client, cells)
        except LOOKUP_ERRORS as e:
            print(f"  lake warnings failed, each club's count for its part: {e!r}")
            return None


async def _look_up_lake_cells(client: httpx.AsyncClient, state: State, grids: dict, due: list[str], now: datetime) -> None:
    """Keeps each due lake's warn cells, WARN_CELL_LOOKUPS lakes at once, for at most LAKE_CELL_BUDGET_S."""
    gate = asyncio.Semaphore(WARN_CELL_LOOKUPS)

    async def look_up(lake_id: str) -> None:
        grid, key = grids[lake_id]
        async with gate:
            try:
                found = await dwd_warnings.fetch_lake_cells(client, grid.samples, lake_view.shore_runs(grid))
            except LOOKUP_ERRORS as e:
                print(f"  lake warn cells for {lake_id} failed: {e!r}")
                return
        state.lake_cells[lake_id] = (now, key, (found.lake, found.parts))

    try:
        async with asyncio.timeout(LAKE_CELL_BUDGET_S):
            await asyncio.gather(*(look_up(i) for i in due))
    except TimeoutError:
        left = [i for i in due if i not in state.lake_cells or state.lake_cells[i][0] != now]
        print(f"  lake warn cells: {len(left)} of {len(due)} lakes not looked up within {LAKE_CELL_BUDGET_S} s, next run")


def _lake_cells(state: State, lake_id: str) -> dwd_warnings.LakeCells:
    lake, parts = state.lake_cells[lake_id][2]
    return dwd_warnings.LakeCells(lake, [list(p) for p in parts])


def _warn_cell_reason(state: State, club: locations.Club, now: datetime) -> str | None:
    """Why the club's warn cell is looked up again ("new", "old", "unplaced", "moved"), or None."""
    kept = state.warn_cells.get(club.id)
    if kept is None:
        return "new"
    if now - kept[0] > timedelta(days=WARN_CELL_DAYS):
        return "old"
    if len(kept) < 3:
        return "unplaced"
    return None if kept[2] == warn_point(club) else "moved"


async def _load_local_warnings(state: State, clubs: list[locations.Club], now: datetime) -> tuple[int, dict[int, list] | None]:
    """Looks up the warn cells that are due, then the warnings of all cells; (cells looked up, warnings by cell),
    the warnings None when that query failed."""
    why = {c.id: _warn_cell_reason(state, c, now) for c in clubs}
    unplaced = [c for c in clubs if why[c.id] == "unplaced"][:WARN_CELL_RENEW_OLD]
    due_ = [c for c in clubs if why[c.id] in ("new", "old", "moved")] + unplaced
    moved = sum(why[c.id] == "moved" for c in clubs)
    if moved:
        print(f"  warn cells: {moved} clubs moved their launch point, looked up again")
    gate = asyncio.Semaphore(WARN_CELL_LOOKUPS)
    async with httpx.AsyncClient() as client:

        async def look_up(club: locations.Club) -> None:
            async with gate:
                try:
                    cell = await dwd_warnings.fetch_warn_cell(client, club.launch_point.lon, club.launch_point.lat)
                except (httpx.HTTPError, ValueError, KeyError):
                    if why[club.id] == "moved":  # the kept cell is another town's: the club asks DWD itself
                        state.warn_cells.pop(club.id, None)
                    return
                state.warn_cells[club.id] = (now, cell, warn_point(club))

        await asyncio.gather(*(look_up(c) for c in due_))
        cells = {state.warn_cells[c.id][1] for c in clubs if c.id in state.warn_cells} - {None}
        try:
            return len(due_), await dwd_warnings.fetch_local_warnings_for_cells(client, cells)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            print(f"  local warnings for all clubs failed, each club asks DWD itself: {e!r}")
            return len(due_), None


def refresh_block(used: bool) -> dict:
    """How often this club's file and weather are renewed, for the app's tip on
    clubs nobody opened lately: their file is rewritten only in the all-clubs
    runs (every 6 hours) and their weather loaded every 12 hours. Opening the
    club counts it as used, so the next half-hourly run takes it up."""
    if used:
        return {"used": True, "fileEveryHours": 0.5, "weatherEveryHours": WEATHER_HOURS["used"]}
    return {"used": False, "fileEveryHours": 6, "weatherEveryHours": WEATHER_HOURS["other with usage"]}


def club_outlooks(state: State, clubs: list[locations.Club], used: set[str], now: datetime) -> None:
    """Loads the 8-day outlooks that are due for used clubs and hands them to the API;
    other clubs get none, and the app charts their next 48 hours instead."""

    async def uv_only(stale: list[locations.Club]) -> None:
        """With the DWD ladder: DWD has no UV, so one small Open-Meteo call per club (default model
        mix), the 168 hours from the ladder, and the 24 hours before now from the last outlook."""
        start = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        async with httpx.AsyncClient() as client:
            for club in stale:
                point = (club.launch_point.lat, club.launch_point.lon)
                hours = this_run.ladder.outlook(point)
                before = [
                    h for h in (state.outlooks.get(club.id, (None, None))[1] or [])
                    if start - timedelta(hours=open_meteo.OUTLOOK_PAST_HOURS) <= h.time < start
                ]
                try:
                    uv = await open_meteo.fetch_uv(client, *point)
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    print(f"  outlook UV {club.id}: {e!r}")
                    uv = {}
                hours = [dataclasses.replace(h, uv_index=uv.get(h.time)) for h in hours]
                hours = (await _fog_async([point], [hours]))[0]
                state.outlooks[club.id] = (now, before + hours)

    async def load(stale: list[locations.Club]) -> None:
        async with httpx.AsyncClient() as client:
            for club in stale:
                cold = sleet.in_cold_band(state.clubs.get(club.id, (None, None))[1], now)
                hourly = open_meteo.HOURLY + sleet.HOURLY if cold else open_meteo.HOURLY
                if cold:
                    count_sleet([club], open_meteo.OUTLOOK_HOURS + open_meteo.OUTLOOK_PAST_HOURS)
                point = (club.launch_point.lat, club.launch_point.lon)
                try:
                    hours = await open_meteo.fetch_outlook(client, *point, _without_visibility(hourly))
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    print(f"  outlook {club.id}: {e!r}")
                    continue
                state.outlooks[club.id] = (now, (await _fog_async([point], [hours]))[0])

    stale = [c for c in clubs if c.id in used and due(state.outlooks.get(c.id, (None,))[0], now, OUTLOOK_HOURS)]
    ladder = [
        c for c in stale
        if this_run.ladder is not None and this_run.ladder.outlook((c.launch_point.lat, c.launch_point.lon)) is not None
    ]
    rest = [c for c in stale if c not in ladder]
    with call_log.part(True):
        if ladder:
            asyncio.run(uv_only(ladder))
        asyncio.run(load(rest))
    print(f"  outlook loaded for {len(stale)} clubs ({len(ladder)} from the DWD ladder with UV from Open-Meteo)")
    for club in clubs:
        saved = state.outlooks.get(club.id) if club.id in used else None
        api.prepared.outlook[club.id] = saved[1] if saved else None


class LadderWeather(NamedTuple):
    """The ladder's forecasts at the club launch points, built once per run (dwd_ladder, decision 0096).
    A NamedTuple, not a dataclass: the tests load this script without registering it, which a dataclass needs."""

    at: dict  # (lat, lon) -> (hours, model of each hour)
    run: datetime | None  # the run of the first (finest) model
    lines: list[str]
    describe: str
    coverage: dict[str, int]
    seconds: float
    # Each model's run in use: label -> (run start, when DWD published it or None); for the info sheet (decision 0135).
    runs: dict = {}

    def full(self, point: tuple[float, float], hours: int) -> list | None:
        """The point's first `hours` hours when a model has every one of them, else None."""
        got = self.at.get(point)
        if got is None or "" in got[1][:hours]:
            return None
        return got[0][:hours]

    def outlook(self, point: tuple[float, float]) -> list | None:
        """The point's outlook hours from the ladder, up to the first hour no model has. Twice a day the
        newest complete ICON global run is 14-15 hours old and ends 1-2 hours short of 168; the outlook then
        simply ends there (owner, 20 Dec 2026: no Open-Meteo backup for those hours). None when more than
        OUTLOOK_SHORT_OK hours are missing. In such a short outlook the last hour has no rain (it comes from
        the hour after, which no model has) and a rain symbol there turns to null, so that hour goes too, as
        for Open-Meteo's outlook (open_meteo.without_empty_end; plan row 12, week 2)."""
        got = self.at.get(point)
        if got is None:
            return None
        sources = got[1][: open_meteo.OUTLOOK_HOURS]
        have = sources.index("") if "" in sources else len(sources)
        return open_meteo.without_empty_end(got[0][:have]) if have >= open_meteo.OUTLOOK_HOURS - OUTLOOK_SHORT_OK else None


def _fog_inputs(step) -> list[str]:
    """Runs one step of the fog-inputs test (fog_inputs, decision 0107): its lines, prefixed. Never
    raises, so the test can't stop the ladder."""
    from rowfrog.sources import fog_inputs

    if not fog_inputs.on():
        return []
    try:
        return [f"fog inputs {line}" for line in (step() or [])]
    except Exception as e:
        return [f"fog inputs failed: {type(e).__name__}: {e}"]


def build_ladder(clubs: list[locations.Club], now: datetime) -> LadderWeather | None:
    """Tops up the files the download job still misses (run store, time budget; all that is new with
    RW_DWD_PUBLISH_DOWNLOADS=full) and builds every club point's 168 hours.
    None when the ladder is off, not installed or failed; never raises."""
    try:
        from rowfrog.sources import dwd_ladder, dwd_store, fog_inputs
    except ImportError as e:
        print(f"  dwd ladder: not installed ({e})")
        return None
    if dwd_ladder.mode() == "off":
        return None
    t0 = time.monotonic()
    try:
        points = list(dict.fromkeys((c.launch_point.lat, c.launch_point.lon) for c in clubs))
        dwd_ladder.register(dwd_store, points)
        _dwd_lakes_register(dwd_store)
        _fog_inputs(lambda: fog_inputs.register(dwd_store))
        with httpx.Client(follow_redirects=True) as client:
            if dwd_ladder.publish_downloads() == "full":
                lines = dwd_ladder.refresh(dwd_store, client, now)
                lines += _fog_inputs(lambda: fog_inputs.refresh(dwd_store, client))
            else:  # the download job starts new runs (decision 0126, step 4); here only what it still misses
                topped = time.monotonic()
                lines = dwd_ladder.top_up(dwd_store, client)
                left = max(0.0, dwd_ladder.TOP_UP_BUDGET_S - (time.monotonic() - topped))
                lines += _fog_inputs(lambda: fog_inputs.refresh(dwd_store, client, left))
        ladder, _ = dwd_ladder.build(dwd_store, points)
        lines += _fog_inputs(lambda: fog_inputs.log(dwd_store, now))
        start = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        built = dwd_ladder.forecasts(ladder, len(points), start, open_meteo.OUTLOOK_HOURS)
    except Exception as e:  # the ladder must never stop the forecasts; Open-Meteo takes over
        print(f"  dwd ladder failed: {type(e).__name__}: {e}")
        return None
    out = LadderWeather(
        at=dict(zip(points, built, strict=True)),
        run=ladder.parts[0].run if ladder.parts else None,
        lines=lines,
        describe=ladder.describe(now),
        coverage=dwd_ladder.coverage([s for _, s in built]),
        seconds=time.monotonic() - t0,
        runs={p.model.label: (p.run, dwd_store.published(p.model.name, p.run)) for p in ladder.parts},
    )
    for line in lines:
        print(f"  dwd ladder {line}")
    print(f"  dwd ladder: {out.describe}; {len(points)} points, hours per model {out.coverage}, {out.seconds:.0f} s")
    return out


def _dwd_lakes_register(store) -> None:
    """The lake points of the shadow (dwd_lakes, decision 0127) into the run store, as the download job does."""
    from rowfrog import dwd_lakes

    dwd_lakes.register(store)


def dwd_lakes_shadow(plan: RunPlan, folder: Path | None) -> None:
    """Decision 0127, phase 1: the lake weather of this run's new lakes from the DWD ladder, compared
    with Open-Meteo's (dwd_lakes); a line in the log and a JSON line per run in
    <state folder>/dwd_lakes/compare_YYYY-MM.jsonl. Changes nothing the app reads; never stops the run."""
    try:
        from rowfrog import dwd_lakes
        from rowfrog.sources import dwd_store
    except ImportError as e:
        print(f"  dwd lakes shadow: not installed ({e})")
        return
    if dwd_lakes.mode() != "shadow" or ladder_mode() == "off":
        return
    try:
        row = _dwd_lakes_row(plan, dwd_lakes, dwd_store)
    except Exception as e:  # the trial must never stop the run
        print(f"  dwd lakes shadow failed: {type(e).__name__}: {e}")
        return
    if row is not None:
        print("  " + dwd_lakes.line(row))
        _append_json_line(folder, f"compare_{plan.now:%Y-%m}.jsonl", row)


def _dwd_lakes_row(plan: RunPlan, dwd_lakes, store) -> dict | None:
    """The shadow's comparison row, or None (with a line saying why) when there is nothing to compare yet."""
    grids = {}
    for lake_id in plan.all_lakes:
        try:
            grids[lake_id] = api.lake_grid(lake_id, outlines.load(lake_id))
        except Exception:  # a broken outline has no lake view either (_due_lakes says so)
            continue
    added = dwd_lakes.save_points([(lat, lon) for g in grids.values() for lon, lat in g.samples])
    lakes = [
        dwd_lakes.Lake(i, grids[i], plan.state.lakes[i][2])
        for i, got in this_run.counts.lakes.items()
        if got == "fresh" and i in grids and len(plan.state.lakes[i][2]) == len(grids[i].samples)
    ]
    points = [(lat, lon) for lake in lakes for lon, lat in lake.grid.samples]
    if not lakes:
        print(f"  dwd lakes shadow: no new lake weather in this run ({added} lake points added)")
        return None
    if added or not dwd_lakes.kept(store, points):
        print(f"  dwd lakes shadow: the run store does not keep the lake cells yet ({added} lake points added;"
              " the next download job or ladder step registers them)")
        return None
    light_ids = dwd_lakes.pick_light_lakes([lake.lake_id for lake in lakes], plan.used_lakes, plan.now)
    return dwd_lakes.shadow(store, lakes, light_ids, plan.now)


def _append_json_line(folder: Path | None, name: str, row: dict) -> None:
    """Adds `row` as one JSON line to folder/name; a full disk only costs the line."""
    if folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / name, "a") as f:
            f.write(json.dumps(row) + "\n")
    except OSError as e:
        print(f"  {name}: line not saved ({e})")


def ladder_mode() -> str:
    """The DWD ladder's mode (on, shadow or off; off without the satellite extra)."""
    try:
        from rowfrog.sources import dwd_ladder
    except ImportError:
        return "off"
    return dwd_ladder.mode()


def ladder_on() -> bool:
    return ladder_mode() == "on"


def dwd_ladder_shadow(state: State, folder: Path | None, clubs: list[locations.Club], used: set[str], now: datetime) -> None:
    """Trial of the DWD ladder (dwd_ladder, decision 0096), phase 1: builds every club point's forecast
    from DWD's own runs and compares it with the Open-Meteo forecasts the app shows; changes nothing
    the app reads. One line per model (run, downloads), one with the comparison, a JSON line per run
    in <state folder>/dwd_ladder/compare_YYYY-MM.jsonl. Must never stop the run."""
    try:
        from rowfrog.sources import dwd_ladder
    except ImportError as e:
        print(f"  dwd ladder: not installed ({e})")
        return
    if dwd_ladder.mode() != "shadow":
        return  # off, or on: the app already reads the ladder (club_weather)
    built_ladder = build_ladder(clubs, now)
    if built_ladder is None:
        return
    seconds = built_ladder.seconds
    points = list(built_ladder.at)
    built = list(built_ladder.at.values())
    at = {p: i for i, p in enumerate(points)}
    fresh = timedelta(hours=WEATHER_HOURS["used"])
    mine, om, mine_long, om_long = [], [], [], []
    for club in clubs:
        i = at[(club.launch_point.lat, club.launch_point.lon)]
        loaded, hours = state.clubs.get(club.id, (None, None))
        if loaded and hours and now - loaded <= fresh:
            mine.append(built[i][0])
            om.append(hours)
        outlook = state.outlooks.get(club.id) if club.id in used else None
        if outlook and outlook[1] and now - outlook[0] <= timedelta(hours=OUTLOOK_HOURS):
            mine_long.append(built[i][0])
            om_long.append(outlook[1])
    near = dwd_ladder.compare(mine, om, now)
    far = dwd_ladder.compare(mine_long, om_long, now)
    cover = built_ladder.coverage
    print(f"  dwd ladder vs Open-Meteo, {len(mine)} clubs 0-78 h: {near}")
    print(f"  dwd ladder vs Open-Meteo outlook, {len(mine_long)} used clubs to 168 h: {far}")
    if folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        row = {
            "at": now.astimezone(UTC).isoformat(), "seconds": round(seconds, 1), "refresh": built_ladder.lines,
            "runs": built_ladder.describe, "coverage": cover,
            "clubs": len(mine), "used clubs": len(mine_long), "vs open-meteo": near, "vs outlook": far,
        }
        with open(folder / f"compare_{now:%Y-%m}.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
    except OSError as e:
        print(f"  dwd ladder: comparison not saved ({e})")


def model_weather(state: State, clubs: list[locations.Club], now: datetime) -> list[tuple[locations.Club, str]]:
    """The other weather models the confirmed clubs offer (the app's hidden model
    picker), loaded every 3 hours with one request per model. Returns the
    (club, model) pairs that have a forecast."""
    confirmed = [c for c in clubs if club_forecast.offers_choices(c)]
    by_model: dict[str, list[locations.Club]] = {}
    for club in confirmed:
        for choice in weather_models.choices_for(club.launch_point.lat, club.launch_point.lon):
            by_model.setdefault(choice.id, []).append(club)

    async def load(model: str, stale: list[locations.Club]) -> tuple[list[list] | None, dict | None]:
        points = [(c.launch_point.lat, c.launch_point.lon) for c in stale]
        async with httpx.AsyncClient() as client:
            try:
                weather = await open_meteo.fetch_many(client, points, FETCH_HOURS, models=model)
            except (httpx.HTTPError, ValueError, KeyError) as e:
                print(f"  model {model}: {e!r}")
                return None, None
            return weather, await picked_run(client, model)

    pairs = []
    for model, model_clubs in by_model.items():
        stale = [c for c in model_clubs if due(state.models.get(f"{c.id}@{model}", (None,))[0], now, WEATHER_HOURS["used"])]
        if stale:
            weathers, run = asyncio.run(load(model, stale))
            for club, weather in zip(stale, weathers or [], strict=False):
                state.models[f"{club.id}@{model}"] = (now, weather)
                _note_picked_run(state, club, model, run)
        for club in model_clubs:
            key = f"{club.id}@{model}"
            if key in state.models:
                api.prepared.weather[key] = state.models[key][1]
                pairs.append((club, model))
    return pairs


def _note_picked_run(state: State, club: locations.Club, model: str, run: dict | None) -> None:
    """Which run a club's newly loaded picked-model forecast is from; unknown when meta.json failed."""
    key = f"{club.id}@{model}"
    if run is None:
        state.picked_runs.pop(key, None)
        return
    picked = weather_models.choice(club.launch_point.lat, club.launch_point.lon, model)
    state.picked_runs[key] = {**run, "model": picked.model.name if picked else model}


async def picked_run(client: httpx.AsyncClient, model: str) -> dict | None:
    """The newest run of a picked model on Open-Meteo (its meta.json), asked right after its weather,
    for the club page's "Data from" line (decision 0135); None when it can't be read. One ask per model
    every 3 hours; a 503 does not count toward the outage rule, as for the ICON-D2 check."""
    try:
        run = await open_meteo.newest_run(client, model, busy_is_not_down=True)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        print(f"  model {model}: run unknown ({e!r})")
        return None
    return {"started": run.started.isoformat(), "available": run.available.isoformat()}


def lake_weather(state: State, lake_ids: list[str], used: set[str], now: datetime) -> list[str]:
    """The same for the lake views; returns the lakes that have a forecast."""
    stale = _due_lakes(state, lake_ids, used, now)
    owners, points = [], []
    for lake_id, grid in stale:
        for lon, lat in grid.samples:
            owners.append(lake_id)
            points.append((lat, lon))
    fresh = _load_lake_points(state, owners, points, used, now) if points else set()
    print(weather_line("lake", Load([i for i, _ in stale], fresh, len(points)), state.lakes, lake_ids))
    for i in lake_ids:
        this_run.counts.lakes[i] = "fresh" if i in fresh else "kept" if i in state.lakes else "none"
    ready = []
    for lake_id in lake_ids:
        if lake_id in state.lakes:
            api.prepared.lake_weather[lake_id] = state.lakes[lake_id][2]
            ready.append(lake_id)
    return ready


def _due_lakes(state: State, lake_ids: list[str], used: set[str], now: datetime) -> list[tuple[str, lake_view.Grid]]:
    """The lakes whose forecast is due (or whose grid changed), with their grids, used lakes first."""
    stale = []
    for lake_id in lake_ids:
        samples = lake_view.USED_SAMPLES if lake_id in used else lake_view.MAX_SAMPLES
        if samples != lake_view.MAX_SAMPLES:
            api.prepared.lake_samples[lake_id] = samples
        loaded, points, _ = state.lakes.get(lake_id, (None, 0, None))
        try:
            grid = api.lake_grid(lake_id, outlines.load(lake_id))
        except Exception as e:  # one broken outline must not stop every other lake
            print(f"  lake grid {lake_id}: {e!r}")
            continue
        lake_due = due(loaded, now, WEATHER_HOURS["used"]) if lake_id in used else due_at(loaded, now, LAKE_OTHER_LOOKS)
        if points != len(grid.samples) or lake_due:
            stale.append((lake_id, grid))
    # Used lakes first, in batches of their own (see club_weather).
    stale.sort(key=lambda s: s[0] not in used)
    return stale


def _load_lake_points(state: State, owners: list[str], points: list[tuple[float, float]], used: set[str],
                      now: datetime) -> set[str]:
    """Loads the forecasts of the lakes' sample points (`owners` names each point's lake, used lakes
    first) and keeps a lake's new forecast only when every one of its points came back.
    Returns the lakes that got a new forecast."""
    forecasts, problems = [], []
    n_used = sum(1 for o in owners if o in used)
    for in_use, some in ((True, points[:n_used]), (False, points[n_used:])):
        if some:
            with call_log.part(in_use):
                loaded, trouble = asyncio.run(_batched(some, open_meteo.LAKE_HOURLY))
            forecasts += loaded
            problems += trouble
    for line in problems:
        print("  lake weather", line)
    per_lake: dict[str, list] = {}
    for lake_id, weather in zip(owners, forecasts, strict=True):
        per_lake.setdefault(lake_id, []).append(weather)
    fresh: set[str] = set()
    for lake_id, weathers in per_lake.items():
        if all(w is not None for w in weathers):
            state.lakes[lake_id] = (now, len(weathers), weathers)
            fresh.add(lake_id)
            place_log.note("lake", lake_id, lake_id in used, len(weathers))
    return fresh


def ice_kept_path(state: State) -> Path | None:
    """The ice map's kept masks and read files live in their own file next to the state, written only
    when a look changed them (twice a day at most), so the state written every run stays small."""
    return state.path.with_name(f"{state.path.stem}-ice{state.path.suffix}") if state.path else None


def load_ice_kept(state: State) -> lake_ice_satellite.Kept:
    path = ice_kept_path(state)
    try:
        if path and path.exists():
            kept = _unpack(path.read_bytes())
            if isinstance(kept, lake_ice_satellite.Kept):
                return kept
    except Exception as e:  # a broken file only means working the masks out again
        print(f"  ice map: kept masks not readable, starting afresh: {e!r}")
    return lake_ice_satellite.Kept()


def save_ice_kept(state: State, kept: lake_ice_satellite.Kept) -> None:
    if path := ice_kept_path(state):
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_whole(path, _pack(pickle.dumps(kept, protocol=5)))


def satellite_ice(state: State, lake_ids: list[str], now: datetime) -> None:
    """Looks at the satellite ice map twice a day in the ice season and hands the passes to the API."""
    today = now.astimezone(LOCAL).date()
    if ice.out_of_season(today):
        state.ice_map = (None, {})
        return
    checked, passes = state.ice_map
    if lake_ice_satellite.configured() and ice_map_due(checked, now):
        lakes = locations.load().lakes
        shores = {}
        for lake_id in lake_ids:
            lake = lakes.get(lake_id)
            rings = outlines.load(lake_id) if lake and lake.kind == "lake" else None
            if rings:
                shores[lake_id] = rings[0]
        kept = load_ice_kept(state)
        before = pickle.dumps(kept, protocol=5)
        passes = lake_ice_satellite.fetch(shores, today, kept)
        if pickle.dumps(kept, protocol=5) != before:
            save_ice_kept(state, kept)
        if line := lake_ice_satellite.look_line():
            print(" ", line)
        state.ice_map = (now, passes)
        for lake_id, found in sorted(passes.items()):
            last = found[-1]
            print(f"  satellite ice {lake_id}: {last.day} seen {last.seen_share:.0%} ice {last.ice_share:.0%}")
    api.prepared.satellite_ice.clear()
    api.prepared.satellite_ice.update(passes)


def water_log_archive() -> str | None:
    """Where the water log is copied once a day, off the Pi: WATER_LOG_ARCHIVE (an rclone
    destination), else the bucket PUBLISH_UPLOAD sends /v1 to, under archive/water_log
    (outside /v1, so api.rowfrog.com does not serve it). None: no copy.
    The bucket target may end in "/v1" or "/v1/". The archive ends in "/": a target that ends
    in a slash is a folder to rclone, so it does not first ask R2 whether it is a single file
    (that asking answered 404 about 236 times a day for "v1"; owner, 29 Nov 2026)."""
    if os.environ.get("WATER_LOG_ARCHIVE"):
        return os.environ["WATER_LOG_ARCHIVE"]
    for word in shlex.split(os.environ.get("PUBLISH_UPLOAD", "")):
        bucket = word.removesuffix("/")
        if bucket.endswith("/v1") and ":" in bucket:
            return bucket[: -len("/v1")] + "/archive/water_log/"
    return None


def archive_water_log() -> None:
    """Copies the water log to the archive (rclone copy: adds and updates, never deletes there)."""
    target = water_log_archive()
    if not this_run.water_log or not target or not this_run.water_log.exists():
        return
    try:
        command = ["rclone", "copy", str(this_run.water_log), target, "--checksum", "--stats", "0", "--log-level", "NOTICE"]
        result = subprocess.run(command, timeout=300, check=False)
        source_status.note_command(command, result.returncode)
        print(f"  water log copied to {target} (exit {result.returncode})")
    except (OSError, subprocess.SubprocessError) as e:
        source_status.note_command(command, error=e)
        print(f"  water log not copied: {e!r}")


def log_station_water(state: State, now: datetime) -> None:
    """Appends the new hourly readings of the lake stations clubs read to the water log (water_log.py)."""
    if not this_run.water_log:
        return
    clubs = locations.load().clubs
    names: dict[str, str] = {}
    lakes: dict[str, list[str]] = {}
    for club_id, station in water_stations._load().items():
        if station.kind != "lake" or club_id not in clubs:
            continue
        names[station.key] = station.name or ""
        if clubs[club_id].lake_id not in lakes.setdefault(station.key, []):
            lakes[station.key].append(clubs[club_id].lake_id)
    for lake in locations.load().lakes.values():
        if lake.gkd_water_temperature_station:
            key = water_stations.Station("gkd", lake.gkd_water_temperature_station).key
            if lake.id not in lakes.setdefault(key, []):
                lakes[key].append(lake.id)
    history = {key: saved[1] for key, saved in api.prepared.last_water.items() if key in lakes and saved and saved[1]}
    try:
        n = water_log.log_stations(this_run.water_log, water_log.Stations(history, names, lakes), state.water_logged, now)
        print(f"  water log: {n} station rows")
    except OSError as e:
        print(f"  water log not written: {e!r}")


def station_lake_water(state: State, now: datetime) -> None:
    """Once a night, asks the GKD stations of water_log.STATION_LAKES for their
    page (about a day of readings) and logs the hours. One request per station,
    no retry; after a firewall rejection the rest wait for the next night."""
    if not this_run.water_log or now.hour not in STATION_LAKE_HOURS:
        return
    today = now.date().isoformat()
    if state.water_logged.get("station-night") == today:
        return
    state.water_logged["station-night"] = today

    async def ask() -> dict[str, list]:
        found = {}
        async with httpx.AsyncClient() as client:
            for i, s in enumerate(water_log.STATION_LAKES):
                if i:
                    await asyncio.sleep(STATION_LAKE_PAUSE_S)
                try:
                    _, history = await gkd.fetch_recent(client, s.station, now)
                    found[s.key] = history
                except gkd.Rejected:
                    # The block is on the Pi's address: the other stations would only make it worse.
                    print(f"  water log: GKD rejected {s.station}; the rest wait for tomorrow")
                    break
                except (httpx.HTTPError, ValueError) as e:
                    print(f"  water log: {s.station} {e!r}")
        return found

    history = asyncio.run(ask())
    names = {s.key: s.name for s in water_log.STATION_LAKES}
    lakes = {s.key: [s.id] for s in water_log.STATION_LAKES}
    try:
        n = water_log.log_stations(this_run.water_log, water_log.Stations(history, names, lakes), state.water_logged, now)
        print(f"  water log: {n} rows from {len(history)} of {len(water_log.STATION_LAKES)} station lakes")
    except OSError as e:
        print(f"  water log not written: {e!r}")


def satellite_water(state: State, lake_ids: list[str], now: datetime) -> None:
    """Looks once a day for satellite lake temperatures of the lakes without a GKD station and hands them to the API."""
    today = now.astimezone(LOCAL).date()
    looked, files, readings = state.water_satellite
    if looked != today and now.hour >= WATER_SATELLITE_HOUR:
        lakes = locations.load().lakes
        shores = {}
        for lake_id in lake_ids:
            lake = lakes.get(lake_id)
            # Lakes with their own station are looked at too: the app keeps the station's value
            # (api.py uses the satellite only without one), and the log pairs the two.
            rings = outlines.load(lake_id) if lake and lake.kind == "lake" else None
            if rings:
                shores[lake_id] = rings[0]
        if this_run.water_log:
            # Lakes with a GKD station and no club, for the log only (no lake in the app has these ids).
            for s in water_log.STATION_LAKES:
                shores.setdefault(s.id, water_log.circle(s.lon, s.lat, s.radius_m))
        # Every look searches LANDSAT_DAYS back, since the catalogue adds scenes days late; scenes
        # read on an earlier day are skipped.
        lake_temperature_satellite.landsat_looks.clear()
        found = lake_temperature_satellite.fetch(shores, today, files, landsat_read=state.landsat_read)
        if this_run.water_log:
            try:
                n = water_log.log_satellite(this_run.water_log, found, lake_temperature_satellite.landsat_looks, state.water_logged, now)
                print(f"  water log: {n} satellite rows")
            except OSError as e:  # the log must never stop a publish run
                print(f"  water log not written: {e!r}")
        archive_water_log()
        readings = lake_temperature_satellite.merge(readings, found, today, water_estimate.MAX_AGE_DAYS)
        # The two newest LSWT files are all that is used.
        files = {name: files[name] for name in sorted(files)[-2:]}
        state.water_satellite = (today, files, readings)
        print(f"  satellite water temperature: {len(readings)} of {len(shores)} lakes seen")
    api.prepared.satellite_water.clear()
    api.prepared.satellite_water.update(readings)


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        return {}


def publish_ice_map(out: Path, lake_ids: list[str], today: date) -> None:
    """The newest usable satellite ice pass of each lake, as a picture over the lake (winter only)."""
    for lake_id in lake_ids:
        meta_path = out / "lakes" / lake_id / "satellite"
        meta = _read_json(meta_path)
        usable = [
            p
            for p in api.prepared.satellite_ice.get(lake_id, [])
            if p.seen_share >= ice.SATELLITE_SEEN_SHARE and p.bbox and (today - p.day).days <= ice.SATELLITE_DAYS
        ]
        if not usable:
            if meta.pop("ice", None) is not None:
                write(meta_path, meta)
            continue
        newest = usable[-1]
        if (meta.get("ice") or {}).get("date") == newest.day.isoformat():
            continue
        image = lake_ice_satellite.png(newest)
        if image is None:
            continue
        png_path = out / "lakes" / lake_id / "ice.png"
        png_path.parent.mkdir(parents=True, exist_ok=True)
        png_path.write_bytes(image)
        _upload(png_path)
        _upload_waiting()  # the map first, then the file that names it
        meta["ice"] = {
            "date": newest.day.isoformat(),
            "seenShare": round(newest.seen_share, 2),
            "iceShare": round(newest.ice_share, 2),
            "bbox": [round(v, 5) for v in newest.bbox],
            "image": "ice.png",
            "attribution": club_forecast.ice_credit(newest.day.year),
            "v": _picture_version(png_path),  # always ice.png: the apps add the mark to its address
        }
        write(meta_path, meta)


# Lakes whose pictures are looked for side by side: 2 since the Pi trial of 10-17 Dec 2026 (decision
# 0105; 7-20 % faster, no 429s); 1 is one after another. Copernicus' pace limit (sentinel2.PACER)
# is shared, so the big refresh runs, held by the units per minute, gain little.
PICTURES_AT_ONCE = 2


def pictures_at_once() -> int:
    try:
        return max(1, int(os.environ.get("PICTURES_AT_ONCE", PICTURES_AT_ONCE)))
    except ValueError:
        return PICTURES_AT_ONCE


class PictureAreas(NamedTuple):
    """`places`: pictures without a lake outline (see club_places), by id with their ring.
    `areas`: the used clubs' squares by lake (see club_areas), for the cloud around each club."""

    places: dict | None = None
    areas: dict | None = None


NO_PICTURE_AREAS = PictureAreas()


def publish_pictures(out: Path, lake_ids: list[str], used: set[str], now: datetime, extra: PictureAreas = NO_PICTURE_AREAS) -> None:
    """Looks for newer Sentinel-2 pictures of the lakes whose last look is old enough
    (with `extra`, also of places without an outline, and the cloud around the used clubs).

    Two per lake: the latest pass, whatever the cloud, and the latest clear
    one. Looks come at most 5 days apart and cover 30 days, so the clear one
    kept from an earlier look is still the newest clear pass there is. A lake looked at for the first time is
    searched over a whole year, so every lake has a picture.
    """
    client = sentinel2.client()
    if client is None:
        return
    places, areas = extra
    run = PictureLooks(out, used, now, places or {}, areas or {})
    run.clients.append(client)
    deferred_before = set(_read_json(this_run.deferred_pictures).get("lakes", [])) if this_run.deferred_pictures else set()
    queue = sorted(lake_ids, key=lambda i: (i not in deferred_before, i not in used, i))
    try:
        run.look_at(queue, pictures_at_once())
    finally:
        call_log.set_part(None)
        for c in run.clients:
            c.close()
        _keep_deferred(run.deferred, deferred_before)


class PictureJob(NamedTuple):
    """One lake's look in this run."""

    lake_id: str
    rings: list
    old: dict  # the lake's satellite file so far
    first: bool  # searched over a whole year
    sharp_ok: bool  # may fetch sharp tiles (used lakes)


class PictureLooks:
    """One run's picture looks: which lakes are due, each lake's look, and the lakes Copernicus refused."""

    def __init__(self, out: Path, used: set[str], now: datetime, places: dict, areas: dict) -> None:
        self.out, self.used, self.now, self.places, self.areas = out, used, now, places, areas
        self.today = now.date()
        self.clients: list = []  # the sign-in's clients; a 401 renews it, the old ones are closed at the end
        self.renew = threading.Lock()
        self.signed_out = threading.Event()
        self.looked = 0
        self.deferred: list[str] = []  # refused twice again: first in the next run
        self.again: set[str] = set()  # refused twice: asked again at the end of this run

    def look_at(self, queue: list[str], at_once: int) -> None:
        if at_once <= 1:
            for lake_id in _queue(queue, self.deferred, self.again):
                job = self.due(lake_id)
                if job is not None:
                    self.outcome(lake_id, self.look(job))
            return
        # PICTURES_AT_ONCE lakes side by side (trial, owner 10 Dec 2026); the pacer keeps the
        # requests and units of all of them below Copernicus' limits. Lakes refused twice are
        # asked again at the end, one after another, as with one at a time.
        jobs = [job for job in (self.due(lake_id) for lake_id in queue) if job is not None]
        with ThreadPoolExecutor(at_once, thread_name_prefix="pictures") as pool:
            for job, result in zip(jobs, pool.map(self.look, jobs), strict=True):
                self.outcome(job.lake_id, result)
        for lake_id in sorted(self.again):
            job = self.due(lake_id)
            if job is not None:
                self.outcome(lake_id, self.look(job))

    def due(self, lake_id: str) -> PictureJob | None:
        """The lake's look when it is to be looked at in this run, else None."""
        if self.signed_out.is_set():
            return None
        rings = self.places.get(lake_id) or outlines.load(lake_id)
        old = _read_json(self.out / "lakes" / lake_id / "satellite")
        version = old.get("searchVersion", 0)
        first = version < PICTURE_FIRST_SEARCH_BEFORE
        checked = None if version != PICTURE_SEARCH_VERSION or "checkedAt" not in old else datetime.fromisoformat(old["checkedAt"])
        refresh = PICTURE_REFRESH["used" if lake_id in self.used else "other"]
        sharp_ok = lake_id in self.used
        if sharp_ok and rings and checked and self.now - checked >= SHARP_RETRY and _lacks_sharp(old, rings[0]):
            checked = None  # look again until every picture has its tiles
        if lake_id not in self.again and (not rings or (checked and self.now - checked < refresh) or self.looked >= PICTURES_PER_RUN):
            return None
        if lake_id not in self.again:
            self.looked += 1
        return PictureJob(lake_id, rings, old, first, sharp_ok)

    def look(self, job: PictureJob) -> str:
        """One lake's look: "done", "deferred" (refused twice) or "failed"."""
        lake_id = job.lake_id
        if self.signed_out.is_set():
            return "failed"
        call_log.set_part(lake_id in self.used)
        started, units = time.monotonic(), sentinel2.units_here()
        c = self.clients[-1]
        try:
            body, staged = self.search(c, job)
        except sentinel2.Deferred:
            timing.item("pictures", lake_id, time.monotonic() - started, None, sentinel2.units_here() - units)
            return "deferred"
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401:  # the sign-in lasts minutes; renew it once
                self.sign_in_again(c)
            print(f"  picture {lake_id}: HTTP {e.response.status_code} {e.response.text[:200]}")
            return "failed"
        except (httpx.HTTPError, KeyError, ValueError) as e:
            print(f"  picture {lake_id}: {e!r}")
            return "failed"
        finally:
            call_log.set_part(None)
        timing.item("pictures", lake_id, time.monotonic() - started, None, sentinel2.units_here() - units)
        body.update(checkedAt=self.now.replace(microsecond=0).isoformat(), searchVersion=PICTURE_SEARCH_VERSION)
        _commit_staged(staged)  # the new pictures take their places with the file that names them
        _upload_waiting()  # the pictures first, then the file that names them
        write(self.out / "lakes" / lake_id / "satellite", body)
        shown = {k: (body.get(k) or {}).get("date") for k in ("latest", "clearest")}
        print(f"  picture {lake_id}: latest {shown['latest']}, clearest {shown['clearest']}")
        return "done"

    def search(self, c, job: PictureJob) -> tuple[dict, list]:
        """Searches the lake's passes and stages its pictures; returns the new satellite file and the staged pictures.
        On any error the staged pictures are dropped and the old ones stay with the old file."""
        lake_id, rings, old = job.lake_id, job.rings, job.old
        days = sentinel2.FIRST_SEARCH_DAYS if job.first else sentinel2.SEARCH_DAYS
        staged: list = []
        try:
            latest, mostly_clear, clearest = sentinel2.choose(
                sentinel2.cloud_by_day(c, rings[0], self.today - timedelta(days=days), self.today)
            )
            body = _picture_meta(
                self.out / "lakes" / lake_id, rings[0], old, Found(latest, clearest, mostly_clear), Render(c, job.sharp_ok, staged)
            )
            if body.get("latest"):
                _club_cloud(c, body["latest"], self.areas.get(lake_id, {}), old.get("latest"))
        except BaseException:
            _discard_staged(staged)
            raise
        return body, staged

    def sign_in_again(self, c) -> None:
        """After a 401 with client `c`: one new sign-in for all threads; none means no more pictures in this run."""
        with self.renew:
            if self.clients[-1] is c:
                fresh = sentinel2.client()
                if fresh is None:
                    self.signed_out.set()
                else:
                    self.clients.append(fresh)

    def outcome(self, lake_id: str, result: str) -> None:
        if result != "deferred":
            return
        if lake_id in self.again:
            print(f"  picture {lake_id}: Copernicus refused it twice again (429); first in the next run")
            self.deferred.append(lake_id)
        else:
            print(f"  picture {lake_id}: Copernicus refused it twice (429); asked again at the end")
            self.again.add(lake_id)


def _keep_deferred(deferred: list[str], deferred_before: set[str]) -> None:
    """Keeps the lakes refused twice again for the next run (or drops the file when there are none)."""
    if this_run.deferred_pictures is None or not (deferred or deferred_before):
        return
    try:
        if deferred:
            this_run.deferred_pictures.write_text(json.dumps({"lakes": sorted(deferred)}), encoding="utf-8")
        else:
            this_run.deferred_pictures.unlink(missing_ok=True)
    except OSError as e:
        print(f"  deferred pictures not kept: {e!r}")


def _queue(lakes: list[str], deferred: list[str], again: set[str]):
    """The lakes in order, then those Copernicus refused twice in this run, once more each."""
    yield from lakes
    done: set[str] = set()
    while True:
        waiting = [i for i in sorted(again) if i not in done]
        if not waiting:
            return
        for lake_id in waiting:
            done.add(lake_id)
            yield lake_id


# Half the side of the square around a club's launch point whose cloud counts.
CLUB_PLACE_M = 500
# Half the side of the square around a club on a lake whose cloud decides whether its
# satellite card opens on the clearest picture (owner 2026-11-12, docs/decisions/0024).
CLUB_AREA_M = 1000


def square(lat: float, lon: float, half_m: float) -> list[tuple[float, float]]:
    """The ring of the square of `2 * half_m` around a point."""
    dlat = half_m / 110_540
    dlon = half_m / (111_320 * math.cos(math.radians(lat)))
    return [(lon - dlon, lat - dlat), (lon + dlon, lat - dlat), (lon + dlon, lat + dlat), (lon - dlon, lat + dlat)]


def club_places(clubs) -> dict[str, list[list[tuple[float, float]]]]:
    """Picture places of clubs on water without an outline, "club-<id>".

    A club on a river without a section (or on an unknown water) gets a picture of at
    least 4 x 3 km around its launch point (sentinel2.MIN_WIDTH_M); clouds are
    counted over the square kilometre around it.
    """
    places = {}
    for club in clubs:
        if outlines.load(club.lake_id):
            continue
        places[f"club-{club.id}"] = [square(club.launch_point.lat, club.launch_point.lon, CLUB_PLACE_M)]
    return places


def club_areas(clubs) -> dict[str, dict[str, list[tuple[float, float]]]]:
    """By lake, the square of about 2 x 2 km around each used club's launch point, by club id."""
    areas: dict[str, dict[str, list[tuple[float, float]]]] = {}
    for club in clubs:
        point = club.launch_point
        areas.setdefault(club.lake_id, {})[club.id] = square(point.lat, point.lon, CLUB_AREA_M)
    return areas


def _club_cloud(client, entry: dict, areas: dict, old_entry: dict | None) -> None:
    """Adds to a latest picture the share under cloud around each club on the lake ("clubCloud").

    Kept from `old_entry` for the same pass; only clubs not measured yet cost a request.
    The apps open the clearest picture when it reaches 0.9 there (docs/decisions/0024).
    """
    if not areas:
        return
    kept = (_same_drawing(old_entry, entry) or {}).get("clubCloud", {})
    found = {k: v for k, v in kept.items() if k in areas}
    for club_id, ring in sorted(areas.items()):
        if club_id in found:
            continue
        share = sentinel2.cloud_on(client, ring, date.fromisoformat(entry["date"]))
        if share is not None:
            found[club_id] = round(share, 2)
    if found:
        entry["clubCloud"] = found


def river_places(lakes: dict, lake_ids: list[str]) -> dict[str, list[list[tuple[float, float]]]]:
    """Picture places of the river sections: the box of about 10 km around
    their clubs (builder's pictureBox), not the whole stretch."""
    places = {}
    for lake_id in lake_ids:
        lake = lakes.get(lake_id)
        if lake is not None and lake.section is not None:
            w, s, e, n = lake.section.picture_box
            places[lake_id] = [[(w, s), (e, s), (e, n), (w, n)]]
    return places


def _lacks_sharp(old: dict, ring) -> bool:
    """Whether a picture shown for a lake that gets sharp tiles has none yet."""
    if not sentinel2.sharp_size(sentinel2.frame(ring)[0]):
        return False
    return any(e and "tiles" not in e for e in (old.get(k) for k in ("latest", "clearest", "mostlyClear")))


def _picture_version(path: Path) -> str:
    """A short mark of the picture file's content ("v" in the satellite file).

    The apps keep a picture under its day and frame; a pass drawn again for the
    same day would otherwise keep showing the old copy next to the new file's
    caption and "i" (7 Dec 2026: the iPad showed Außenalster's 4 Dec picture with
    a grey strip, the published one had none). The apps add "v" to the address.
    """
    return hashlib.sha1(path.read_bytes()).hexdigest()[:8]


def _upload(path: Path) -> None:
    """Sends a picture file written outside write() during the run (PUBLISH_UPLOAD), like the maps.

    Before 7 Dec 2026 satellite pictures, tiles, overviews and ice.png reached R2 only
    with the Pi's daily full copy, while the satellite file naming them went up at
    once: phones then kept an older picture under the new day's address.
    """
    if this_run.uploader is not None:
        this_run.uploader.add(path)


def _upload_waiting() -> None:
    """Sends what is waiting now, so pictures are online before the file that names them."""
    if this_run.uploader is not None:
        this_run.uploader.send()


def _same_drawing(before: dict | None, entry: dict) -> dict | None:
    """`before` when it describes the same drawing of the pass as `entry`, else None.

    Files made from a picture (the 10 m tiles, the overview, the cloud around each
    club) are kept only with the drawing they were made from: when the day's picture
    was drawn again, they are made again too, so the full view and the card never
    show two drawings (7 Dec 2026, after the Außenalster 4 Dec mix-up). An entry from
    before the mark ("v") counts as the same drawing when its day is.
    """
    if not before or before.get("date") != entry.get("date"):
        return None
    return before if before.get("v", entry.get("v")) == entry.get("v") else None


STAGED = ".new"


def _staged(path: Path, staged: list) -> Path:
    """Where a new picture file (or tiles folder) is written until its lake's look is complete.

    A look writes several files: the pictures, their tiles and overview, then the cloud around
    each club. When a later step failed, the new jpg was already in place beside the old
    satellite file, which then named it with the old day and frame (stale copies audit #14,
    12 Dec 2026). Now the new files wait under "<name>.new" and take their places, with
    their uploads, only together with the satellite file that names them (_commit_staged).
    """
    tmp = path.with_name(path.name + STAGED)
    if tmp.is_dir():
        shutil.rmtree(tmp)
    staged.append((tmp, path))
    return tmp


def _current(path: Path, staged: list) -> Path:
    """The file as this look has it: the staged one when it wrote a new one, else the one in place."""
    return next((tmp for tmp, final in staged if final == path), path)


def _commit_staged(staged: list) -> None:
    """Puts a look's new files in their places and hands them to the uploader; then the clean-ups."""
    for item in staged:
        if callable(item):
            continue
        tmp, final = item
        if tmp.is_dir():
            shutil.rmtree(final, ignore_errors=True)
            tmp.rename(final)
            for tile in sorted(final.iterdir()):
                _upload(tile)
        else:
            os.replace(tmp, final)
            _upload(final)
    for item in staged:
        if callable(item):
            item()
    staged.clear()


def _discard_staged(staged: list) -> None:
    """Drops a failed look's new files: the old ones stay beside the old satellite file."""
    for item in staged:
        if callable(item):
            continue
        tmp = item[0]
        if tmp.is_dir():
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            tmp.unlink(missing_ok=True)
    staged.clear()


class Found(NamedTuple):
    """The passes a look chose (sentinel2.choose); None where nothing is new."""

    latest: object
    clearest: object
    mostly_clear: object = None


class Render(NamedTuple):
    """How a look draws: its Copernicus client, whether the lake gets its 10 m tiles (`sharp_ok`), and
    `staged`, the look's list of new files (_staged), put in place by the caller with the satellite
    file; without it they are put in place before _picture_meta returns."""

    client: object = None
    sharp_ok: bool = True
    staged: list | None = None


DRAW_HERE = Render()


def _picture_meta(folder: Path, ring, old: dict, found: Found, render: Render = DRAW_HERE) -> dict:
    """The satellite file's picture part, rendering the pictures that are new.

    A third, "mostly clear" picture is added only when it is newer than the
    clearest and not the latest itself, so it shows something the other two don't.
    Lakes too big for 10 m in one picture also get each picture at 10 m in
    tiles, and the biggest an overview, for the full-screen view ("sharp"),
    while someone uses them (`sharp_ok`): for all 19 they would take about
    44 % of the free Copernicus processing units (owner's pick 2026-10-26).
    """
    latest, clearest, mostly_clear = found
    client, sharp_ok, staged = render
    bbox, width, height = sentinel2.frame(ring)
    sharp = sentinel2.sharp_size(bbox) if sharp_ok else None
    body = {k: v for k, v in old.items() if k in ("ice",)}
    body.update(bbox=[round(v, 5) for v in bbox], width=width, height=height)
    if sharp:
        grid = sentinel2.tiles(bbox, *sharp)
        body["sharp"] = {
            "width": sharp[0],
            "height": sharp[1],
            "tile": sentinel2.TILE_PIXELS,
            "rows": grid[-1][0] + 1,
            "columns": grid[-1][1] + 1,
        }
    own = staged is None
    staged = [] if own else staged
    _drop_left_staged(folder)
    frame = PictureFrame(client, folder, bbox, width, height, sharp, staged)
    # The tiles follow from the frame, so gaining or losing them keeps the pictures.
    old_frame = old.get("bbox") == body["bbox"] and old.get("width") == width
    if latest is not None or clearest is not None:
        folder.mkdir(parents=True, exist_ok=True)
    for kind, chosen in (("latest", latest), ("clearest", clearest)):
        before = old.get(kind) if old_frame else None
        if chosen is None:  # nothing new: keep showing the last one
            if before:
                body[kind] = before if sharp else {k: v for k, v in before.items() if k not in ("tiles", "overview")}
            continue
        same = body["latest"] if kind == "clearest" and latest is not None and chosen.day == latest.day else None
        body[kind] = _picture_entry(frame, kind, chosen, before, same)
    clear_day = (body.get("clearest") or {}).get("date", "")
    if mostly_clear and latest and mostly_clear.day != latest.day and mostly_clear.day.isoformat() > clear_day:
        body["mostlyClear"] = _picture_entry(frame, "mostly-clear", mostly_clear, old.get("mostlyClear") if old_frame else None, None)
    shown = (body.get("latest"), body.get("mostlyClear"), body.get("clearest"))
    years = sorted({e["date"][:4] for e in shown if e})
    if years:
        body["attribution"] = f"Contains modified Copernicus Sentinel data {', '.join(years)}"
    staged.append(functools.partial(_clean_up_pictures, folder, {e.get(k) for e in shown if e for k in ("tiles", "overview")}))
    if own:
        try:
            _commit_staged(staged)
        except BaseException:
            _discard_staged(staged)
            raise
    return body


class PictureFrame(NamedTuple):
    """What every picture of one lake's look shares."""

    client: object
    folder: Path
    bbox: tuple
    width: int
    height: int
    sharp: tuple | None  # the 10 m size when the lake gets tiles
    staged: list  # the look's new files (_staged)


def _drop_left_staged(folder: Path) -> None:
    """Removes staged files left by a run that stopped in the middle of a look."""
    if folder.is_dir():
        for left in folder.glob(f"*{STAGED}"):
            shutil.rmtree(left) if left.is_dir() else left.unlink()


def _picture_entry(frame: PictureFrame, kind: str, found, before: dict | None, same: dict | None) -> dict:
    """One picture's entry, rendering it when it is new. `before`: its entry from the last look (same frame);
    `same`: the latest picture's entry when this one is the same pass (its file is copied)."""
    entry = {"date": found.day.isoformat(), "lakeCloud": round(found.lake_cloud, 2), "image": f"satellite-{kind}.jpg"}
    path = frame.folder / entry["image"]
    if before and before.get("date") == entry["date"] and path.exists() and not _tiles_now(before, frame.sharp, frame.bbox):
        if before.get("gap"):
            entry["gap"] = before["gap"]  # already there
    elif same is not None:
        _staged(path, frame.staged).write_bytes(_current(frame.folder / "satellite-latest.jpg", frame.staged).read_bytes())
        if same.get("gap"):
            entry["gap"] = same["gap"]
    else:
        data, gap = sentinel2.picture(frame.client, frame.bbox, frame.width, frame.height, found.day)
        _staged(path, frame.staged).write_bytes(data)
        if gap:
            entry["gap"] = gap  # share of the picture the pass did not see, drawn grey
    entry["v"] = _picture_version(_current(path, frame.staged))
    if frame.sharp:
        entry.update(_sharp(frame, kind, found.day, _same_drawing(before, entry), same))
    return entry


def _clean_up_pictures(folder: Path, kept: set) -> None:
    """Removes the single picture of the first version, and the sharp files of pictures no longer
    shown, or of a lake that no longer needs them (`kept`: the tiles and overviews still named)."""
    (folder / "satellite.jpg").unlink(missing_ok=True)
    for kind in ("latest", "clearest", "mostly-clear"):
        if f"satellite-{kind}-tiles" not in kept and (folder / f"satellite-{kind}-tiles").exists():
            shutil.rmtree(folder / f"satellite-{kind}-tiles")
        if f"satellite-{kind}-overview.jpg" not in kept:
            (folder / f"satellite-{kind}-overview.jpg").unlink(missing_ok=True)


_SHARP_LOCK = threading.Lock()


def _tiles_now(before: dict, sharp, bbox) -> bool:
    """Whether a picture kept from an earlier run gets its 10 m tiles in this run, so it is drawn again with them.

    Tiles that waited for a later run (SHARP_TILES_PER_RUN) were drawn from Copernicus's data of
    that run, which can have been filled in since the picture was drawn; with the picture's "v"
    they showed another drawing in the full view than the card (stale copies audit #15, 12 Dec
    2026). Drawn in the same run, both come from the same data, and the picture's "v" tells the
    phones it is new. Only when this run's share of tiles has room for them.
    """
    if not sharp or before.get("tiles"):
        return False
    with _SHARP_LOCK:
        return this_run.sharp_tiles_left >= len(sentinel2.tiles(bbox, *sharp))


def _sharp(frame: PictureFrame, kind: str, day, before: dict | None, same: dict | None = None) -> dict:
    """Renders one picture at 10 m in tiles (and an overview for the biggest lakes) unless it is already there.

    `same` is the entry of another picture of the same pass, whose files are copied.
    Tiles are written to a fresh folder that replaces the old one with the satellite file
    (the frame's `staged`, see _staged), so a failed run leaves the old tiles beside the old satellite file.
    """
    client, folder, bbox, size, staged = frame.client, frame.folder, frame.bbox, frame.sharp, frame.staged
    tiles_dir = f"satellite-{kind}-tiles"
    grid = sentinel2.tiles(bbox, *size)
    overview = sentinel2.overview_size(*size)
    fields = {"tiles": tiles_dir}
    if overview:
        fields["overview"] = f"satellite-{kind}-overview.jpg"
    complete = all((folder / tiles_dir / f"{row}-{col}.jpg").exists() for row, col, *_ in grid) and (
        not overview or (folder / fields["overview"]).exists()
    )
    if before and before.get("date") == day.isoformat() and before.get("tiles") == tiles_dir and complete:
        return fields
    copy = same if same and same.get("tiles") and (not overview or same.get("overview")) else None
    if not copy:
        with _SHARP_LOCK:  # lakes looked at side by side (PICTURES_AT_ONCE) share the budget
            if this_run.sharp_tiles_left < len(grid):
                return {}  # in a later run
            this_run.sharp_tiles_left -= len(grid)
    own = staged is None
    staged = [] if own else staged
    new = _staged(folder / tiles_dir, staged)
    new.mkdir(parents=True)
    if copy:
        shutil.copytree(_current(folder / copy["tiles"], staged), new, dirs_exist_ok=True)
    else:
        for row, col, box, w, h in grid:
            (new / f"{row}-{col}.jpg").write_bytes(sentinel2.jpeg(client, box, w, h, day))
    if overview:
        data = (_current(folder / copy["overview"], staged).read_bytes() if copy
                else sentinel2.jpeg(client, bbox, *overview, day))
        _staged(folder / fields["overview"], staged).write_bytes(data)
    if own:
        _commit_staged(staged)
    return fields


# Left out when comparing a new file with the published one: the time it was built.
BUILD_TIME_KEYS = ("generatedAt",)


def unchanged(path: Path, body) -> bool:
    """True when the published file says the same apart from when it was built.
    Such a file is left as it is, so the gateway answers "not changed" and the
    app doesn't download it again (forecasts are trimmed to the current hour,
    so a kept build time is at most about an hour old)."""
    if not isinstance(body, dict) or not path.is_file():
        return False
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(old, dict):
        return False
    strip = lambda d: {k: v for k, v in d.items() if k not in BUILD_TIME_KEYS}  # noqa: E731
    return strip(old) == strip(json.loads(json.dumps(body, ensure_ascii=False)))




def content_print(body: dict) -> str:
    """A short fingerprint of what a file says apart from when it was built (as unchanged() compares)."""
    stripped = {k: v for k, v in body.items() if k not in BUILD_TIME_KEYS}
    return hashlib.blake2b(json.dumps(stripped, ensure_ascii=False).encode(), digest_size=8).hexdigest()


def _print_key(path: Path) -> str:
    try:
        return path.relative_to(this_run.file_prints_root).as_posix() if this_run.file_prints_root else str(path)
    except ValueError:
        return str(path)


def _file_stamp(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


# Each changed /v1 file is checked against its schema before it is written (decision 0094).
# Report only for now: a file that doesn't fit is still published; the run's info says so.
SCHEMA_LINES_MAX = 3  # problems printed per run; the rest are only counted
# The check must not slow the run noticeably: past this many seconds in a run, the remaining
# files are counted as skipped. In the cloud a club forecast took about 3 ms and the sample
# lake view about 14 ms (4 Dec 2026); the Pi is several times slower, so the run info's
# schema_s shows what it really costs there.
# 30 s since 12 Dec 2026 (owner: every file checked): 5-12 Dec on the Pi a file took about
# 18 ms, so an all-club run's ~935 files need about 17 s; 10 s skipped ~370 of them.
# 60 s since 19 Dec 2026 (week 2): the all-club runs (~994 files) hit 30 s 39 times in a week and
# skipped up to 318 files; checking them all takes about 42 s. Other runs take under a second.
SCHEMA_BUDGET_S = 60.0


def check_schema(path: Path, body) -> None:
    if this_run.schema_seconds >= SCHEMA_BUDGET_S:
        this_run.schema_skipped += 1
        return
    started = time.perf_counter()
    bad_before = this_run.schema_check.bad
    found = this_run.schema_check.check(_print_key(path), body)
    if found and bad_before < SCHEMA_LINES_MAX:
        print(f"  schema: {_print_key(path)} {found[0]}" + (f" (+{len(found) - 1} more)" if len(found) > 1 else ""), flush=True)
    this_run.schema_seconds += time.perf_counter() - started


def schema_info() -> dict:
    """The run info's schema figures: the result, files checked and not fitting, and the seconds it took."""
    if this_run.schema_check is None:
        return {}
    return {"schema": this_run.schema_check.result(), "schema_checked": this_run.schema_check.checked,
            "schema_bad": this_run.schema_check.bad, "schema_skipped": this_run.schema_skipped, "schema_s": round(this_run.schema_seconds, 2),
            # Fields that may be null, counted so a bug that empties them shows (owner, 12 Dec 2026).
            "schema_nulls": {path: {"null": n, "all": total} for path, (n, total) in sorted(this_run.schema_check.nulls.items())}}


def write(path: Path, body) -> None:
    printed = this_run.file_prints is not None and isinstance(body, dict)
    if printed:
        # Reading a published file back (up to ~3 MB for a lake view) took most of a lake view's
        # time on the Pi once views were built with numpy (Nov 2026). The print kept from the last
        # run tells the same, as long as the file is still the one it was kept for (same size and
        # modification time); otherwise, or with no print yet, the file is read back as before.
        key, now_print, stamp = _print_key(path), content_print(body), _file_stamp(path)
        kept = this_run.file_prints.get(key)
        printed_same = kept is not None and stamp is not None and tuple(kept[1:]) == stamp
        same = kept[0] == now_print if printed_same else unchanged(path, body)
        if same:
            if stamp is not None:
                this_run.file_prints[key] = (now_print, *stamp)
            return
    elif unchanged(path, body):
        return
    if this_run.schema_check is not None:
        check_schema(path, body)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    if printed and (stamp := _file_stamp(path)) is not None:
        this_run.file_prints[key] = (now_print, *stamp)
    if this_run.uploader is not None:
        this_run.uploader.add(path)


class Uploader:
    """Puts each changed file online while the run goes on, instead of all at the end.

    PUBLISH_UPLOAD is a command with `{files}` in it, for example on the Raspberry Pi
        rclone copy ~/site/v1 r2:rowfrog-api/v1/ --files-from-raw {files} --no-check-dest
    Every few seconds the files written since the last time are listed (one path per
    line, relative to the output folder) in a temporary file, and the command is run
    with that file's path for `{files}`. One file is one upload either way, so this
    costs no more uploads than one copy at the end; it only puts each club and lake
    view online seconds after it is built. A failed upload is only logged: the full
    copy after the run (pi/run-publish.sh) still sends every changed file and
    removes the ones that are gone.
    """

    def __init__(self, out: Path, command: str, every: float = 5.0):
        self.out, self.every = out, every
        self.args = shlex.split(command)
        if "{files}" not in self.args:
            raise ValueError("PUBLISH_UPLOAD needs {files} where the list of files goes")
        self.waiting: list[str] = []
        self.sent = self.batches = 0
        # Files whose batch still failed after rclone's own retries (it repeats a refused request,
        # e.g. R2's occasional 503, by itself): named in the log and counted in the run's info.
        self.failed: list[str] = []
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, name="upload", daemon=True)
        self.thread.start()

    def add(self, path: Path) -> None:
        try:
            name = path.relative_to(self.out).as_posix()
        except ValueError:
            return
        with self.lock:
            self.waiting.append(name)

    def _loop(self) -> None:
        while not self.stop.wait(self.every):
            self.send()

    def send(self) -> None:
        with self.lock:
            names, self.waiting = list(dict.fromkeys(self.waiting)), []
        if not names:
            return
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("\n".join(names) + "\n")
        try:
            result = subprocess.run([f.name if a == "{files}" else a for a in self.args], timeout=600)
            sizes = self._sizes(names)
            source_status.note_command(self.args, result.returncode, sent=sum(sizes.values()))
            if self._counted():
                call_log.uploaded(names, sizes, result.returncode == 0, f"exit-{result.returncode}")
            if result.returncode == 0:
                self.sent += len(names)
                self.batches += 1
            else:
                self._failed(names, f"exit {result.returncode}")
        except (OSError, subprocess.SubprocessError) as e:
            source_status.note_command(self.args, error=e)
            if self._counted():
                call_log.uploaded(names, {}, False, "timeout" if isinstance(e, subprocess.TimeoutExpired) else "start-failed")
            self._failed(names, repr(e))
        finally:
            os.unlink(f.name)

    def _failed(self, names: list[str], why: str) -> None:
        self.failed += names
        shown = ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")
        print(f"  upload of {len(names)} files failed ({why}): {shown}; the copy after the run sends them", flush=True)

    def _sizes(self, names: list[str]) -> dict[str, int]:
        """The bytes of each file in one upload (bytes_out in the status file and the call lines)."""
        sizes = {}
        for name in names:
            with contextlib.suppress(OSError):
                sizes[name] = (self.out / name).stat().st_size
        return sizes

    def _counted(self) -> bool:
        """Only uploads to R2 (rclone) are call lines, as in source_status.note_command."""
        return bool(self.args) and os.path.basename(self.args[0]) == "rclone"

    def close(self) -> None:
        self.stop.set()
        self.thread.join()
        self.send()
        failed = len(dict.fromkeys(self.failed))
        print(f"Uploaded {self.sent} files while the run went on, in {self.batches} batches"
              + (f"; {failed} failed, left to the copy after the run" if failed else ""), flush=True)


# UTC hour of the publish run that asks the station lakes (water_log.STATION_LAKES), once a night.
# The ask comes after the club forecasts and lake views, so not with the run's own GKD asks at its
# start, and an hour after the model check's 01:05 UTC GKD pull (agreed with the GKD thread, 17 Nov 2026).
STATION_LAKE_HOURS = {2}
STATION_LAKE_PAUSE_S = 5


def start_uploader(out: Path) -> Uploader | None:
    """The Uploader for PUBLISH_UPLOAD, or None when it is not set (a local run, tests)."""
    command = os.environ.get("PUBLISH_UPLOAD")
    if not command:
        return None
    try:
        return Uploader(out, command, float(os.environ.get("PUBLISH_UPLOAD_EVERY", "5")))
    except ValueError as e:
        print(f"PUBLISH_UPLOAD not used: {e}")
        return None


SITE_FILES = "site_files.txt.gz"
DELETED_FILES = "deleted_files.txt"
# Most club or lake folders one run removes (or a tenth of them, when more): more than that looks like
# a catalogue that did not load whole, so nothing is removed and the line says so (stale copies audit #13).
GONE_PLACES_MAX = 25


def remove_gone_places(out: Path, clubs) -> tuple[int, int] | None:
    """Removes the folders of clubs and lakes that are no longer in the catalogue.

    Their files stayed frozen at the last build, so a saved club kept showing an old
    forecast (stale copies audit #13, 12 Dec 2026). A club keeps clubs/<id>; its water
    keeps lakes/<lake id>, and a club without an outline lakes/club-<id> (club_places).
    The files gone then reach deleted_files.txt, so the Pi deletes them on R2 too.
    Returns (clubs, lakes) removed; None when nothing was removed because too many would go.
    """
    clubs = list(clubs)
    if not clubs:
        return None
    keep_clubs = {c.id for c in clubs}
    keep_lakes = {c.lake_id for c in clubs} | {f"club-{c.id}" for c in clubs}
    folders = [f for kind in ("clubs", "lakes") if (out / kind).is_dir() for f in sorted((out / kind).iterdir()) if f.is_dir()]
    gone = [f for f in folders if f.name not in (keep_clubs if f.parent.name == "clubs" else keep_lakes)]
    most = max(GONE_PLACES_MAX, len(folders) // 10)
    if len(gone) > most:
        print(f"  gone places: {len(gone)} club or lake folders not in the catalogue, more than {most}: none removed, check the catalogue")
        return None
    for folder in gone:
        shutil.rmtree(folder, ignore_errors=True)
    removed = (sum(f.parent.name == "clubs" for f in gone), sum(f.parent.name == "lakes" for f in gone))
    if gone:
        print(f"  gone places: removed {removed[0]} club and {removed[1]} lake folders ({', '.join(f.parent.name + '/' + f.name for f in gone[:5])}{' …' if len(gone) > 5 else ''})")
    return removed


def record_deleted_files(out: Path, folder: Path | None) -> int | None:
    """Writes which published files are gone since the last run, for the Pi's last copy to R2.

    Every file under `out` is listed (paths relative to it) and kept next to the state
    (site_files.txt.gz, about 15 KB). The paths in the last run's list that are not on disk
    any more go to deleted_files.txt, one per line (an empty file: nothing gone). That
    covers every way a file goes, whichever part of the publisher removed it. The Pi can
    then delete just those on R2 instead of comparing the whole site (decision 0081).
    The file only ever names the gap between two runs: when a run skips its last copy,
    the Pi falls back to a full sync. Returns how many are gone; None when there is
    no state folder, no list from a last run (the first run), or the folder cannot be read.
    """
    if folder is None:
        return None
    try:
        now = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    except OSError as e:
        print(f"deleted files: site folder not read ({e})")
        return None
    kept = folder / SITE_FILES
    listed = folder / DELETED_FILES
    try:
        before = gzip.decompress(kept.read_bytes()).decode("utf-8").splitlines()
    except (OSError, EOFError, gzip.BadGzipFile, UnicodeDecodeError):
        before = None
    gone = None if before is None else sorted(set(before) - set(now))
    try:
        if gone is None:
            listed.unlink(missing_ok=True)  # no list: the Pi does a full sync
        else:
            listed.write_text("".join(f"{path}\n" for path in gone), encoding="utf-8")
        kept.write_bytes(gzip.compress("\n".join(now).encode("utf-8"), compresslevel=6, mtime=0))
    except OSError as e:
        print(f"deleted files: not written ({e})")
        return None
    return None if gone is None else len(gone)


def usage_now() -> tuple[set[str], set[str], bool]:
    """Club and lake ids in use, and whether the usage counter answered.

    Only clubs and lakes people actually load count as used, so entering a
    club's launch point costs nothing until someone uses it. When the
    counter does not answer, the confirmed clubs in data/locations.json stand in.
    """
    counted = usage.used(7) if usage else None
    if counted is None:
        clubs = {c.id for c in locations.load(catalog_paths=()).clubs.values()}
        lakes: set[str] = set()
    else:
        clubs, lakes = set(counted.clubs), set(counted.lakes)
        today = usage.used(1) if NEW_USED_PER_DAY else None
        if today is not None:
            clubs = capped(counted.clubs, today.clubs, NEW_USED_PER_DAY)
            lakes = capped(counted.lakes, today.lakes, NEW_USED_PER_DAY)
    all_clubs = locations.load().clubs
    lakes |= {all_clubs[c].lake_id for c in clubs if c in all_clubs}
    return clubs, lakes, counted is not None


def capped(week: dict[str, int], today: dict[str, int], most: int) -> set[str]:
    """The week's used ids, with at most `most` of those first loaded today.

    An id is new today when all its loads this week came today. Ids used on
    earlier days always stay; of the new ones, the most loaded come first, so
    real clubs win over ids someone requested once each. Off while
    NEW_USED_PER_DAY is 0.
    """
    new = [i for i, n in week.items() if today.get(i, 0) >= n]
    kept = set(week) - set(new)
    new.sort(key=lambda i: (-week[i], i))
    if len(new) > most:
        print(f"  usage: {len(new)} ids first loaded today, only the {most} most loaded count as used")
    return kept | set(new[:most])


def weather_maps(state: State, out: Path, clubs: list[locations.Club], now: datetime) -> None:
    """The weather maps around every club, once per ICON-D2 run."""
    try:
        from rowfrog.sources import (
            icon_d2_maps,  # needs numpy and eccodes (the satellite extra)
        )

        icon_d2_maps.CELLS_DIR = this_run.map_cells
        run = icon_d2_maps.build(out, [(c.launch_point.lat, c.launch_point.lon) for c in clubs], now, state.maps_run)
    except Exception as e:  # the maps must never stop the forecasts
        print(f"  weather maps failed: {type(e).__name__}: {e}")
        return
    if run:
        state.maps_run = run
        print(f"Weather maps from the ICON-D2 run of {run:%Y-%m-%d %H} UTC, {icon_d2_maps.requests_made} DWD requests")
        # The maps are written by icon_d2_maps, not by write(), so they go to PUBLISH_UPLOAD here; before,
        # only the Pi's last full copy sent them (Pi project, 29 Nov 2026: so that copy can go).
        # This run's files first, then the index that names their folder (stale copies audit #6, 12 Dec
        # 2026: in one batch, a phone could read the new index before the files, or the other way round).
        if this_run.uploader is not None:
            for path in sorted((out / "maps" / icon_d2_maps.run_folder(run)).rglob("*")):
                if path.is_file():
                    this_run.uploader.add(path)
            this_run.uploader.send()
            this_run.uploader.add(out / "maps" / "index")
    else:
        print("Weather maps: no newer ICON-D2 run")


# Lakes whose view inputs load side by side. Loading is mostly waiting for answers (the lake's
# DWD warnings, its water reading); one after another, a slow DWD morning made the 9 Dec 2026
# 07:00 lake reload take 877 s for this step. The owner agreed 4 on 6 Dec 2026 (decision 0104) (Pi run study 5:
# 1,996 -> 361 s simulated); LAKE_INPUTS_AT_ONCE=1 loads them one after another, as before.
# Shared loaders (warning areas, lake warnings, stations) still send one request (api.py).
LAKE_INPUTS_AT_ONCE = 4


def lake_inputs_at_once() -> int:
    try:
        return max(1, int(os.environ.get("LAKE_INPUTS_AT_ONCE", LAKE_INPUTS_AT_ONCE)))
    except ValueError:
        return LAKE_INPUTS_AT_ONCE


def lake_view_inputs(lake_ids: list[str]) -> list[tuple]:
    """Each lake's view inputs (api.lake_view_inputs), in the order of `lake_ids`, at most
    lake_inputs_at_once() loading at a time in one event loop. A lake that fails is left out
    with a line saying why; the others go on."""

    async def one(lake_id: str, gate: asyncio.Semaphore):
        async with gate:
            started = time.monotonic()
            try:
                return await api.lake_view_inputs(lake_id)
            except Unavailable as e:
                print(f"  lake view {lake_id}: HTTP {e.status_code} {str(e.detail)[:120]}")
            except Exception as e:
                print(f"  lake view {lake_id}: {type(e).__name__}: {e}")
            finally:
                timing.item("lake view inputs", lake_id, time.monotonic() - started)
            return None

    async def all_lakes():
        gate = asyncio.Semaphore(lake_inputs_at_once())
        return await asyncio.gather(*(one(lake_id, gate) for lake_id in lake_ids))

    if not lake_ids:
        return []
    return [x for x in asyncio.run(all_lakes()) if x is not None]


def lake_views(out: Path, lake_ids: list[str], workers: int | None = None,
               weather_at: dict[str, datetime] | None = None) -> int:
    """Writes the lake views and returns how many. Their weather, water and warnings
    are loaded here first (network, shared caches); the building runs in `workers` processes.
    `weather_at`: when each lake's weather came from Open-Meteo, written as the view's
    "weatherAt" so the app can tell an old forecast in a newly written file."""
    inputs = lake_view_inputs(lake_ids)
    # Pure calculation (about 4 s each on the Raspberry Pi 4, Nov 2026); LAKE_VIEW_WORKERS=1 builds them here.
    workers = workers or helper_plan.count("lake views", len(inputs), 2, "LAKE_VIEW_WORKERS")
    views = LakeViewWrites(out, weather_at or {})
    if workers > 1 and len(inputs) > 1:
        views.in_helpers(inputs, workers)
    for lake_id, *rest in inputs[views.done:]:
        views.keep(lake_id, timing.timed(api.lake_view_json, (lake_id, *rest)))
    return views.written


class LakeViewWrites:
    """Writes each built lake view as it comes, counting them (written, done) and the helpers' CPU."""

    def __init__(self, out: Path, weather_at: dict[str, datetime]) -> None:
        self.out, self.weather_at = out, weather_at
        self.written = self.done = 0
        self.pool_cpus: list[float] = []

    def keep(self, lake_id: str, result, pooled: bool = False) -> None:
        (body, problem), seconds, cpu = result
        timing.item("lake views", lake_id, seconds, cpu)
        if pooled:
            self.pool_cpus.append(cpu)
        self.done += 1
        if problem:
            print(f"  lake view {lake_id}: {problem}")
            return
        if lake_id in self.weather_at:
            body["weatherAt"] = self.weather_at[lake_id].replace(microsecond=0).isoformat()
        write(self.out / "lakes" / lake_id / "view", body)  # one at a time: a view is about 3 MB in memory
        self.written += 1
        this_run.counts.views.append(lake_id)
        if view_is_empty(body):
            this_run.counts.empty_views.append(lake_id)

    def in_helpers(self, inputs: list, workers: int) -> None:
        """Builds the views in `workers` processes; after a failure the caller builds the rest from `done` on."""
        try:
            starts: list[float] = []
            build = functools.partial(helper_plan.in_helper, functools.partial(timing.timed, api.lake_view_json))
            # "spawn": fresh processes that import rowfrog themselves, not copies of this one.
            with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
                for (lake_id, *_), (result, start) in zip(inputs, pool.map(build, inputs), strict=True):
                    self.keep(lake_id, result, pooled=True)
                    if start is not None:
                        starts.append(start)
            helper_plan.measured("lake views", self.pool_cpus, starts)
        except Exception as e:  # a worker died (memory?) or could not start: the rest one after another
            print(f"  lake views on {workers} cores stopped after {self.done} of {len(inputs)}: {type(e).__name__}: {e}")


# The fewest clubs for which club_forecasts starts worker processes. Below it the main thread is
# as fast or faster on 2, 4 and 8 cores (Pi run study 5, 6 Dec 2026: 10 clubs 49 s alone vs 53-59 s
# with 2 helpers; at 40 clubs all within 6 %; decision 0099).
CLUB_POOL_FROM = 40
# Clubs whose inputs load side by side. Most of their time is waiting for answers (PEGELONLINE,
# GeoSphere, BAFU, DWD); on the simulated Pi with the 29 Nov 17:00 run's answer times, 4 cut that
# wait from 47 to 26 s and 8 only to 21 s (decision 0080). On the Pi 8 cut the all-clubs step's median from 72 to
# 56 s (trial 10-20 Dec 2026), so 8 is the default (decision 0132). GKD is capped on its own (GKD_AT_ONCE in sources/gkd.py).
CLUB_INPUTS_AT_ONCE = 8


def club_forecasts(part: list[locations.Club], workers: int | None = None, used: set[str] | None = None):
    """(club, body, problem) for every club of the part, lake by lake. The inputs are loaded
    here, CLUB_INPUTS_AT_ONCE clubs side by side (default 8; 1 = one after another, as before);
    each lake's clubs are then built in one of `workers` processes while the next lake's inputs
    load. CLUB_WORKERS=1 builds them in this process, as before."""
    workers = workers or helper_plan.count("club builds", len(part), CLUB_POOL_FROM, "CLUB_WORKERS")
    builds = ClubBuilds(used)
    lakes: dict[str, list[locations.Club]] = {}
    for club in part:
        lakes.setdefault(club.lake_id, []).append(club)
    load = builds.load
    at_once = club_inputs_at_once()
    if at_once > 1:
        load = _inputs_side_by_side(lakes, builds.results, used, at_once)
    # Starting the workers costs a few seconds of CPU; a handful of clubs is quicker here.
    if workers > 1 and len(lakes) > 1 and len(part) >= CLUB_POOL_FROM:
        builds.in_helpers(lakes, load, workers)
    else:
        for clubs in lakes.values():
            builds.keep(api.club_forecasts_json(load(clubs)))
    return [(c, *builds.results[c.id]) for c in part]


def club_inputs_at_once() -> int:
    try:
        return max(1, int(os.environ.get("CLUB_INPUTS_AT_ONCE", CLUB_INPUTS_AT_ONCE)))
    except ValueError:
        return CLUB_INPUTS_AT_ONCE


class ClubBuilds:
    """One part's club forecasts: the clubs' inputs loaded one after another (load), the built
    forecasts and problems by club id (results), and the helpers' CPU for the helper plan."""

    def __init__(self, used: set[str] | None) -> None:
        self.used = used
        self.results: dict[str, tuple[dict | None, str | None]] = {}
        self.pool_cpus: list[float] = []

    def load(self, clubs: list[locations.Club]) -> list[tuple]:
        task = []
        for club in clubs:
            if club.id not in api.prepared.weather:
                self.results[club.id] = (None, "no forecast loaded")
                continue
            try:
                with call_log.part(None if self.used is None else club.id in self.used), timing.timed_item("club inputs", club.id):
                    inputs, at = asyncio.run(api.club_inputs(club))
                task.append((club.id, inputs, at))
            except Unavailable as e:
                self.results[club.id] = (None, f"HTTP {e.status_code} {str(e.detail)[:120]}")
            except Exception as e:
                self.results[club.id] = (None, f"{type(e).__name__}: {e}")
        return task

    def keep(self, rows, pooled: bool = False) -> None:
        for club_id, body, problem, seconds, cpu in rows:
            self.results[club_id] = (body, problem)
            timing.item("club builds", club_id, seconds, cpu)
            if pooled:
                self.pool_cpus.append(cpu)

    def in_helpers(self, lakes: dict[str, list[locations.Club]], load, workers: int) -> None:
        """Each lake's clubs built in one of `workers` processes while the next lake's inputs load;
        whatever no helper finished is built here."""
        tasks, futures = [], []
        try:
            ctx = multiprocessing.get_context("spawn")
            starts: list[float] = []
            with ProcessPoolExecutor(workers, mp_context=ctx, initializer=lake_view.use_grid_cache,
                                     initargs=(lake_view.GRID_CACHE_DIR,)) as pool:
                for clubs in lakes.values():
                    task = load(clubs)
                    tasks.append(task)
                    futures.append(pool.submit(helper_plan.in_helper, api.club_forecasts_json, task))
                for f in futures:
                    rows, start = f.result()
                    self.keep(rows, pooled=True)
                    if start is not None:
                        starts.append(start)
            helper_plan.measured("club builds", self.pool_cpus, starts)
        except Exception as e:  # a worker died (memory?) or could not start: the rest in this process
            print(f"  club forecasts on {workers} cores stopped: {type(e).__name__}: {e}")
        for n, task in enumerate(tasks):  # whatever no worker finished
            if n >= len(futures) or not futures[n].done() or futures[n].exception():
                self.keep(api.club_forecasts_json(task))
        for clubs in list(lakes.values())[len(tasks):]:  # lakes not loaded before the stop
            self.keep(api.club_forecasts_json(load(clubs)))


def _inputs_side_by_side(lakes: dict, results: dict, used, at_once: int):
    """load() for club_forecasts with `at_once` clubs' inputs loading side by side: one event loop
    in a thread of its own goes through the clubs in order, at most `at_once` at a time; load(clubs)
    waits for that lake's clubs only, so building a lake still overlaps loading the next ones.
    Shared stations, gauges and lakes still send one request (see the shared loaders in api.py)."""
    loading = SideBySideInputs(lakes, results, used, at_once)
    threading.Thread(target=loading.run, name="club-inputs", daemon=True).start()
    return lambda clubs: loading.done[clubs[0].lake_id].result()


class SideBySideInputs:
    """The event loop of _inputs_side_by_side: each lake's loaded inputs land in done[lake_id]."""

    def __init__(self, lakes: dict, results: dict, used, at_once: int) -> None:
        self.lakes, self.results, self.used, self.at_once = lakes, results, used, at_once
        self.done: dict[str, Future] = {lake_id: Future() for lake_id in lakes}

    def run(self) -> None:
        try:
            asyncio.run(self.all_lakes())
        except BaseException as e:
            for f in self.done.values():
                if not f.done():
                    f.set_exception(e)

    async def all_lakes(self) -> None:
        gate = asyncio.Semaphore(self.at_once)
        jobs = {lake_id: [asyncio.ensure_future(self.one(c, gate)) for c in clubs] for lake_id, clubs in self.lakes.items()}
        for lake_id, clubs in self.lakes.items():
            try:
                outs = await asyncio.gather(*jobs[lake_id])
            except BaseException as e:
                self.done[lake_id].set_exception(e)
                continue
            task = []
            for club, (row, problem) in zip(clubs, outs, strict=True):
                if problem is not None:
                    self.results[club.id] = problem
                else:
                    task.append(row)
            self.done[lake_id].set_result(task)

    async def one(self, club, gate):
        async with gate:
            if club.id not in api.prepared.weather:
                return None, (None, "no forecast loaded")
            call_log.set_part(None if self.used is None else club.id in self.used)
            started = time.monotonic()
            try:
                inputs, at = await api.club_inputs(club)
            except Unavailable as e:
                return None, (None, f"HTTP {e.status_code} {str(e.detail)[:120]}")
            except Exception as e:
                return None, (None, f"{type(e).__name__}: {e}")
            finally:
                timing.item("club inputs", club.id, time.monotonic() - started)
            return (club.id, inputs, at), None


def built(forecast) -> tuple[dict | None, str | None]:
    """Runs one of the API's forecast functions directly (no web server or test
    client) and gives its JSON as the API would send it, or what went wrong.
    One broken club or lake must not stop the others."""
    try:
        return plain(asyncio.run(forecast)), None
    except Unavailable as e:
        return None, f"HTTP {e.status_code} {str(e.detail)[:120]}"
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


class Used(NamedTuple):
    """The club ids and lake ids people use."""

    clubs: set[str]
    lakes: set[str]


def parts(clubs, all_lakes, used: Used, state, now):
    """The run's clubs and lakes in the order they are built: (clubs, lake ids) per part.

    In an all-clubs run the clubs and lakes people use come first, so with
    PUBLISH_UPLOAD they are online a minute or two after the run starts instead
    of after every other club; the rest follows. A run of only the used clubs,
    or a run while nobody uses anything, is one part, as before. Each part's lakes
    are the lakes of its clubs, and in the first part also the used lakes; the
    lakes nobody uses whose forecast is due go with the last part.
    """
    used_clubs, used_lakes = used
    due_lakes = {i for i in all_lakes if due_at(state.lakes.get(i, (None,))[0], now, LAKE_OTHER_LOOKS)}

    def lakes_of(part, extra):
        ids = {c.lake_id for c in part} | extra
        return [i for i in all_lakes if i in ids]

    first = [c for c in clubs if c.id in used_clubs]
    rest = [c for c in clubs if c.id not in used_clubs]
    if not first or not rest:
        return [(clubs, lakes_of(clubs, set(used_lakes) | due_lakes))]
    return [(first, lakes_of(first, set(used_lakes))), (rest, lakes_of(rest, due_lakes))]


# A radar block is kept from the last published forecast while its steps still reach
# ahead (outage rule: last good data while it's still valid); the widget shows only the
# steps still ahead, with the radar's time.
RADAR_KEPT_FOR = timedelta(minutes=dwd_radar.AHEAD_MINUTES)


def kept_radar(out: Path, club_ids: list[str], now: datetime) -> dict[str, dict]:
    """The radar blocks of these clubs' published forecasts that are under RADAR_KEPT_FOR old."""
    kept = {}
    for club_id in club_ids:
        block = _read_json(out / "clubs" / club_id / "forecast").get("radar")
        try:
            reference = datetime.fromisoformat(block["reference"])
        except (TypeError, KeyError, ValueError):
            continue
        if reference.tzinfo is not None and now - reference < RADAR_KEPT_FOR:
            kept[club_id] = block
    if kept:
        print(f"  radar: kept the last reading for {len(kept)} clubs ({', '.join(sorted(kept)[:5])})")
    return kept


def radar_started(points: dict[str, tuple[float, float]]) -> Future | None:
    """Starts loading the radar of these clubs (dwd_radar.nowcasts) in a thread of its own and
    gives its future, or None without clubs. Only DWD's answers are waited for, so this runs
    beside the Open-Meteo and warning loads of the same part; the requests stay the same."""
    if not points:
        return None
    pool = ThreadPoolExecutor(1, thread_name_prefix="radar")
    with call_log.part(True):  # radar only for used clubs; a thread takes no context by itself
        context = contextvars.copy_context()
    try:
        return pool.submit(context.run, asyncio.run, dwd_radar.nowcasts(points))
    finally:
        pool.shutdown(wait=False)


def clubs_written() -> None:
    """Called once a part's club forecasts are written (see parts()); PUBLISH_UPLOAD has sent them already."""
    # The club forecasts are online: the sources they came from answered (or not) already,
    # so the Pi's monitor sees it now and not only after the lake views (up to 50 minutes).
    source_status.flush()


def main() -> int:
    # The API's own lines (a station that failed, Open-Meteo unavailable) go to the
    # same stream as the publisher's, line by line, so the journal keeps them in order
    # and with the right time; without this only warnings showed, on stderr.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="  %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore"):  # one line per request otherwise
        logging.getLogger(noisy).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--clubs", choices=["confirmed", "all"], default="confirmed")
    parser.add_argument("--state", type=Path, help="file that keeps forecasts between runs")
    args = parser.parse_args()
    now = datetime.now(UTC)
    # Where the run's time goes (timing.py): files next to the state, or TIMING_DIR.
    timing.start("publish", args.state.parent / "timing" if args.state else None)
    with timing.step("start-up"):
        state = State(args.state)
        # The kind of run the helper history is kept by (decision 0101).
        helper_plan.RUN_KIND = f"{'all' if args.clubs == 'all' else 'used'} clubs · ladder {ladder_mode()}"
        loaded, areas = state.lake_areas
        if loaded and areas:
            api.kept_lake_areas(areas, (now - loaded).total_seconds())
    this_run.file_prints, this_run.file_prints_root = state.file_prints, args.out
    this_run.schema_check = file_schema.Checker(file_schema.load())
    if args.state:
        # Lake grids are kept next to the state and built again only when an outline or the grid code changed.
        lake_view.GRID_CACHE_DIR = args.state.parent / "lake_grids"
        # The weather maps' tile cells too (decision 0124): worked out again when anything they depend on changes.
        this_run.map_cells = args.state.parent / "map_cells"
        # The long-running water temperature log (water_log.py) lives next to the state too.
        this_run.water_log = args.state.parent / "water_log"
    # What this run's own requests say about each outside service (sources_status.json,
    # for the Pi's connection monitor; SOURCES_STATUS, else next to --state). The sources
    # only some clubs need are fetched every 30 minutes for used clubs, else in the
    # all-clubs runs only (every 6 hours; a regular run's 30 minutes stays while it lasts).
    every = {k: source_status.ALL_CLUBS_EVERY for k in source_status.CLUB_DEPENDENT} if args.clubs == "all" else None
    source_status.start("publish", args.state.parent if args.state else None, expect=every)
    # The same requests by category, sent to the usage counter at the end (decision 0069).
    call_log.start("publish", args.state.parent if args.state else None)
    open_meteo.hour_before = open_meteo_last_hour(now)
    place_log.start()
    # The outage rule (outage.py): a source or the network that is down is not waited for.
    # Sources that failed in the last run (sources_status.json) start on trial.
    outage.start(source_status.RECORDER.path if source_status.RECORDER else None)
    if args.state:
        this_run.deferred_pictures = args.state.parent / "copernicus_deferred.json"
    this_run.uploader = start_uploader(args.out)
    result = None
    try:
        result = publish(args, now, state)
        return result
    finally:
        print(run_summary(now, datetime.now(UTC)))
        call_log.run_info("ok" if result == 0 else "error" if result is None else f"exit-{result}",
                          clubs_mode=args.clubs, **run_counts(), **schema_info())
        # Each club's and lake's share of the run's calls, added up per UTC day and sent once a day.
        place_log.finish(call_log.current_rows(), call_log.folder(), datetime.now(UTC))
        if this_run.uploader is not None:
            this_run.uploader.close()
            # In the run's info (Costs page, Job runs): uploads that failed even after retries.
            call_log.run_info(uploads={"sent": this_run.uploader.sent, "batches": this_run.uploader.batches,
                                       "failed": len(dict.fromkeys(this_run.uploader.failed))})
            this_run.uploader = None
        # Files gone since the last run (deleted_files.txt next to the state, decision 0081).
        deleted = record_deleted_files(args.out, args.state.parent if args.state else None)
        if deleted is not None:
            call_log.run_info(deleted_files=deleted)
        source_status.flush()
        call_log.finish()
        if sentinel2.PACER.requests:
            timing.line(sentinel2.PACER.line())
        # Every run, 0 when no picture was asked: a column that comes and goes would start a new
        # numbered month file (timing._matching) at the first run with pictures.
        timing.value("copernicus_units_est", sentinel2.PACER.estimated)
        timing.value("copernicus_units_reported", sentinel2.PACER.reported)
        timing.line(outage.line() or "  outage: rule off")
        helper_plan.to_timing()
        try:
            from rowfrog.sources import icon_d2_maps as maps_parts

            maps_parts.to_timing()
        except ImportError:  # without the satellite extra there are no maps
            pass
        timing.finish(args.clubs)
        outage.stop()


class RunPlan:
    """What the steps of one publish run share: where it writes, when it runs, its state,
    the catalogue and which clubs and lakes people use."""

    def __init__(self, args, now: datetime, state: State, used: tuple[set[str], set[str], bool]) -> None:
        self.out: Path = args.out
        self.now = now
        self.state = state
        self.used_clubs, self.used_lakes, self.with_usage = used
        self.catalog = locations.load()
        self.every = list(self.catalog.clubs.values())
        self.all_lakes = sorted({c.lake_id for c in self.every if outlines.load(c.lake_id)})


class PartTotals:
    """What the parts of one run wrote, added up for the lines after the last part."""

    def __init__(self) -> None:
        self.failed: list[str] = []  # "club: problem" for each club forecast that could not be built
        self.model_count = self.models_written = 0  # forecasts with other weather models: due, written
        self.lake_count = self.views = 0  # lakes in the parts, lake views written
        self.viewed: set[str] = set()  # lakes whose view was already written in an earlier part


def publish(args, now: datetime, state: State) -> int:
    this_run.counts = RunCounts()
    api.run.reset_water_counts()
    with timing.step("start-up"):
        used_clubs, used_lakes, with_usage = usage_now()
    print(f"Used: {len(used_clubs)} clubs, {len(used_lakes)} lakes{'' if with_usage else ' (no usage counter)'}")

    with timing.step("lists and model run"):
        publish_lists(args.out, state, now)
        plan = RunPlan(args, now, state, (used_clubs, used_lakes, with_usage))
        every, all_lakes = plan.every, plan.all_lakes
        clubs = every if args.clubs == "all" else [c for c in every if c.id in used_clubs]
    with timing.step("satellite ice and water"):
        satellite_ice(state, all_lakes, now)
        satellite_water(state, all_lakes, now)
    this_run.ladder = None
    if ladder_on():
        # Decision 0096, phase 2: the club weather from DWD's own runs, loaded before the club weather.
        with timing.step("dwd ladder"):
            this_run.ladder = build_ladder(every, now)
    totals = PartTotals()
    for part, part_lakes in parts(clubs, all_lakes, Used(used_clubs, used_lakes), state, now):
        # A part is loaded, built and (with PUBLISH_UPLOAD) put online before the next one starts.
        publish_part(plan, part, part_lakes, totals)
    print(f"Wrote {totals.models_written} of {totals.model_count} forecasts with other weather models")
    print(f"Wrote {totals.views} of {totals.lake_count} lake views")
    print_written_lines(state, now)
    with timing.step("water logs and state save"):
        log_station_water(state, now)
        station_lake_water(state, now)
        if (areas := api.lake_areas_now()) is not None:
            state.lake_areas = (now - timedelta(seconds=areas[0]), areas[1])
        if api.run.lake_areas_note:  # quiet when the kept copy served: nothing was asked
            print(f"  lake warning areas: {api.run.lake_areas_note}")
        state.save()

    with timing.step("weather maps"):
        weather_maps(state, args.out, every, now)
    with timing.step("water logs and state save"):
        state.save(weather=False)  # the maps change only maps_run
    print(state_line())

    with timing.step("pictures"):
        publish_place_pictures(plan)
    # Last, so the trial never holds back what the app reads (its downloads take minutes on the Pi).
    with timing.step("dwd ladder"):
        dwd_ladder_shadow(state, args.state.parent / "dwd_ladder" if args.state else None, every, used_clubs, now)
    with timing.step("dwd lakes"):
        dwd_lakes_shadow(plan, args.state.parent / "dwd_lakes" if args.state else None)
    report_run_calls()
    for line in totals.failed:
        print("  failed", line)
    # Fail the run only when nothing could be written, so one flaky club does not raise alarms.
    return 1 if clubs and len(totals.failed) == len(clubs) else 0


def publish_lists(out: Path, state: State, now: datetime) -> None:
    """The lake and country lists, then the model run and its list."""
    write(out / "lakes" / "index", plain(api.list_lakes()))
    countries = plain(api.list_countries())
    write(out / "countries" / "index", countries)
    for country in countries:
        write(out / "countries" / country["code"] / "lakes", plain(api.country_lakes(country["code"])))

    check_model_run(state, now)
    write(out / "status" / "model-runs", {"model": "dwd_icon_d2", "runs": state.model_runs})


def publish_part(plan: RunPlan, part: list, part_lakes: list[str], totals: PartTotals) -> None:
    """Loads, builds and writes one part of the run: its clubs' weather and forecasts, then its lake views."""
    state, now, used_clubs, with_usage = plan.state, plan.now, plan.used_clubs, plan.with_usage
    # The radar line on the widget, for the clubs people use: 10 DWD requests a club, loaded
    # while the weather and warnings below load (the run used to wait 8-37 s for it on its own).
    radar_points = {c.id: (c.launch_point.lat, c.launch_point.lon) for c in part if c.id in used_clubs}
    radar_job = radar_started(radar_points)
    with timing.step("club weather"):
        club_weather(state, part, used_clubs, with_usage, now)
    with timing.step("outlooks"):
        club_outlooks(state, part, used_clubs, now)
    with timing.step("other models"):
        model_pairs = model_weather(state, part, now)
    with timing.step("local warnings"):
        local_warnings(state, part, now)
        # The lakes' own warn areas count on their shore clubs' pages too (decision 0130).
        lake_cell_warnings(state, [c.lake_id for c in part], now)
    # Lake weather before the clubs, so a club's light can count the water near its launch point.
    with timing.step("lake weather"):
        ready_lakes = lake_weather(state, part_lakes, plan.used_lakes, now)
    with timing.step("radar wait"):
        waited = time.monotonic()
        radar = radar_job.result() if radar_job else {}
        timing.wait("radar", time.monotonic() - waited)
    if radar_points:
        print(f"Radar for {len(radar)} clubs, {dwd_radar.requests_made} DWD requests so far")
        radar.update(kept_radar(plan.out, [i for i in radar_points if i not in radar], now))
    totals.lake_count += len([i for i in part_lakes if i not in totals.viewed])
    with timing.step("club builds"):
        rows = club_forecasts(part, used=used_clubs)
    with timing.step("club writes and early upload"):
        part_failed = write_club_forecasts(plan, rows, radar)
        print(f"Wrote {len(part) - len(part_failed)} of {len(part)} forecasts to {plan.out}")
        totals.failed += part_failed
        totals.model_count += len(model_pairs)
    with timing.step("other-model builds"):
        for club, model in model_pairs:
            body, problem = built(api.club_forecast_with_model(club.id, model))
            if problem:
                print(f"  {club.id} with {model}: {problem}")
                continue
            if f"{club.id}@{model}" in state.picked_runs:
                body["weatherRun"] = state.picked_runs[f"{club.id}@{model}"]
            write(plan.out / "clubs" / club.id / "models" / model / "forecast", body)
            totals.models_written += 1
    with timing.step("club writes and early upload"):
        clubs_written()
    new_views = [i for i in ready_lakes if i not in totals.viewed]
    with timing.step("lake views"):
        lake_warnings(state, new_views, now)
        lake_cell_warnings(state, new_views, now)
        totals.views += lake_views(plan.out, new_views,
                                   weather_at={i: state.lakes[i][0] for i in new_views if i in state.lakes})
    totals.viewed.update(new_views)


def ladder_runs(point: tuple[float, float]) -> list[dict]:
    """The ladder's model runs behind a launch point's hours, in the order they take over, each with its
    start, when DWD published it (when known) and the hours it gives, counted from the hour the file is
    built in, as in forecastSource (decision 0135). Empty without the ladder at this point."""
    ladder = this_run.ladder
    got = ladder.at.get(point) if ladder is not None else None
    if got is None:
        return []
    spans: dict[str, list[int]] = {}
    for i, label in enumerate(got[1]):
        if label:
            spans.setdefault(label, [i, i])[1] = i
    out = []
    for label, (first, last) in spans.items():
        run, published = ladder.runs.get(label, (None, None))
        if run is None:
            continue
        entry = {"model": label, "started": run.isoformat(), "fromHour": first, "toHour": last + 1}
        if published is not None:
            entry["available"] = published.isoformat()
        out.append(entry)
    return out


def write_club_forecasts(plan: RunPlan, rows, radar: dict) -> list[str]:
    """Writes the built club forecasts with what the run adds to them (radar, model run, when the
    weather came, the refresh block when usage is known); returns the failures."""
    state = plan.state
    failed = []
    for club, body, problem in rows:
        if problem:
            failed.append(f"{club.id}: {problem}")
            continue
        if club.id in radar:
            body["radar"] = radar[club.id]
        if club.id in state.club_runs:
            body["weatherRun"] = {"model": "ICON-D2", **state.club_runs[club.id]}
            runs = ladder_runs((club.launch_point.lat, club.launch_point.lon))
            if runs and state.club_runs[club.id].get("model") == LADDER_MODEL:
                body["weatherRun"]["runs"] = runs
        if club.id in state.clubs:
            # When this weather came from Open-Meteo: the file is written every run, the weather
            # only when a new model run is due, so the app judges "out of date" by this.
            body["weatherAt"] = state.clubs[club.id][0].replace(microsecond=0).isoformat()
        if plan.with_usage:
            body["refresh"] = refresh_block(club.id in plan.used_clubs)
        write(plan.out / "clubs" / club.id / "forecast", body)
        count_club_water(club, body, plan.now, plan.catalog.lakes)
    return failed


def print_written_lines(state: State, now: datetime) -> None:
    """The run log's lines on the lake views and club forecasts written, and on the water readings."""
    counts = this_run.counts
    counts.old_views = [i for i in counts.views if i in state.lakes and now - state.lakes[i][0] > VIEW_WEATHER_OLD]
    print(
        f"  lake views: {len(counts.views)} written, {len(counts.empty_views)} with empty wind or waves"
        f"{' (' + ', '.join(counts.empty_views[:5]) + (' …' if len(counts.empty_views) > 5 else '') + ')' if counts.empty_views else ''},"
        f" {len(counts.old_views)} with weather older than {VIEW_WEATHER_OLD.total_seconds() / 3600:.0f} h"
    )
    print(
        f"  club forecasts: {counts.forecasts} written, {sum(counts.no_water.values())} without water temperature"
        f" ({counts.no_water['no station']} have no station, {counts.no_water['station without reading']} a station without"
        f" a reading), {counts.old_water} with a water reading older than {gkd.MAX_AGE.total_seconds() / 3600:.0f} h"
    )
    for line in water_lines():
        print(" ", line)


def publish_place_pictures(plan: RunPlan) -> None:
    """The ice map and the satellite pictures of lakes, river sections and clubs; then the files of
    clubs and lakes no longer in the catalogue go (in this step: no new timing column)."""
    out, every, all_lakes, now = plan.out, plan.every, plan.all_lakes, plan.now
    used_clubs, used_lakes = plan.used_clubs, plan.used_lakes
    publish_ice_map(out, all_lakes, now.astimezone(LOCAL).date())
    # River sections and clubs without an outline only when used: about 340
    # river clubs would take a third of the free Copernicus requests.
    places = club_places(c for c in every if c.id in used_clubs)
    sections = river_places(locations.load().lakes, all_lakes)
    places.update({i: ring for i, ring in sections.items() if i in used_lakes})
    lakes_only = [i for i in all_lakes if i not in sections]
    areas = club_areas(c for c in every if c.id in used_clubs and c.lake_id in lakes_only)
    publish_pictures(out, lakes_only + sorted(places), used_lakes | set(places), now, PictureAreas(places, areas))
    remove_gone_places(out, every)


def open_meteo_last_hour(now: datetime) -> float:
    """Open-Meteo calls of the runs in the Pi's call log that ended in the last 60 minutes (decision 0128)."""
    entries = call_log.recent_entries(call_log.folder(), now.astimezone(UTC).date(), days=2)
    return limits.calls_since(entries, "open-meteo", now - timedelta(hours=1))


def report_run_calls() -> None:
    """Prints the run's Open-Meteo and Copernicus calls and reports them to the usage counter.
    The Schneeregen values are reported as their own job, so their cost can be read apart (decision 0042)."""
    sleet_calls = round(this_run.counts.sleet_calls, 1)
    calls = round(open_meteo.calls_counted - this_run.counts.sleet_calls, 1)
    copernicus = sentinel2.requests_made + lake_ice_satellite.requests_made
    # Processing units: only Sentinel Hub (sentinel2) spends them; lake_ice_satellite downloads files.
    copernicus_units = round(sentinel2.units_spent, 2)
    print(sleet_line())
    if line := open_meteo.hour_line():
        print(line)
    print(f"Open-Meteo calls: {calls} + {sleet_calls} for Schneeregen, Copernicus requests: {copernicus}, units: {copernicus_units}")
    if usage:
        usage.report_calls("open-meteo", calls, "publish")
        usage.report_calls("open-meteo", sleet_calls, "sleet")
        usage.report_calls("copernicus", copernicus, "publish")
        usage.report_calls("copernicus-units", copernicus_units, "publish")

if __name__ == "__main__":
    sys.exit(main())
