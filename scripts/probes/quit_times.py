"""Test-only probe: how long each app quit takes in the tap tests.

For every "Terminate com.rowfrog.RowFrog:<pid>" step in the xcodebuild log, finds in the
simulator log when that pid's connection dropped, when launchd reported it gone and when
testmanagerd saw it "not running", and prints the delays as a Markdown table.

Usage: quit_times.py ui-tests.log app-log.txt [load.txt [machine start, epoch s]]
load.txt: lines "HH:MM:SS <vm.loadavg>" sampled during the run; the last sample before each quit is shown.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta

STAMP = "%Y-%m-%d %H:%M:%S.%f"
START = re.compile(r"Start Test at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)")
CASE = re.compile(r"Test Case '-\[\S+ (\w+)\]' started")
TERM = re.compile(r"t =\s+([\d.]+)s\s+Terminate com\.rowfrog\.RowFrog:(\d+)")
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)")


def terminations(xcode_log: str) -> list[tuple[str, int, datetime]]:
    found, test, start = [], "?", None
    for line in xcode_log.splitlines():
        if m := CASE.search(line):
            test = m.group(1)
        elif m := START.search(line):
            start = datetime.strptime(m.group(1), STAMP)
        elif (m := TERM.search(line)) and start:
            found.append((test, int(m.group(2)), start + timedelta(seconds=float(m.group(1)))))
    return found


def first(sim_log: list[str], pid: int, marker: str, after: datetime) -> datetime | None:
    for line in sim_log:
        if re.search(rf"[:\s]{pid}\b", line) and marker in line and (m := LINE.match(line)):
            at = datetime.strptime(m.group(1), STAMP)
            if at >= after - timedelta(seconds=1):
                return at
    return None


def since(booted: str | None, t0: datetime) -> str:
    """Minutes from the machine's start (epoch seconds, UTC) to t0 (the logs' local time, UTC on CI)."""
    if not booted:
        return "?"
    return f"{(t0 - datetime.utcfromtimestamp(int(booted))).total_seconds() / 60:.0f}"


def load_at(samples: list[str], t0: datetime) -> str:
    shown = ""
    for line in samples:
        if line[:8] <= f"{t0:%H:%M:%S}":
            shown = line[9:].strip("{} ")
    return shown or "?"


def main(xcode_path: str, sim_path: str, load_path: str | None = None, booted: str | None = None) -> None:
    with open(xcode_path, errors="replace") as f:
        xcode_log = f.read()
    with open(sim_path, errors="replace") as f:
        sim_log = f.read().splitlines()
    samples = []
    if load_path:
        with open(load_path, errors="replace") as f:
            samples = f.read().splitlines()
    print("| Test | pid | Terminate at | connection gone s | launchd gone s | test runner sees it s | load (1, 5, 15 min) | min since machine start |")
    print("|---|---|---|---|---|---|---|---|")
    for test, pid, t0 in terminations(xcode_log):
        cells = []
        for marker in ("XPC connection invalidated", "termination reported by launchd", "state: not running"):
            at = first(sim_log, pid, marker, t0)
            cells.append(f"{(at - t0).total_seconds():.2f}" if at else "not seen")
        print(f"| {test} | {pid} | {t0:%H:%M:%S.%f}"[:-3] + f" | {' | '.join(cells)} | {load_at(samples, t0)} | {since(booted, t0)} |")


if __name__ == "__main__":
    main(*sys.argv[1:5])
