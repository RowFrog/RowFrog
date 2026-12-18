#!/usr/bin/env python3
"""Weekly watch for changes at the weather sources that nobody announces in a feed.

From 30 Nov to 2 Dec 2026 no fresh forecasts loaded: Open-Meteo moved its DWD
models to the native ICON grids, the old meta.json for dwd_icon_d2 stopped
updating and then redirected, and visibility went missing from ICON-D2. The
only notice was a paragraph on Open-Meteo's DWD docs page and a DWD news page.
This script looks for that kind of change once a week:

1. Model runs: meta.json of each model we use answers without a redirect, and
   its newest run arrived recently (metadata calls are free at Open-Meteo).
2. Variables: one forecast request per DWD model at MRC 1880's launch point
   with the variables the forecast runs ask for; a variable that comes back
   empty is named (about 1.4 calls each, about 6 calls a week in all).
3. Pages: the text of Open-Meteo's DWD docs page and DWD's open-data news.
4. Releases: new entries in Open-Meteo's GitHub releases feed.

Usage (from the repository root, after `pip install -e backend`):
    python3 scripts/source_watch.py STATE_IN REPORT.md STATE_OUT

STATE_IN is the text of the "Source changes" issue (empty or missing on the
first run); the state rides in it as a hidden comment. Writes the report to
REPORT.md and the new issue text, with the state, to STATE_OUT. Exits with 2
when something is new since the last run, else 0.
"""

from __future__ import annotations

import atexit
import hashlib
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx

from rowfrog import call_log, model_check, source_status
from rowfrog.sources import open_meteo

META_URL = "https://api.open-meteo.com/data/{model}/static/meta.json"
FORECAST_URL = open_meteo.BASE_URL
RELEASES_URL = "https://github.com/open-meteo/open-meteo/releases.atom"
# The pages whose text is watched, and the heading of the part shown when it changes.
PAGES = {
    "Open-Meteo DWD docs": ("https://open-meteo.com/en/docs/dwd-api", "Data Sources"),
    "DWD open-data news": ("https://www.dwd.de/DE/leistungen/opendata/neuigkeiten/opendata_september2026_1.html", None),
}
# Links on the DWD page that lead to its news items: a new one is a new notice.
NEWS_LINK = re.compile(r"/opendata/neuigkeiten/[^\"'#?]+\.html")
# Words in a release that touch what we use.
KEYWORDS = re.compile(r"\b(icon|dwd|meta\.json|native|visibility|seamless|metadata)", re.I)
# MRC 1880's launch point (data/locations.json).
POINT = (47.99667, 11.34745)
# The forecast runs use icon_seamless: ICON-D2, then ICON-EU, then ICON global.
SEAMLESS = ["icon_d2", "icon_eu", "icon_global"]
# Open-Meteo's forecast model id -> its meta.json name, where they differ.
META_NAME = {"icon_d2": "dwd_icon_d2", "icon_eu": "dwd_icon_eu", "icon_global": "dwd_icon"}
# A run counts as late when it arrived longer ago than twice the model's update interval plus this.
LATE_SLACK_HOURS = 2
# A variable counts as missing when more than this share of the 48 hours is empty.
EMPTY_SHARE = 0.5
STATE_START, STATE_END = "<!-- source-watch-state", "-->"


def meta_models() -> list[str]:
    """meta.json names of every model the forecast runs and the model check use."""
    ids = SEAMLESS + [m for ms in model_check.MODELS.values() for m in ms if m != model_check.REFERENCE]
    return sorted({META_NAME.get(m, m) for m in ids})


@dataclass
class Report:
    first: bool = False  # the first run: everything found is the baseline
    new: list[str] = field(default_factory=list)  # changes since the last run
    still: list[str] = field(default_factory=list)  # problems already reported
    lines: list[str] = field(default_factory=list)  # the full report

    def flag(self, text: str, known: bool) -> None:
        (self.still if known or self.first else self.new).append(text)


def read_state(text: str) -> dict:
    start = text.find(STATE_START)
    if start < 0:
        return {}
    end = text.find(STATE_END, start)
    try:
        return json.loads(text[start + len(STATE_START):end])
    except ValueError:
        return {}


def page_text(body: str) -> list[str]:
    """The visible lines of an HTML page, without scripts and styles."""
    body = re.sub(r"(?is)<(script|style|svg|noscript)[^>]*>.*?</\1>", "", body)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", body))
    return [line for line in (" ".join(l.split()) for l in text.split("\n")) if line]


def section(lines: list[str], heading: str | None, length: int = 40) -> list[str]:
    if heading is None or heading not in lines:
        return []
    start = lines.index(heading)
    return lines[start:start + length]


def check_meta(model: str, meta: httpx.Response | None, error: str | None, now: datetime,
               old: dict, report: Report, moved_to: str | None = None) -> dict:
    """One model's meta.json: answered, newest run on time, and whether it redirects
    (`moved_to`; `meta` is then the answer at the new address). Returns its state."""
    state = _meta_state(meta, error, now)
    if moved_to:
        state["moved"] = moved_to
    before = old.get(model, {})
    if moved_to and before.get("moved") != moved_to:
        report.flag(f"meta.json of `{model}` redirects to {moved_to}", False)
    if "problem" in state:
        report.flag(f"meta.json of `{model}`: {state['problem']}", "problem" in before)
    elif "problem" in before:
        report.new.append(f"meta.json of `{model}` is back to normal (was: {before['problem']})")
    shown = state.get("problem") or f"run arrived {state['arrived_hours']} h ago, every {state['interval_hours']} h"
    report.lines.append(f"| `{model}` | {shown}{f' (moved to {moved_to})' if moved_to else ''} |")
    return state


def _meta_state(meta: httpx.Response | None, error: str | None, now: datetime) -> dict:
    if meta is None:
        state = {"problem": f"no answer ({error})"}
    elif meta.status_code != 200:
        state = {"problem": f"HTTP {meta.status_code}"}
    else:
        try:
            d = meta.json()
            arrived = (now.timestamp() - int(d["last_run_availability_time"])) / 3600
            interval = int(d.get("update_interval_seconds") or 3600) / 3600
        except (ValueError, KeyError, TypeError) as e:
            state = {"problem": f"unreadable ({e!r})"}
        else:
            state = {"arrived_hours": round(arrived, 1), "interval_hours": round(interval, 1)}
            if arrived > 2 * interval + LATE_SLACK_HOURS:
                state["problem"] = f"newest run arrived {arrived:.0f} h ago (runs every {interval:.0f} h)"
    return state


def check_variables(model: str, data: dict | None, error: str | None, old: dict, report: Report) -> dict:
    """Which asked-for variables came back empty for most of the 48 hours. Returns {variable: empty share}."""
    if data is None:
        report.lines.append(f"| {model} | no answer ({error}) |")
        return old.get(model, {})
    hourly = data.get("hourly") or {}
    shares = {}
    for name, values in hourly.items():
        if name == "time" or not isinstance(values, list) or not values:
            continue
        shares[name] = round(sum(v is None for v in values) / len(values), 2)
    missing = sorted(n for n, s in shares.items() if s > EMPTY_SHARE)
    before = {n for n, s in old.get(model, {}).items() if s > EMPTY_SHARE}
    for name in missing:
        report.flag(f"`{name}` is empty from `{model}`", name in before)
    for name in sorted(before - set(missing)):
        if name in shares:
            report.new.append(f"`{name}` from `{model}` has values again")
    report.lines.append(f"| {model} | {', '.join(missing) or 'all there'} |")
    return shares


def check_page(name: str, body: str | None, error: str | None, heading: str | None,
               old: dict, report: Report) -> dict:
    if body is None:
        report.lines.append(f"- {name}: no answer ({error})")
        return old.get(name, {})
    lines = page_text(body)
    state = {"hash": hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16],
             "section": section(lines, heading),
             "links": sorted(set(NEWS_LINK.findall(body)))}
    before = old.get(name)
    if before is None:
        report.lines.append(f"- {name}: first look, {len(lines)} lines, {len(state['links'])} news links")
        return state
    if before.get("hash") == state["hash"]:
        report.lines.append(f"- {name}: unchanged")
        return state
    report.lines.append(f"- {name}: CHANGED")
    report.new.append(f"{name} changed: {PAGES[name][0]}")
    added = [l for l in state["section"] if l not in before.get("section", [])]
    if added:
        report.lines.append(f"  New lines under \"{heading}\":")
        report.lines += [f"  > {l}" for l in added]
    for link in sorted(set(state["links"]) - set(before.get("links", []))):
        report.new.append(f"New DWD news link: https://www.dwd.de{link}")
    return state


def check_releases(feed: str | None, error: str | None, old: list[str], report: Report) -> list[str]:
    if feed is None:
        report.lines.append(f"- Open-Meteo releases: no answer ({error})")
        return old
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries = []
    for e in ET.fromstring(feed).findall("a:entry", ns):
        entries.append(((e.findtext("a:id", "", ns)), e.findtext("a:title", "", ns),
                        e.findtext("a:content", "", ns), e.findtext("a:updated", "", ns)))
    seen = set(old)
    for id_, title, content, updated in entries:
        if old and id_ not in seen:
            hits = sorted({m.group(1).lower() for m in KEYWORDS.finditer(html.unescape(content or ""))})
            report.new.append(f"Open-Meteo release {title} ({updated[:10]})"
                              + (f", mentions {', '.join(hits)}" if hits else ""))
    newest = entries[0] if entries else None
    report.lines.append(f"- Open-Meteo releases: newest {newest[1]} ({newest[3][:10]})" if newest
                        else "- Open-Meteo releases: none in the feed")
    return [e[0] for e in entries] or old


def get(client: httpx.Client, url: str, **kw) -> tuple[httpx.Response | None, str | None]:
    try:
        return client.get(url, timeout=30, **kw), None
    except httpx.HTTPError as e:
        return None, type(e).__name__


def run(client: httpx.Client, old: dict, now: datetime) -> tuple[Report, dict]:
    report, state = Report(first=not old), {}
    report.lines += ["## Model runs (meta.json)", "", "| Model | |", "|---|---|"]
    state["meta"] = {}
    for model in meta_models():
        resp, error = get(client, META_URL.format(model=model), follow_redirects=False)
        moved_to = None
        if resp is not None and resp.is_redirect:
            moved_to = resp.headers.get("location", "?")
            resp, error = get(client, META_URL.format(model=model), follow_redirects=True)
        state["meta"][model] = check_meta(model, resp, error, now, old.get("meta", {}), report, moved_to)

    report.lines += ["", "## Variables at MRC 1880, next 48 hours", "", "| Model | Empty |", "|---|---|"]
    state["variables"] = {}
    for model in ["icon_seamless"] + SEAMLESS:
        params = open_meteo.request_params(*POINT, hours=48, models=model)
        resp, error = get(client, FORECAST_URL, params=params, follow_redirects=True)
        data = None
        if resp is not None and resp.status_code == 200:
            data = resp.json()
        elif resp is not None:
            error = f"HTTP {resp.status_code}"
        state["variables"][model] = check_variables(model, data, error, old.get("variables", {}), report)

    report.lines += ["", "## Pages and feeds", ""]
    state["pages"] = {}
    for name, (url, heading) in PAGES.items():
        resp, error = get(client, url, follow_redirects=True)
        body = resp.text if resp is not None and resp.status_code == 200 else None
        if resp is not None and body is None:
            error = f"HTTP {resp.status_code}"
        state["pages"][name] = check_page(name, body, error, heading, old.get("pages", {}), report)
    resp, error = get(client, RELEASES_URL, follow_redirects=True)
    feed = resp.text if resp is not None and resp.status_code == 200 else None
    if resp is not None and feed is None:
        error = f"HTTP {resp.status_code}"
    state["releases"] = check_releases(feed, error, old.get("releases", []), report)
    return report, state


def write(report: Report, state: dict, now: datetime, first: bool, out: Path, issue: Path) -> None:
    head = [f"# Source changes, {now:%d %b %Y %H:%M} UTC", ""]
    if first:
        head += ["First run: this is the baseline. Later runs name only what changed.", ""]
    if report.new:
        head += ["**New since last week:**", ""] + [f"- {t}" for t in report.new] + [""]
    if report.still:
        head += ["Still open:", ""] + [f"- {t}" for t in report.still] + [""]
    if not report.new and not report.still:
        head += ["Nothing changed, nothing missing.", ""]
    text = "\n".join(head + report.lines) + "\n"
    out.write_text(text)
    issue.write_text(
        "Weekly watch of Open-Meteo and DWD for changes they don't announce in a feed "
        "(scripts/source_watch.py, workflow Source watch). Each run comments here when something is new.\n\n"
        + text + f"\n{STATE_START}\n{json.dumps(state, ensure_ascii=False)}\n{STATE_END}\n")


def main(argv: list[str]) -> int:
    state_in, out, issue = (Path(a) for a in argv[1:4])
    source_status.start("source-watch")
    call_log.start("source-watch")
    atexit.register(call_log.finish)
    old = read_state(state_in.read_text() if state_in.exists() else "")
    now = datetime.now(timezone.utc)
    with httpx.Client(headers={"User-Agent": "RowFrog source watch (github.com/RowFrog)"}) as client:
        report, state = run(client, old, now)
    write(report, state, now, not old, out, issue)
    call_log.run_info("ok", new=len(report.new), open=len(report.still))
    print(out.read_text())
    return 2 if report.new else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
