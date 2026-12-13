"""Rain at a launch point from DWD's radar: now and DWD's nowcast for the next
two hours, every 15 minutes, for the widget's radar line.

The app's rain radar card asks DWD itself every 5 minutes while it is open.
The widget can't refresh that often, so the publish job reads the radar for
the clubs people use on every run (every 30 minutes) and puts it into their
forecast file; the widget shows it while it still reaches ahead.

Source: WMS layer dwd:Niederschlagsradar (RV product, 1 km), read at the
launch point with GetFeatureInfo, as the app does (RainRadar.swift). No rain
comes back as a tiny negative value. One reading for the latest picture
gives the reference time, then one per 15 minutes from it: 10 requests a club.
DWD now and then answers a single reading with a ServiceExceptionReport
instead of data, so a failed reading is asked again (up to 3 tries). If one
still fails, the block keeps the steps up to it, so the widget shows the radar
as far as it is known rather than none at all.

Since Nov 2026 the run first reads DWD's open-data file of the same product
(composite_rv_LATEST.tar: the RV composite and its nowcast, 0 to 120 minutes in
5-minute steps, one HDF5 file each): one download for all clubs, whatever their
number, and one radar picture for every step. The values are the WMS's to the
digit (compared on 29 Nov 2026, 300 of 300 readings). If the file can't be had
or read, the clubs are read from the WMS as before.

Unit: both give the rain of the 5 minutes that end at the step's time, in mm
(the file's quantity is ACRR, from 5 minutes before to the time; DWD's hourly
RS product of the same nowcast is the sum of 12 of them, checked 6 Dec 2026
on all 748 rainy cells). The WMS's description says "mm/h", but only its map
colours are in mm/h. So every value is multiplied by 12 (PER_HOUR) here, and
the forecast file's mmPerHour is rain per hour like the model's.

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import asyncio
import io
import os
import tarfile
from datetime import datetime, timedelta, timezone

import httpx

from .. import outage, timing

WMS_URL = "https://maps.dwd.de/geoserver/dwd/wms"
LAYER = "dwd:Niederschlagsradar"
STEP_MINUTES = 15
AHEAD_MINUTES = 120
# DWD's server is slow with many parallel requests.
PARALLEL = 4
# A reading that fails is asked again after a short pause (1 s, then 2 s).
TRIES = 3
RETRY_SECONDS = 1.0
# The errors one reading can end in; a TLS drop is a raw OSError (ssl.SSLError).
READING_ERRORS = (httpx.HTTPError, OSError, KeyError, IndexError, ValueError)

FILE_URL = "https://opendata.dwd.de/weather/radar/composite/rv/composite_rv_LATEST.tar"
# The data set inside each HDF5 file of the tar, as GDAL names it.
FILE_DATA = "//dataset1/data1/data"

# DWD's RV value is the rain of 5 minutes; times 12 is the rain per hour.
PER_HOUR = 60 / 5

requests_made = 0


def _params(lat: float, lon: float, time: datetime | None) -> dict[str, str]:
    d = 0.01
    params = {
        "SERVICE": "WMS",
        "VERSION": "1.3.0",
        "REQUEST": "GetFeatureInfo",
        "LAYERS": LAYER,
        "QUERY_LAYERS": LAYER,
        "CRS": "EPSG:4326",
        # WMS 1.3.0 with EPSG:4326 takes latitude first.
        "BBOX": f"{lat - d},{lon - d},{lat + d},{lon + d}",
        "WIDTH": "101",
        "HEIGHT": "101",
        "I": "50",
        "J": "50",
        "INFO_FORMAT": "application/json",
    }
    if time is not None:
        params["TIME"] = time.strftime("%Y-%m-%dT%H:%M:%SZ")
    return params


def _parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def parse_reading(body: dict) -> tuple[datetime, float, datetime]:
    """(time, mm per hour, reference time) from one GetFeatureInfo answer."""
    props = body["features"][0]["properties"]
    value = props.get("RV_ANALYSIS")
    return _parse_time(props["TIME"]), max(0.0, value or 0.0) * PER_HOUR, _parse_time(props["REFERENCE_TIME"])


async def _reading(client: httpx.AsyncClient, lat: float, lon: float, time: datetime | None) -> tuple[datetime, float, datetime]:
    global requests_made
    requests_made += 1
    resp = await client.get(WMS_URL, params=_params(lat, lon, time), timeout=20)
    resp.raise_for_status()
    if resp.text.lstrip().startswith("<"):
        # DWD's ServiceExceptionReport comes as XML with status 200.
        raise ValueError(f"DWD answered with XML instead of data: {resp.text.strip()[:120]}")
    return parse_reading(resp.json())


async def _reading_with_retry(client: httpx.AsyncClient, lat: float, lon: float, time: datetime | None) -> tuple[datetime, float, datetime]:
    for attempt in range(TRIES):
        try:
            return await _reading(client, lat, lon, time)
        except READING_ERRORS as e:
            if attempt == TRIES - 1 or not outage.own_retry(e if isinstance(e, httpx.HTTPError) else None,
                                                          getattr(getattr(e, "response", None), "status_code", None)):
                raise
            await timing.asleep("radar retry", RETRY_SECONDS * (attempt + 1))
    raise AssertionError("unreachable")


async def nowcast(client: httpx.AsyncClient, lat: float, lon: float) -> dict:
    """The radar block of a forecast file: the reference time and a step per
    15 minutes from it, two hours ahead."""
    _, _, reference = await _reading_with_retry(client, lat, lon, None)
    times = [reference + timedelta(minutes=m) for m in range(0, AHEAD_MINUTES + 1, STEP_MINUTES)]
    # Every reading finishes before an error is raised, so none is left running
    # to fail later outside the caller's handler.
    readings = await asyncio.gather(*(_reading_with_retry(client, lat, lon, t) for t in times), return_exceptions=True)
    # Keep the steps up to the first that still failed: a gap would make the
    # rain seem to stop or start where nothing is known.
    kept = []
    for reading in readings:
        if isinstance(reading, BaseException):
            if not kept or not isinstance(reading, READING_ERRORS):
                raise reading
            print(f"  radar: kept {len(kept)} of {len(times)} steps ({type(reading).__name__}: {reading})")
            break
        kept.append(reading)
    steps = sorted((at, mm) for at, mm, _ in kept)
    return {
        "reference": reference.isoformat(),
        "steps": [{"time": at.isoformat(), "mmPerHour": round(mm, 2)} for at, mm in steps],
    }


def _step_minutes(name: str) -> int:
    """composite_rv_20261129_2045_015-hd5 -> 15."""
    return int(name.rsplit("_", 1)[1].split("-", 1)[0])


def _open_step(content: bytes):
    """One HDF5 file of the tar: its attributes (GDAL's names) and its grid of raw values."""
    import rasterio
    from rasterio.io import MemoryFile

    with MemoryFile(content) as mem, rasterio.open(f'HDF5:"{mem.name}":{FILE_DATA}') as ds:
        return ds.tags(), ds.read(1)


def read_composite(content: bytes, points: dict[str, tuple[float, float]]) -> dict[str, dict]:
    """Radar blocks by club id from the open-data tar, the same as nowcast() gives from the WMS:
    the picture's time and the steps every STEP_MINUTES up to AHEAD_MINUTES."""
    import numpy as np
    from rasterio.crs import CRS
    from rasterio.warp import transform

    wanted = set(range(0, AHEAD_MINUTES + 1, STEP_MINUTES))
    values: dict[int, list[float]] = {}
    reference = None
    with tarfile.open(fileobj=io.BytesIO(content)) as tar:
        members = {_step_minutes(m.name): m for m in tar.getmembers() if m.isfile()}
        if not wanted <= set(members):
            raise ValueError(f"radar file lacks steps {sorted(wanted - set(members))}")
        cells = None
        for minutes in sorted(wanted):
            tags, data = _open_step(tar.extractfile(members[minutes]).read())
            if cells is None:
                reference = datetime.strptime(tags["what_date"] + tags["what_time"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                crs = CRS.from_proj4(tags["where_projdef"])
                scale = float(tags["where_xscale"]), float(tags["where_yscale"])
                (x0,), (y0,) = transform(CRS.from_epsg(4326), crs, [float(tags["where_UL_lon"])], [float(tags["where_UL_lat"])])
                lats, lons = zip(*points.values(), strict=True) if points else ((), ())
                xs, ys = transform(CRS.from_epsg(4326), crs, list(lons), list(lats))
                cells = [(int((y0 - y) // scale[1]), int((x - x0) // scale[0])) for x, y in zip(xs, ys, strict=True)]
            # DWD's WMS works in 32-bit floats; so do we, so that the values match to the digit.
            gain = np.float32(float(tags["dataset1_data1_what_gain"]))
            offset = np.float32(float(tags["dataset1_data1_what_offset"]))
            nodata = int(float(tags["dataset1_data1_what_nodata"]))
            rows, cols = data.shape
            step = []
            for r, c in cells:
                raw = int(data[r, c]) if 0 <= r < rows and 0 <= c < cols else nodata
                step.append(0.0 if raw == nodata else float(np.float32(raw) * gain + offset))
            values[minutes] = step
    blocks = {}
    for i, club_id in enumerate(points):
        steps = [(reference + timedelta(minutes=m), max(0.0, values[m][i]) * PER_HOUR) for m in sorted(wanted)]
        blocks[club_id] = {
            "reference": reference.isoformat(),
            "steps": [{"time": at.isoformat(), "mmPerHour": round(mm, 2)} for at, mm in steps],
        }
    return blocks


async def from_file(client: httpx.AsyncClient, points: dict[str, tuple[float, float]]) -> dict[str, dict]:
    global requests_made
    requests_made += 1
    resp = await client.get(FILE_URL, timeout=60)
    resp.raise_for_status()
    return await asyncio.to_thread(read_composite, resp.content, points)


async def nowcasts(points: dict[str, tuple[float, float]]) -> dict[str, dict]:
    """Radar blocks by club id; a club whose radar can't be read is left out.
    From the open-data file when it can be read (RADAR_SOURCE=wms skips it), else from the WMS."""
    if points and os.environ.get("RADAR_SOURCE", "file") != "wms":
        try:
            async with httpx.AsyncClient() as client:
                return await from_file(client, points)
        except ImportError as e:
            print(f"  radar file not read here ({e}); asking the WMS")
        except (httpx.HTTPError, OSError, KeyError, IndexError, ValueError, tarfile.TarError) as e:
            print(f"  radar file failed, asking the WMS: {type(e).__name__}: {e}")
    limit = asyncio.Semaphore(PARALLEL)
    results: dict[str, dict] = {}
    async with httpx.AsyncClient() as client:

        async def one(club_id: str, lat: float, lon: float) -> None:
            async with limit:
                try:
                    results[club_id] = await nowcast(client, lat, lon)
                except READING_ERRORS as e:
                    print(f"  radar {club_id}: {type(e).__name__}: {e}")

        await asyncio.gather(*(one(i, lat, lon) for i, (lat, lon) in points.items()))
    return results
