"""Raw model values for computing visibility ourselves, kept for a test (decision 0107).

DWD removed its visibility (VIS) from all ICON open data after 30 Nov 2026 (decision 0106), but
everything its own method used is still published: cloud water, ice, rain, snow and graupel in
the lowest 3 model layers (DWD notice of 23 Apr 2024: beta = a * C**b per hydrometeor, VIS =
-ln(0.02) / beta; humidity part revised 18 Feb 2026; ICON's open source code has the
coefficients). NOAA's RAP/HRRR and simple fog rules use the same fields plus low cloud and dew point.

DWD keeps its files for about a day, so nothing can be tested afterwards unless it is kept.
Here, for the ICON-D2-RUC (0-27 h) and ICON-D2 (27-48 h) runs at 00, 03, ... 21 UTC that the
ladder serves, the publisher downloads the fields below (through the run store, cut to our cells) and
writes their values at the test points to a monthly file:

    <state>/fog_inputs/inputs_YYYY-MM.jsonl.gz   one JSON line per model run

    {"model", "run", "steps": [...], "points": [ids], "fields": {name: [[value per point] per step]}}

The test points are DWD stations with hourly visibility readings (the climate data centre's
hourly visibility set), to score against, and a few lakes. The app is not changed: what it shows
stays the blend of decision 0106. On 29 Dec 2026 the methods are scored against the stations.

RW_FOG_INPUTS=off stops it. RW_FOG_INPUTS_DIR sets the folder (default next to the run store).
RW_FOG_INPUTS_BUDGET_S limits the download seconds per publish run (default 120).

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import gzip
import json
import math
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from . import dwd_ladder, dwd_store

# ICON-D2 and ICON-D2-RUC have 65 layers; 65 is the one at the ground. ICON's own visibility
# (compute_field_visibility in src/atm_phy_nwp/mo_opt_nwp_diagnostics.f90, top_lev = 3) takes
# each hydrometeor's largest value in the lowest 3 layers, so those are kept for all five.
LAYERS = (63, 64, 65)
HYDROMETEORS = ("QC", "QI", "QR", "QS", "QG")  # cloud water, cloud ice, rain, snow, graupel; kg/kg


def layer(name: str, level: int) -> str:
    return f"{name}/lvt1/150/lv1/{level}"


# Fetched for this test only (the ladder never waits for them). File sizes, ICON-D2-RUC layer 65,
# DWD's file list of 12 Dec 2026: QC 131 kB, QI 138, QR 334, QS 147, QG 144, CLC 290, PS 669, TD_2M 732.
FIELDS = tuple(layer(h, level) for h in HYDROMETEORS for level in LAYERS) + (
    layer("CLC", 65),  # cloud cover in the lowest layer, % (fog as cloud at the ground)
    "PS",  # surface pressure, Pa (air density)
    "TD_2M",  # dew point, K
)
# Kept by the ladder anyway; logged with the fields above so each line is complete.
LADDER_FIELDS = ("T_2M", "RELHUM_2M", "U_10M", "V_10M", "CLCL")
MODELS = ("icon-d2-ruc", "icon-d2")
# ICON-D2-RUC runs every hour; every third run is plenty for the test and keeps the downloads
# near ICON-D2's (which runs every 3 hours anyway).
EVERY_HOURS = {"icon-d2-ruc": 3, "icon-d2": 3}

# DWD stations with hourly visibility (CDC hourly/visibility, station list of 12 Dec 2026):
# southern Bavaria and the foothills, lake and river stations; the first 7 were in the station
# check of 12 Dec 2026 (decision 0106).
STATIONS = (
    ("01262", "München-Flughafen", 48.3477, 11.8134),
    ("03379", "München-Stadt", 48.1632, 11.5429),
    ("02290", "Hohenpeißenberg", 47.8009, 11.0108),
    ("00232", "Augsburg", 48.4253, 10.9417),
    ("03730", "Oberstdorf", 47.3984, 10.2759),
    ("05404", "Weihenstephan-Dürnast", 48.4024, 11.6946),
    ("04104", "Regensburg", 49.0425, 12.1019),
    ("00125", "Altenstadt", 47.8342, 10.8667),
    ("00856", "Chieming", 47.8843, 12.5404),
    ("01550", "Garmisch-Partenkirchen", 47.4830, 11.0621),
    ("02559", "Kempten", 47.7233, 10.3348),
    ("02905", "Lechfeld", 48.1849, 10.8507),
    ("03366", "Mühldorf", 48.2790, 12.5024),
    ("07403", "Leutkirch-Herlazhofen", 47.7955, 10.0325),
    ("19912", "Bichl", 47.7147, 11.4166),
    ("02712", "Konstanz", 47.6952, 9.1307),
    ("02410", "Ingolstadt-Manching", 48.7111, 11.5363),
    ("03668", "Nürnberg", 49.5030, 11.0549),
    ("04911", "Straubing", 48.8275, 12.5597),
    ("05856", "Fürstenzell", 48.5451, 13.3532),
)
# Lake middles (approximate, read off the map), for a later look at water against land.
LAKES = (
    ("lake:starnberger-see", "Starnberger See", 47.90, 11.31),
    ("lake:ammersee", "Ammersee", 48.00, 11.12),
    ("lake:chiemsee", "Chiemsee", 47.87, 12.43),
    ("lake:tegernsee", "Tegernsee", 47.72, 11.76),
    ("lake:staffelsee", "Staffelsee", 47.69, 11.17),
)
POINTS = STATIONS + LAKES
# A logged run is remembered this long, so it is written once.
REMEMBER = timedelta(days=3)


def on() -> bool:
    return os.environ.get("RW_FOG_INPUTS", "on") != "off"


def budget_s() -> float:
    return float(os.environ.get("RW_FOG_INPUTS_BUDGET_S") or 120)


def folder() -> Path:
    return Path(os.environ.get("RW_FOG_INPUTS_DIR") or dwd_store.root().parent / "fog_inputs")


def _cells(store, model: str) -> np.ndarray:
    lats = np.array([p[2] for p in POINTS])
    lons = np.array([p[3] for p in POINTS])
    return store.cells(model, lats, lons)


def register(store) -> None:
    """Tells the store to keep the test points' cells too (before anything is downloaded)."""
    for model in MODELS:
        store.want(model, _cells(store, model))


def _served(store, model: str) -> datetime | None:
    """The run the ladder serves, if it is one the test keeps (EVERY_HOURS): only that one gets the
    fields, so the store's pruning, which deletes runs older than the newest complete one, never
    touches a run the ladder still uses."""
    m = dwd_ladder.BY_NAME[model]
    run = store.newest_complete(model, list(m.variables), dwd_ladder.steps(m))
    if run is None or run.hour % EVERY_HOURS[model]:
        return None
    return run


def refresh(store, client, budget: float | None = None) -> list[str]:
    """Downloads the fields of each served run that are still missing. A line per model."""
    import time

    budget = budget_s() if budget is None else budget
    started = time.monotonic()
    lines = []
    for model in MODELS:
        run = _served(store, model)
        if run is None:
            lines.append(f"{model}: no run to keep now")
            continue
        left = budget - (time.monotonic() - started)
        if left <= 0:
            lines.append(f"{model}: not looked at (time budget used)")
            continue
        stats = store.fill(dwd_store.Files(model, run, list(FIELDS), dwd_ladder.steps(dwd_ladder.BY_NAME[model])), client, budget_s=left)
        detail = stats.line() if hasattr(stats, "line") else str(stats)
        lines.append(f"{model} {run:%d %H} UTC: {detail}")
    return lines


def _plain(x) -> float | None:
    """Three significant digits (the mixing ratios are around 1e-4), None for nan."""
    x = float(x)
    if math.isnan(x):
        return None
    return float(f"{x:.3g}")


def _key(name: str) -> str:
    """QC/lvt1/150/lv1/63 -> QC_63; names without a layer stay."""
    parts = name.split("/")
    return f"{parts[0]}_{parts[-1]}" if len(parts) > 1 else name


def _logged_file() -> Path:
    return folder() / "logged.json"


def _read_logged(now: datetime) -> dict[str, str]:
    try:
        seen = json.loads(_logged_file().read_text())
    except (OSError, ValueError):
        return {}
    cut = now - REMEMBER
    return {k: v for k, v in seen.items() if datetime.fromisoformat(v) >= cut}


def row(store, model: str, run: datetime) -> dict | None:
    """The run's values at the test points; None while any of FIELDS is missing (step 0 aside:
    ICON-D2-RUC leaves some values out at the start, and step 0 is never a forecast hour here)."""
    m = dwd_ladder.BY_NAME[model]
    steps = [s for s in dwd_ladder.steps(m) if s > 0]
    if store.missing(model, run, list(FIELDS), steps):
        return None  # checked first: the store's get would download a missing file
    cells = _cells(store, model)
    fields: dict[str, list] = {}
    for name in FIELDS + LADDER_FIELDS:
        per_step = []
        for step in steps:
            values = store.get(dwd_store.File(model, run, name, step), cells)
            if values is None:
                per_step.append([None] * len(POINTS))
                continue
            per_step.append([_plain(v) for v in values])
        fields[_key(name)] = per_step
    return {
        "model": model,
        "run": run.isoformat(),
        "steps": steps,
        "points": [p[0] for p in POINTS],
        "fields": fields,
    }


def log(store, now: datetime) -> list[str]:
    """Writes each served run once, when its fields are all there. A line per model written."""
    out_dir = folder()
    seen = _read_logged(now)
    lines = []
    for model in MODELS:
        run = _served(store, model)
        if run is None:
            continue
        key = f"{model} {run:%Y-%m-%dT%H}"
        if key in seen:
            continue
        got = row(store, model, run)
        if got is None:
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        # Appending gzip members gives one valid file (gzip.open reads them as one stream).
        with gzip.open(out_dir / f"inputs_{run:%Y-%m}.jsonl.gz", "at") as f:
            f.write(json.dumps(got, separators=(",", ":")) + "\n")
        seen[key] = now.astimezone(UTC).isoformat()
        lines.append(f"{model} {run:%d %H} UTC written")
    if lines:
        tmp = _logged_file().with_suffix(".tmp")
        tmp.write_text(json.dumps(seen))
        os.replace(tmp, _logged_file())
    return lines
