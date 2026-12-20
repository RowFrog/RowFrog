"""Sentinel-2 pictures of a lake, for the app's satellite card.

Sentinel-2 (ESA, Copernicus) photographs every lake in Germany every two to
five days at 10 m. The backend asks the Copernicus Data Space Ecosystem's
Sentinel Hub with the project's free account (CDSE_CLIENT_ID /
CDSE_CLIENT_SECRET; app users need none):
1. one Statistical API request for the share of the lake under cloud on every
   day with a pass (scene classification band SCL), over the last SEARCH_DAYS,
2. a true-colour JPEG of the lake and its shore (Process API) for the newest
   pass, clouds or not ("latest"), the newest with at most
   MOSTLY_CLEAR_MAX_LAKE_CLOUD under cloud ("mostly clear") and the newest with at most
   CLEAR_MAX_LAKE_CLOUD of it under cloud ("clearest"), when they are new.
A lake that has never had a picture is searched once over FIRST_SEARCH_DAYS.

Lakes too big for 10 m in one picture (19, from Ammersee to Bodensee) also get
each new picture at 10 m in tiles for the full-screen view while someone uses
the lake, one request per tile (171 for all of them), and the three biggest a
2500 px overview.

The free account allows about 10,000 requests and 10,000 processing units a
month; a look at a lake takes one request plus one per new picture or tile.

Data: "Contains modified Copernicus Sentinel data <year>".
"""

from __future__ import annotations

import io
import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta

import httpx

from .. import timing
from . import lake_ice_satellite

SH = "https://sh.dataspace.copernicus.eu"
COLLECTION = "sentinel-2-l2a"
SEARCH_DAYS = 30
FIRST_SEARCH_DAYS = 365
# Days per Statistical API request on the long first search.
CHUNK_DAYS = 92
# A pass counts when it saw nearly the whole lake (the swath edge can cut a lake).
MIN_SEEN = 0.9
# The latest picture is shown whatever the cloud; the clearest is the newest with at most this much.
CLEAR_MAX_LAKE_CLOUD = 0.1
# In between: the newest pass that shows most of the lake, for cloudy weeks.
MOSTLY_CLEAR_MAX_LAKE_CLOUD = 0.3
MAX_PIXELS = 1280  # longer side of the picture
METRES_PER_PIXEL = 10.0
MARGIN = 0.08  # shore around the lake, as a share of its size
# Small waters show at least this much around them, so the picture has the town
# and the neighbouring river or lake instead of a few blurred pixels (owner's
# pick 2026-10-26, "option C").
MIN_WIDTH_M = 4000
MIN_HEIGHT_M = 3000
# Lakes too big for 10 m in MAX_PIXELS also get the picture at 10 m, cut into
# tiles for the full-screen view (the Process API gives at most 2500 px a side).
TILE_PIXELS = 1024
# Above this many pixels on the longer side the full-screen view starts from an
# overview of OVERVIEW_PIXELS and loads only the tiles in sight when zoomed in
# (Bodensee, Lac Léman, Lago Maggiore); smaller ones load all their tiles.
OVERVIEW_ABOVE = 4000
OVERVIEW_PIXELS = 2500

# The free account allows 300 requests and 300 processing units a minute (and 10,000 of
# each a month; Copernicus Data Space "Quotas and limitations", Nov 2026). The run keeps
# below MAX_PER_MINUTE of both over any 60 s, weighing each request by its estimated
# units (owner, 27 Nov 2026: no fixed pause, 275 a minute, smarter 429).
MAX_PER_MINUTE = 275
MAX_UNITS_PER_MINUTE = 275.0
# After a second 429 in a row: one wait of this long, the request moves to the end of
# the queue (Deferred) and the limits drop by CAP_DROP for the rest of the run.
SECOND_429_WAIT = 60.0
CAP_DROP = 0.9

log = logging.getLogger(__name__)
# Requests sent since the process started, for the usage report.
requests_made = 0
# Processing units since the process started: Copernicus's own figure where the answer
# says it (x-processingunits-spent), else the estimate (budget check, decision 0069 follow-up).
units_spent = 0.0
# The units this thread spent (several lakes' pictures can be looked for side by side).
_HERE = threading.local()


def units_here() -> float:
    return getattr(_HERE, "units", 0.0)


class Deferred(httpx.HTTPError):
    """Refused twice for too many requests (429): asked again at the end of the run's queue."""


def estimate_units(url: str, request: dict) -> float:
    """Processing units a request is estimated to cost: output pixels / 512² x input bands / 3
    (at least 1) x 2 for FLOAT32 output x the days asked (Statistical API). An estimate,
    checked against the answers' own figure in the copernicus: line."""
    bands = 4 if PICTURE_SCRIPT in str(request.get("evalscript", "")) else 2
    band_factor = max(1.0, bands / 3)
    if "/statistics" in url:
        agg = request.get("aggregation", {})
        geometry = request.get("input", {}).get("bounds", {}).get("geometry", {})
        points = [p for ring in geometry.get("coordinates", []) for p in ring]
        if not points:
            return 1.0
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        width = max(1.0, (max(xs) - min(xs)) / float(agg.get("resx", 0.0008)))
        height = max(1.0, (max(ys) - min(ys)) / float(agg.get("resy", 0.0005)))
        span = agg.get("timeRange", {})
        try:
            days = max(1, (date.fromisoformat(span["to"][:10]) - date.fromisoformat(span["from"][:10])).days)
        except (KeyError, ValueError):
            days = 1
        return width * height / 512**2 * band_factor * 2 * days
    out = request.get("output", {})
    return int(out.get("width", 512)) * int(out.get("height", 512)) / 512**2 * band_factor


class Pacer:
    """Keeps the last 60 s of requests and units below the limits."""

    def __init__(self) -> None:
        self.sent: list[tuple[float, float]] = []  # (monotonic time, estimated units)
        self.cap = 1.0
        self.peak_requests = 0
        self.peak_units = 0.0
        self.waited = 0.0
        self.refused = 0
        self.deferred = 0
        self.estimated = 0.0
        self.reported = 0.0
        self.estimated_where_reported = 0.0
        self.requests = 0
        self.lock = threading.Lock()  # lakes looked at side by side share the window

    def _trim(self, now: float) -> None:
        self.sent = [(t, u) for t, u in self.sent if now - t < 60]

    def until_free(self, now: float) -> float:
        """Seconds until the oldest request of the window leaves it."""
        self._trim(now)
        return max(0.0, 60 - (now - self.sent[0][0])) if self.sent else 0.0

    def admit(self, units: float, sleep=time.sleep) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                self._trim(now)
                used = sum(u for _, u in self.sent)
                if not self.sent or (len(self.sent) + 1 <= MAX_PER_MINUTE * self.cap
                                     and used + units <= MAX_UNITS_PER_MINUTE * self.cap):
                    self.sent.append((now, units))
                    self.peak_requests = max(self.peak_requests, len(self.sent))
                    self.peak_units = max(self.peak_units, used + units)
                    return
                wait = self.until_free(now) + 0.05
            sleep(wait)
            self.waited += time.monotonic() - now
            timing.wait("copernicus pacing", time.monotonic() - now)

    def window(self) -> tuple[int, float]:
        with self.lock:
            self._trim(time.monotonic())
            return len(self.sent), sum(u for _, u in self.sent)

    def line(self) -> str:
        ratio = f" (×{self.reported / self.estimated_where_reported:.2f})" if self.estimated_where_reported else ""
        reported = f"{self.reported:.1f}" if self.estimated_where_reported else "none"
        return (f"  copernicus: {self.requests} req, units est {self.estimated:.1f} / reported {reported}{ratio},"
                f" peak 60 s {self.peak_requests} req {self.peak_units:.1f} units of {MAX_PER_MINUTE * self.cap:.0f},"
                f" waits {self.waited:.0f} s, 429 ×{self.refused}, deferred {self.deferred}")


PACER = Pacer()


def _reported_units(resp: httpx.Response) -> float | None:
    for name in ("x-processingunits-spent", "x-processing-units-spent"):
        value = resp.headers.get(name)
        if value:
            try:
                return float(value)
            except ValueError:
                return None
    return None


def _post(client: httpx.Client, url: str, sleep=time.sleep, **kwargs) -> httpx.Response:
    """POST to Sentinel Hub within the limits. A 429 is waited out once (its Retry-After,
    else until the window frees up); a second one in a row waits SECOND_429_WAIT, lowers
    the limits and raises Deferred, so the caller can ask again at the end of its queue."""
    global requests_made, units_spent
    units = estimate_units(url, kwargs.get("json") or {})
    for attempt in range(2):
        PACER.admit(units, sleep)
        with PACER.lock:
            requests_made += 1
            PACER.requests += 1
        t0 = time.monotonic()
        resp = client.post(url, **kwargs)
        if resp.status_code != 429:
            reported = _reported_units(resp)
            spent = reported if reported is not None else units
            _HERE.units = units_here() + spent
            with PACER.lock:
                PACER.estimated += units
                units_spent += spent
                if reported is not None:
                    PACER.reported += reported
                    PACER.estimated_where_reported += units
            if timing.TIMING is not None and timing.TIMING.level >= 3:
                timing.item("copernicus request", url.rsplit("/", 1)[-1], time.monotonic() - t0, None,
                            reported if reported is not None else units)
            resp.raise_for_status()
            return resp
        with PACER.lock:
            PACER.refused += 1
        count, used = PACER.window()
        retry_after = resp.headers.get("retry-after")
        log.warning("Copernicus 429 (window %d req, %.1f units; Retry-After %s)", count, used, retry_after or "none")
        if attempt == 0:
            with PACER.lock:
                free = PACER.until_free(time.monotonic())
            try:
                wait = float(retry_after) if retry_after else free
            except ValueError:
                wait = free
            wait = max(wait, 1.0)
        else:
            wait = SECOND_429_WAIT
            with PACER.lock:
                PACER.cap *= CAP_DROP
                PACER.deferred += 1
        t0 = time.monotonic()
        sleep(wait)
        timing.wait("copernicus 429", time.monotonic() - t0)
    raise Deferred("Copernicus refused twice (429); asked again later")


CLOUD_SCRIPT = """//VERSION=3
function setup() {
  return {input: [{bands: ["SCL", "dataMask"]}],
          output: [{id: "cloud", bands: 1, sampleType: "FLOAT32"}, {id: "dataMask", bands: 1}]};
}
// Scene classes 3 cloud shadow, 8 and 9 cloud, 10 thin cirrus.
function evaluatePixel(s) {
  return {cloud: [[3, 8, 9, 10].indexOf(s.SCL) >= 0 ? 1 : 0], dataMask: [s.dataMask]};
}
"""

# The fourth band says where the pass took a picture (dataMask): at the edge of
# its strip a pass can cover the lake but not the whole frame around it. Those
# parts are drawn grey (GAP_COLOURS) instead of black, and their share of the
# picture goes into the satellite file as "gap" (owner's pick 2026-11-21:
# grey area, explained behind a filled "i"; decision 0056).
PICTURE_SCRIPT = """//VERSION=3
function setup() {
  return {input: ["B02", "B03", "B04", "dataMask"], output: {bands: 4}};
}
function evaluatePixel(s) {
  return [2.5 * s.B04, 2.5 * s.B03, 2.5 * s.B02, s.dataMask];
}
"""
# Soft grey stripes, so the area reads as "no picture", not as cloud, fog or water.
GAP_COLOURS = ((150, 156, 166), (160, 166, 176))
GAP_STRIPE = 10  # pixels
# Below this share a gap is a few pixels at a corner: not worth a note.
GAP_MIN_SHARE = 0.005


@dataclass(frozen=True)
class Pass:
    day: date
    lake_cloud: float  # share of the lake under cloud, 0...1


def frame(ring: list[tuple[float, float]]) -> tuple[tuple[float, float, float, float], int, int]:
    """The picture's box around the lake (lon/lat) and its size in pixels."""
    xs, ys = zip(*ring, strict=True)
    west, east, south, north = min(xs), max(xs), min(ys), max(ys)
    dx, dy = (east - west) * MARGIN, (north - south) * MARGIN
    west, east, south, north = west - dx, east + dx, south - dy, north + dy
    mid_lat = math.radians((south + north) / 2)
    width_m = (east - west) * 111_320 * math.cos(mid_lat)
    height_m = (north - south) * 110_540
    if width_m < MIN_WIDTH_M:
        grow = (MIN_WIDTH_M - width_m) / 2 / (111_320 * math.cos(mid_lat))
        west, east, width_m = west - grow, east + grow, MIN_WIDTH_M
    if height_m < MIN_HEIGHT_M:
        grow = (MIN_HEIGHT_M - height_m) / 2 / 110_540
        south, north, height_m = south - grow, north + grow, MIN_HEIGHT_M
    scale = max(METRES_PER_PIXEL, max(width_m, height_m) / MAX_PIXELS)
    return (west, south, east, north), max(1, round(width_m / scale)), max(1, round(height_m / scale))


def sharp_size(bbox) -> tuple[int, int] | None:
    """The picture's size at 10 m, or None when the normal picture is already that sharp."""
    west, south, east, north = bbox
    mid_lat = math.radians((south + north) / 2)
    width = round((east - west) * 111_320 * math.cos(mid_lat) / METRES_PER_PIXEL)
    height = round((north - south) * 110_540 / METRES_PER_PIXEL)
    return (width, height) if max(width, height) > MAX_PIXELS else None


def tiles(bbox, width: int, height: int) -> list[tuple[int, int, tuple[float, float, float, float], int, int]]:
    """(row, column, box, width, height) of each tile of a `width` x `height` picture of `bbox`, top left first.

    Tiles are TILE_PIXELS square except along the right and bottom edges; each
    box is the tile's share of `bbox`, so the tiles line up with the picture.
    """
    west, south, east, north = bbox
    out = []
    for row in range(math.ceil(height / TILE_PIXELS)):
        for col in range(math.ceil(width / TILE_PIXELS)):
            x0, y0 = col * TILE_PIXELS, row * TILE_PIXELS
            x1, y1 = min(width, x0 + TILE_PIXELS), min(height, y0 + TILE_PIXELS)
            box = (
                west + (east - west) * x0 / width,
                north - (north - south) * y1 / height,
                west + (east - west) * x1 / width,
                north - (north - south) * y0 / height,
            )
            out.append((row, col, box, x1 - x0, y1 - y0))
    return out


def overview_size(width: int, height: int) -> tuple[int, int] | None:
    """The overview's size for a sharp picture this big, or None when the view loads all tiles."""
    if max(width, height) <= OVERVIEW_ABOVE:
        return None
    scale = OVERVIEW_PIXELS / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def _polygon(ring: list[tuple[float, float]], max_points: int = 300) -> dict:
    step = max(1, len(ring) // max_points)
    pts = [list(p) for p in ring[::step]]
    return {"type": "Polygon", "coordinates": [pts + [pts[0]]]}


def cloud_by_day(client: httpx.Client, ring, start: date, end: date) -> list[Pass]:
    """Passes from `start` to `end` (inclusive) that saw nearly the whole lake, oldest first."""
    seen: dict[date, tuple[int, float]] = {}
    day = start
    while day <= end:
        stop = min(end, day + timedelta(days=CHUNK_DAYS - 1))
        request = {
            "input": {
                "bounds": {"geometry": _polygon(ring), "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
                "data": [{"type": COLLECTION, "dataFilter": {"mosaickingOrder": "leastCC"}}],
            },
            "aggregation": {
                # Each interval must span whole days, or the API leaves it out.
                "timeRange": {"from": f"{day}T00:00:00Z", "to": f"{stop + timedelta(days=1)}T00:00:00Z"},
                "aggregationInterval": {"of": "P1D"},
                "evalscript": CLOUD_SCRIPT,
                "resx": 0.0008,
                "resy": 0.0005,
            },
        }
        resp = _post(client, f"{SH}/api/v1/statistics", json=request, timeout=180)
        for entry in resp.json().get("data", []):
            stats = entry["outputs"]["cloud"]["bands"]["B0"]["stats"]
            valid = stats.get("sampleCount", 0) - stats.get("noDataCount", 0)
            if valid > 0 and stats.get("mean") is not None:
                seen[date.fromisoformat(entry["interval"]["from"][:10])] = (valid, float(stats["mean"]))
        day = stop + timedelta(days=1)
    if not seen:
        return []
    full = max(valid for valid, _ in seen.values())
    return [Pass(d, cloud) for d, (valid, cloud) in sorted(seen.items()) if valid >= MIN_SEEN * full]


def cloud_on(client: httpx.Client, ring, day: date) -> float | None:
    """The share of `ring` under cloud in the pass of `day`, or None when that pass did not see it."""
    seen = cloud_by_day(client, ring, day, day)
    return seen[0].lake_cloud if seen else None


def choose(passes: list[Pass]) -> tuple[Pass | None, Pass | None, Pass | None]:
    """The latest pass, the latest mostly clear one and the latest clear one."""
    latest = passes[-1] if passes else None
    mostly_clear = next((p for p in reversed(passes) if p.lake_cloud <= MOSTLY_CLEAR_MAX_LAKE_CLOUD), None)
    clearest = next((p for p in reversed(passes) if p.lake_cloud <= CLEAR_MAX_LAKE_CLOUD), None)
    return latest, mostly_clear, clearest


# The Process API ignores a JPEG quality and always sends 90, so the picture
# comes as a lossless PNG and is saved as JPEG here. The owner kept 90 after
# comparing 100 down to 70 (2026-10-29, scripts/probes/jpeg_quality_probe.py and
# rowerweather/satellite/jpeg-quality/analysis.md); to recheck later.
JPEG_QUALITY = 90


def _flatten(png: bytes):
    """The picture as RGB with the parts the pass did not see in grey stripes, and their share."""
    from PIL import Image

    with Image.open(io.BytesIO(png)) as picture:
        picture.load()
        if picture.mode not in ("RGBA", "LA"):
            return picture.convert("RGB"), 0.0
        rgba = picture.convert("RGBA")
    alpha = rgba.getchannel("A")
    seen = alpha.point(lambda a: 255 if a >= 128 else 0)
    histogram = seen.histogram()
    share = histogram[0] / max(1, rgba.width * rgba.height)
    if share == 0:
        return rgba.convert("RGB"), 0.0
    # Diagonal stripes: one tile of the period, pasted across (pixel x, y follows x + y).
    period = 2 * GAP_STRIPE
    tile = Image.new("RGB", (period, period))
    tile.putdata([GAP_COLOURS[((x + y) // GAP_STRIPE) % 2] for y in range(period) for x in range(period)])
    stripes = Image.new("RGB", rgba.size)
    for top in range(0, rgba.height, period):
        for left in range(0, rgba.width, period):
            stripes.paste(tile, (left, top))
    return Image.composite(rgba.convert("RGB"), stripes, seen), share


def to_jpeg(png: bytes, quality: int = JPEG_QUALITY) -> bytes:
    """A PNG from the Process API as a JPEG at our own quality."""
    return picture_from_png(png, quality)[0]


def picture_from_png(png: bytes, quality: int = JPEG_QUALITY) -> tuple[bytes, float]:
    """The JPEG of a Process API PNG and the share of it the pass did not see (0 when below GAP_MIN_SHARE)."""
    flat, share = _flatten(png)
    out = io.BytesIO()
    flat.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue(), (round(share, 3) if share >= GAP_MIN_SHARE else 0.0)


def jpeg(client: httpx.Client, bbox, width: int, height: int, day: date) -> bytes:
    return to_jpeg(png(client, bbox, width, height, day))


def picture(client: httpx.Client, bbox, width: int, height: int, day: date) -> tuple[bytes, float]:
    """The card's picture of the box on that day and the share of it the pass did not see."""
    return picture_from_png(png(client, bbox, width, height, day))


def png(client: httpx.Client, bbox, width: int, height: int, day: date) -> bytes:
    """The true-colour picture of the box on that day, lossless."""
    request = {
        "input": {
            "bounds": {"bbox": list(bbox), "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
            "data": [
                {
                    "type": COLLECTION,
                    "dataFilter": {
                        "timeRange": {"from": f"{day}T00:00:00Z", "to": f"{day}T23:59:59Z"},
                        "mosaickingOrder": "leastCC",
                    },
                }
            ],
        },
        "output": {
            "width": width,
            "height": height,
            "responses": [{"identifier": "default", "format": {"type": "image/png"}}],
        },
        "evalscript": PICTURE_SCRIPT,
    }
    resp = _post(client, f"{SH}/api/v1/process", json=request, headers={"Accept": "image/png"}, timeout=120)
    return resp.content


def client() -> httpx.Client | None:
    """A client signed in with the project's account, or None without one."""
    if not (os.environ.get("CDSE_CLIENT_ID") and os.environ.get("CDSE_CLIENT_SECRET")):
        return None
    c = httpx.Client()
    try:
        c.headers["Authorization"] = f"Bearer {lake_ice_satellite._token(c)}"
    except httpx.HTTPError as e:
        log.warning("Copernicus sign-in failed: %r", e)
        c.close()
        return None
    return c
