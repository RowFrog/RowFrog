#!/usr/bin/env python3
"""Which requests a run's items waited on: reads one trace file (RW_TIMING=trace).

    python3 scripts/timing_trace_report.py [TRACE.tsv] [--kind "club inputs"] [--top 15]

Without a file it takes the newest trace_publish_*.tsv in ~/data/rowfrog/state/timing/
(TIMING_DIR moves it). Items of the kind are loaded one after another in the main
process (club inputs, lake view inputs), so a request belongs to the item whose time
span holds its start. Prints the sources and paths with the most seconds inside those
items, the slowest items with their requests, and the requests outside any item.
Reads only; standard library only, so it runs with the Pi's system python3.
"""

from __future__ import annotations

import argparse
import bisect
import os
import re
import sys
from collections import defaultdict
from pathlib import Path


def newest_trace() -> Path | None:
    folder = Path(os.environ.get("TIMING_DIR", "~/data/rowfrog/state/timing")).expanduser()
    files = sorted(folder.glob("trace_publish_*.tsv"))
    return files[-1] if files else None


def short(path: str) -> str:
    """A path without ids and numbers, so the same endpoint counts as one."""
    return re.sub(r"\d[\d.,-]*", "N", path)[:70]


def read_trace(path: Path, kind: str) -> tuple[list, list]:
    """The run's requests (start, seconds, source, path, outcome) and its items of this
    kind (start, seconds, id), sorted by start."""
    requests, items = [], []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 6 or not f[3]:
            continue
        if f[0] == "request":
            requests.append((float(f[3]), float(f[4]), f[1], f[2], f[5]))
        elif f[0] == "item" and f[1] == kind:
            items.append((float(f[3]), float(f[4]), f[2]))
    items.sort()
    return requests, items


class Tally:
    """The requests that started inside an item, counted by source, by path, per item and by failed answer."""

    def __init__(self, requests: list, items: list) -> None:
        starts = [s for s, _, _ in items]
        self.by_source = defaultdict(lambda: [0, 0.0])
        self.by_path = defaultdict(lambda: [0, 0.0])
        self.per_item = defaultdict(list)
        self.outcomes = defaultdict(int)
        self.inside = 0
        for start, seconds, source, rpath, outcome in requests:
            i = bisect.bisect_right(starts, start) - 1
            if i < 0 or start > items[i][0] + items[i][1]:
                continue
            self.inside += 1
            self.by_source[source][0] += 1
            self.by_source[source][1] += seconds
            self.by_path[(source, short(rpath))][0] += 1
            self.by_path[(source, short(rpath))][1] += seconds
            self.per_item[items[i][2]].append((seconds, source, rpath, outcome))
            if outcome != "ok":
                self.outcomes[(source, outcome)] += 1


def print_report(tally: Tally, items: list, top: int) -> None:
    print(f"{tally.inside} requests inside these items")
    print("\nseconds by source (requests side by side can add up to more than the items' time):")
    for source, (n, s) in sorted(tally.by_source.items(), key=lambda kv: -kv[1][1]):
        print(f"  {source:<14} {n:5d} req {s:8.1f} s")
    print(f"\ntop {top} paths:")
    for (source, p), (n, s) in sorted(tally.by_path.items(), key=lambda kv: -kv[1][1])[:top]:
        print(f"  {s:7.1f} s {n:5d}x {source} {p}")
    if tally.outcomes:
        print("\nfailed answers:")
        for (source, outcome), n in sorted(tally.outcomes.items(), key=lambda kv: -kv[1]):
            print(f"  {source} {outcome}: {n}")
    print(f"\nslowest {top} items with their slowest requests:")
    for _start, seconds, item_id in sorted(items, key=lambda it: -it[1])[:top]:
        reqs = sorted(tally.per_item[item_id], reverse=True)[:3]
        text = ", ".join(f"{source} {s:.1f} s {outcome} {short(p)}" for s, source, p, outcome in reqs) or "no requests"
        print(f"  {item_id} {seconds:.1f} s: {text}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("trace", nargs="?", type=Path)
    ap.add_argument("--kind", default="club inputs")
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args(argv)
    path = args.trace or newest_trace()
    if path is None or not path.exists():
        print("no trace file found (RW_TIMING=trace writes one per run)")
        return 1
    requests, items = read_trace(path, args.kind)
    total = sum(d for _, d, _ in items)
    print(f"{path.name}: {len(items)} items '{args.kind}' in {total:.1f} s, {len(requests)} requests in the run")
    print_report(Tally(requests, items), items, args.top)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
