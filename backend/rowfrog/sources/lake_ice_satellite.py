"""Lake ice seen from space: Copernicus Lake Ice Extent 250 m (LIE250).

A daily map for continental Europe from the VIIRS instrument (NOAA-20), made
by Syke and FMI for the Copernicus Land Monitoring Service. Each 250 m pixel on
a lake is (1) snow-covered ice, (2) clear or partly snow-covered ice or
(3) open water; under clouds it has no value. The files are in the Copernicus
Data Space Ecosystem (CDSE) catalogue and are downloaded with the project's
free CDSE account (CDSE_CLIENT_ID / CDSE_CLIENT_SECRET); app users need none.
Since November 2026 the download server refuses tokens of that Sentinel Hub
client (401), so with CDSE_USERNAME / CDSE_PASSWORD set (the account's own
login) the download token comes from that login instead.

The backend reads the last few days for every lake with an outline and keeps,
per lake and day, how much of the lake was seen and how much of that was ice.
At 250 m only larger lakes have enough pixels (Starnberger See ~1000,
Ammersee ~900, the Oberschleißheim regatta course none), and on most winter
days clouds hide them, so ice.with_satellite() uses a pass only as a check on
the model, never on its own.

Reading the files needs rasterio, which only the publishing job installs;
without it, or without the account, fetch() returns nothing.

Data: Copernicus Land Monitoring Service, free and open, credit "Copernicus".
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import struct
import tempfile
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta

import httpx

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
CATALOGUE = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
DOWNLOAD = "https://download.dataspace.copernicus.eu/odata/v1/Products({id})/$value"

SNOW_ICE, CLEAR_ICE, OPEN_WATER = 1, 2, 3
# Lakes with fewer pixels inside their outline are too small for a 250 m map.
MIN_PIXELS = 40
# Days back that are read; the newest file is usually from yesterday.
DAYS = 4

log = logging.getLogger(__name__)
# Requests sent since the process started, for the usage report.
requests_made = 0


@dataclass(frozen=True)
class SatellitePass:
    day: date
    pixels: int  # inside the lake's outline
    ice: int
    water: int
    # The map around the lake for the app's ice overlay: one class per pixel, row by
    # row from the north, 0 outside the lake or under cloud; and its lon/lat box.
    classes: bytes = field(default=b"", compare=False, repr=False)
    width: int = field(default=0, compare=False)
    bbox: tuple[float, float, float, float] | None = field(default=None, compare=False)  # west, south, east, north

    @property
    def seen_share(self) -> float:
        return (self.ice + self.water) / self.pixels if self.pixels else 0.0

    @property
    def ice_share(self) -> float:
        """Ice as a share of the part of the lake that was seen."""
        seen = self.ice + self.water
        return self.ice / seen if seen else 0.0


def count(values: Iterable[int], day: date) -> SatellitePass:
    pixels = ice = water = 0
    for v in values:
        pixels += 1
        if v in (SNOW_ICE, CLEAR_ICE):
            ice += 1
        elif v == OPEN_WATER:
            water += 1
    return SatellitePass(day, pixels, ice, water)


def inside(x: float, y: float, ring: list[tuple[float, float]]) -> bool:
    hit, j = False, len(ring) - 1
    for i, (xi, yi) in enumerate(ring):
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def png(p: SatellitePass) -> bytes | None:
    """The pass as a small transparent PNG for the app: ice white, open water blue, the rest clear."""
    if not p.classes or not p.width:
        return None
    colours = {SNOW_ICE: (255, 255, 255, 230), CLEAR_ICE: (200, 235, 255, 230), OPEN_WATER: (0, 90, 200, 90)}
    rows = len(p.classes) // p.width
    raw = bytearray()
    for r in range(rows):
        raw.append(0)  # no filter
        for v in p.classes[r * p.width : (r + 1) * p.width]:
            raw += bytes(colours.get(v, (0, 0, 0, 0)))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", p.width, rows, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


def configured() -> bool:
    if not (os.environ.get("CDSE_CLIENT_ID") and os.environ.get("CDSE_CLIENT_SECRET")):
        return False
    try:
        import rasterio  # noqa: F401
    except ImportError:
        return False
    return True


def _token(client: httpx.Client) -> str:
    """A token for the download server: from the account's login when it is set, else from the Sentinel Hub client."""
    user, password = os.environ.get("CDSE_USERNAME"), os.environ.get("CDSE_PASSWORD")
    if user and password:
        data = {"grant_type": "password", "client_id": "cdse-public", "username": user, "password": password}
    else:
        data = {
            "grant_type": "client_credentials",
            "client_id": os.environ["CDSE_CLIENT_ID"],
            "client_secret": os.environ["CDSE_CLIENT_SECRET"],
        }
    resp = client.post(TOKEN_URL, data=data, timeout=30)
    resp.raise_for_status()
    return resp.json()["access_token"]


def _products(client: httpx.Client, today: date) -> list[dict]:
    start = (today - timedelta(days=DAYS)).isoformat()
    flt = (
        "contains(Name,'LIE250') and contains(Name,'CEURO') and endswith(Name,'_cog') "
        f"and ContentDate/Start ge {start}T00:00:00.000Z"
    )
    resp = client.get(CATALOGUE, params={"$filter": flt, "$top": "20", "$orderby": "ContentDate/Start asc"}, timeout=60)
    resp.raise_for_status()
    return resp.json().get("value", [])


def _write_tif(content: bytes, path: str) -> None:
    if content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            content = z.read(next(n for n in z.namelist() if n.lower().endswith((".tif", ".tiff"))))
    with open(path, "wb") as f:
        f.write(content)


def _lake_pixels_loop(data, t, ring: list[tuple[float, float]]) -> tuple[list[int], bytearray]:
    """The pixels whose centre lies inside the outline, one by one: the values row by
    row, and the map with 0 outside the lake. Slow on large lakes (half an hour and
    more on the Raspberry Pi for all lakes); kept as the reference for _lake_pixels
    and as a way back: ROWFROG_ICE_MASK=loop."""
    rows, cols = data.shape
    classes = bytearray(rows * cols)
    values = []
    for r in range(rows):
        for c in range(cols):
            if inside(*(t @ (c + 0.5, r + 0.5)), ring):
                values.append(int(data[r, c]))
                classes[r * cols + c] = data[r, c]
    return values, classes


def _lake_pixels(data, t, ring: list[tuple[float, float]]) -> tuple[list[int], bytearray]:
    """The same as _lake_pixels_loop, with numpy: the same even-odd test as inside(),
    with the same arithmetic in the same order for every pixel centre, so the
    result is identical to the bit (tests/test_lake_ice_mask.py), only much faster."""
    return _apply(data, _hit(data.shape, t, ring))


def _hit(shape: tuple[int, int], t, ring: list[tuple[float, float]]):
    """Which pixels of a window of this shape and transform lie inside the outline (the mask)."""
    import numpy as np

    rows, cols = shape
    vx = np.arange(cols, dtype=np.float64)[np.newaxis, :] + 0.5
    vy = np.arange(rows, dtype=np.float64)[:, np.newaxis] + 0.5
    sa, sb, sc, sd, se, sf = t[:6]
    # As Affine.__matmul__ does it: x = vx * sa + vy * sb + sc, y = vx * sd + vy * se + sf.
    x = np.broadcast_to(vx * sa + vy * sb + sc, (rows, cols))
    y = np.broadcast_to(vx * sd + vy * se + sf, (rows, cols))
    hit = np.zeros((rows, cols), dtype=bool)
    j = len(ring) - 1
    for i, (xi, yi) in enumerate(ring):
        xj, yj = ring[j]
        j = i
        crosses = (yi > y) != (yj > y)
        if not crosses.any():
            continue
        ys, xs = y[crosses], x[crosses]
        # Only where the edge crosses the row, so yj - yi is never 0 here.
        hit[crosses] ^= xs < (xj - xi) * (ys - yi) / (yj - yi) + xi
    return hit


def _apply(data, hit) -> tuple[list[int], bytearray]:
    """The values inside the mask, row by row, and the map with 0 outside it."""
    import numpy as np

    rows, cols = data.shape
    inner = data[hit]
    values = [int(v) for v in inner]
    classes = bytearray(rows * cols)
    flat = hit.ravel()
    if flat.any():
        # bytearray refuses values outside 0..255 with ValueError, like the loop.
        if inner.min() < 0 or inner.max() > 255:
            raise ValueError("byte must be in range(0, 256)")
        classes_np = np.zeros(rows * cols, dtype=np.uint8)
        classes_np[flat] = inner.astype(np.uint8)
        classes = bytearray(classes_np.tobytes())
    return values, classes


@dataclass
class Kept:
    """What earlier looks worked out, kept between runs (publish_static keeps it next to its state):
    each lake's mask, under the window's grid and the outline it was made for, and the passes of the
    files already read, under their product id and the outlines they were read with. A mask whose
    grid or outline differs, or a file not read with these outlines, is simply worked out again."""

    masks: dict[str, tuple[tuple, bytes]] = field(default_factory=dict)  # lake -> (key, packed mask)
    reads: dict[str, tuple[str, dict[str, SatellitePass]]] = field(default_factory=dict)  # product -> (shores print, passes)


def shores_print(shores: dict[str, list[tuple[float, float]]]) -> str:
    return hashlib.blake2b(repr(sorted(shores.items())).encode(), digest_size=16).hexdigest()


# What the last fetch() did with the kept masks and files, for the run log: masks kept, masks built
# (by reason: new lake, outline changed, other image grid), files reused and files read.
look: dict[str, int] = {}


def look_line() -> str | None:
    """One log line about the kept masks and files of the last look, or None when there was none."""
    if not look:
        return None
    built = look.get("new", 0) + look.get("outline", 0) + look.get("grid", 0)
    masks = built + look.get("kept", 0)
    why = ", ".join(f"{reason} {look[reason]}" for reason in ("outline", "grid", "new") if look.get(reason))
    files = f"files {look.get('read', 0)} read, {look.get('reused', 0)} reused"
    if not built:
        return f"ice masks: all {masks} kept · {files}"
    return f"ice masks: {built} of {masks} rebuilt ({why}) · {files}"


def _kept_hit(kept: Kept | None, lake_id: str, shape: tuple[int, int], t, ring: list[tuple[float, float]]):
    import numpy as np

    if kept is None:
        return _hit(shape, t, ring)
    key = (hashlib.blake2b(repr(ring).encode(), digest_size=16).hexdigest(), tuple(t)[:6], tuple(shape))
    found = kept.masks.get(lake_id)
    if found and found[0] == key:
        look["kept"] = look.get("kept", 0) + 1
        return np.unpackbits(np.frombuffer(found[1], dtype=np.uint8), count=shape[0] * shape[1]).reshape(shape).astype(bool)
    reason = "new" if not found else "outline" if found[0][0] != key[0] else "grid"
    look[reason] = look.get(reason, 0) + 1
    hit = _hit(shape, t, ring)
    kept.masks[lake_id] = (key, np.packbits(hit).tobytes())
    return hit


def _read(path: str, day: date, shores: dict[str, list[tuple[float, float]]], kept: Kept | None = None) -> dict[str, SatellitePass]:
    import rasterio
    from rasterio.windows import from_bounds

    found = {}
    with rasterio.open(path) as ds:
        for lake_id, ring in shores.items():
            xs, ys = zip(*ring, strict=True)
            window = from_bounds(min(xs), min(ys), max(xs), max(ys), ds.transform).round_offsets().round_lengths()
            data = ds.read(1, window=window, boundless=True, fill_value=0)
            t = ds.window_transform(window)
            rows, cols = data.shape
            if os.environ.get("ROWFROG_ICE_MASK") == "loop":
                values, classes = _lake_pixels_loop(data, t, ring)
            elif kept is None:
                values, classes = _lake_pixels(data, t, ring)
            else:
                values, classes = _apply(data, _kept_hit(kept, lake_id, data.shape, t, ring))
            p = count(values, day)
            if p.pixels >= MIN_PIXELS:
                west, north = t @ (0, 0)
                east, south = t @ (cols, rows)
                found[lake_id] = SatellitePass(
                    day, p.pixels, p.ice, p.water, bytes(classes), cols, (west, south, east, north)
                )
    return found


def fetch(shores: dict[str, list[tuple[float, float]]], today: date, kept: Kept | None = None) -> dict[str, list[SatellitePass]]:
    """Passes of the last days per lake (oldest first), for lakes whose outline `shores` gives in lon/lat.
    With `kept`, a file read before with the same outlines is not downloaded again, masks are reused
    where the grid and outline are the same, and `kept` is brought up to date (only today's files stay)."""
    if not configured() or not shores:
        return {}
    global requests_made
    passes: dict[str, list[SatellitePass]] = {}
    shown = shores_print(shores)
    look.clear()
    try:
        with httpx.Client() as client, tempfile.TemporaryDirectory() as folder:
            products = _products(client, today)
            requests_made += 1
            if kept is not None:
                ids = {p["Id"] for p in products}
                kept.reads = {k: v for k, v in kept.reads.items() if k in ids}
                kept.masks = {k: v for k, v in kept.masks.items() if k in shores}
            for product in products:
                day = date.fromisoformat(product["ContentDate"]["Start"][:10])
                earlier = kept.reads.get(product["Id"]) if kept is not None else None
                if earlier and earlier[0] == shown:
                    read = earlier[1]
                    look["reused"] = look.get("reused", 0) + 1
                else:
                    look["read"] = look.get("read", 0) + 1
                    if "Authorization" not in client.headers:
                        client.headers["Authorization"] = f"Bearer {_token(client)}"
                        requests_made += 1
                    requests_made += 1
                    resp = client.get(DOWNLOAD.format(id=product["Id"]), timeout=120, follow_redirects=True)
                    resp.raise_for_status()
                    path = os.path.join(folder, "lie.tif")
                    _write_tif(resp.content, path)
                    read = _read(path, day, shores, kept)
                    if kept is not None:
                        kept.reads[product["Id"]] = (shown, read)
                for lake_id, p in read.items():
                    passes.setdefault(lake_id, []).append(p)
    except (httpx.HTTPError, OSError, KeyError, ValueError, StopIteration, zipfile.BadZipFile) as e:
        log.warning("Satellite lake ice unavailable: %r", e)
    return passes
