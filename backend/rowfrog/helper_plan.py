"""How many helper processes a pool of work starts: the fixed table or by the work expected (decision 0101).

Three pools: "club builds", "lake views" and "map steps". Below a pool's floor (40 clubs, 2 lakes,
10 map steps; decision 0099) the work always runs in the publishing process.

RW_HELPERS picks the rule:

- fixed (default): one helper per core, none on 2 cores or fewer (cores.helpers(), decision 0099);
- dynamic: helpers = expected work ÷ the start cost of one helper, at most cores.helpers(). The
  expected work is the items × the median CPU seconds of one item in the last RUNS_KEPT runs of the
  same kind (pool, all or used clubs, DWD ladder on or off). The start cost is the median of the
  last RUNS_KEPT measured ones: the CPU seconds a helper used before its first item (start-up,
  imports), as each helper measures itself (in_helper). With no history yet, the fixed table;
- alternate: dynamic on even days of the month, fixed on odd ones (the Pi's two-week trial).

CLUB_WORKERS, LAKE_VIEW_WORKERS and MAP_WORKERS still win over both rules.

Every run's choice goes to the journal (helpers: line) and to the timing CSV (helpers_dynamic,
<pool>_helpers and <pool>_helpers_other: what the other rule would have used), so the two rules
can be compared on the same machine.
"""

from __future__ import annotations

import os
import statistics
import time
from dataclasses import dataclass
from datetime import date

from . import cores

POOLS = ("club builds", "lake views", "map steps")
UNITS = {"club builds": "clubs", "lake views": "lakes", "map steps": "steps"}
RUNS_KEPT = 10

# Kept in the publisher's state between runs: {"items": {kind: [median CPU s per item, ...]},
# "start": {pool: [start CPU s per helper, ...]}}, newest last.
HISTORY: dict[str, dict[str, list[float]]] = {"items": {}, "start": {}}
# What this run is, for the kind: "all clubs" or "used clubs", and "ladder on" or "ladder off".
RUN_KIND = ""
# This run's choices, by pool (the one with the most items when a pool runs more than once).
CHOSEN: dict[str, "Choice"] = {}


@dataclass
class Choice:
    pool: str
    items: int
    mode: str
    count: int
    other: int
    reason: str


def mode(today: date | None = None) -> str:
    value = os.environ.get("RW_HELPERS", "fixed").strip().lower()
    if value == "alternate":
        return "dynamic" if (today or date.today()).day % 2 == 0 else "fixed"
    return value if value in ("fixed", "dynamic") else "fixed"


def kind(pool: str) -> str:
    return f"{pool} · {RUN_KIND}" if RUN_KIND else pool


def _fixed(pool: str, items: int, floor: int) -> tuple[int, str]:
    if items < floor:
        return 1, f"below {floor} {UNITS[pool]}"
    n = cores.helpers()
    return n, "2 cores or fewer" if n == 1 else f"{n} cores"


def _dynamic(pool: str, items: int, floor: int) -> tuple[int, str]:
    if items < floor or cores.helpers() == 1:
        return _fixed(pool, items, floor)
    per_item = HISTORY["items"].get(kind(pool))
    start = HISTORY["start"].get(pool)
    if not per_item or not start:
        n, _ = _fixed(pool, items, floor)
        return n, "no history yet, fixed table"
    work = items * statistics.median(per_item)
    cost = max(statistics.median(start), 0.01)
    n = min(cores.helpers(), int(work // cost))
    return (n if n >= 2 else 1), f"{work:.1f} s work ÷ {cost:.1f} s start"


def count(pool: str, items: int, floor: int, setting: str | None = None) -> int:
    """The helpers for `items` of `pool`: 1 means none (the work runs here). `setting`: the pool's
    own environment variable (CLUB_WORKERS, ...), which wins when it holds a number."""
    m = mode()
    rules = {"fixed": _fixed, "dynamic": _dynamic}
    n, reason = rules[m](pool, items, floor)
    other, _ = rules["dynamic" if m == "fixed" else "fixed"](pool, items, floor)
    if setting:
        try:
            n, reason = max(1, int(os.environ[setting])), f"{setting} set"
            if items < floor:
                n, reason = 1, f"below {floor} {UNITS[pool]}"
        except (KeyError, ValueError):
            pass
    if pool not in CHOSEN or items >= CHOSEN[pool].items:
        CHOSEN[pool] = Choice(pool, items, m, n, other, reason)
    if items >= floor:
        print(f"  helpers: {pool} {n} {m}, {'fixed' if m == 'dynamic' else 'dynamic'} {other} ({reason})")
    return n


_started_reported = False


def in_helper(fn, arg):
    """fn(arg) in a helper process, with the CPU seconds the helper used before its first item
    (its start cost; None for its later items): (result, start CPU or None). Not the publishing
    process's own CPU: run it in helpers only."""
    global _started_reported
    start = None
    if not _started_reported:
        _started_reported = True
        start = time.process_time()
    return fn(arg), start


def measured(pool: str, item_cpus: list[float], starts: list[float]) -> None:
    """Keeps what a pool's helpers measured: the median CPU of one item and of one helper's start.
    Only runs with helpers count: in the publishing process an item's CPU would include the
    other threads' (uploads, inputs loading)."""
    if item_cpus:
        _keep(HISTORY["items"], kind(pool), statistics.median(item_cpus))
    if starts:
        _keep(HISTORY["start"], pool, statistics.median(starts))


def _keep(table: dict[str, list[float]], key: str, value: float) -> None:
    rows = table.setdefault(key, [])
    rows.append(round(value, 3))
    del rows[:-RUNS_KEPT]


def load(saved: object) -> None:
    """The history from the state (an old or missing one: none)."""
    global HISTORY
    ok = isinstance(saved, dict) and all(isinstance(saved.get(k), dict) for k in ("items", "start"))
    HISTORY = {"items": dict(saved["items"]), "start": dict(saved["start"])} if ok else {"items": {}, "start": {}}


def to_timing() -> None:
    """This run's choices as timing CSV columns; 0 for a pool that did not run (same columns every run)."""
    from . import timing

    timing.value("helpers_dynamic", 1 if mode() == "dynamic" else 0)
    for pool in POOLS:
        col = pool.replace(" ", "_")
        choice = CHOSEN.get(pool)
        timing.value(f"{col}_helpers", choice.count if choice else 0)
        timing.value(f"{col}_helpers_other", choice.other if choice else 0)
