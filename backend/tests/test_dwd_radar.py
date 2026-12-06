"""DWD radar readings for the widget's radar line (sources/dwd_radar.py)."""

import asyncio
import ssl
from datetime import datetime, timedelta, timezone

import httpx

from rowfrog.sources import dwd_radar

REFERENCE = datetime(2026, 10, 25, 9, 40, tzinfo=timezone.utc)


def answer(time: datetime, value):
    return {
        "features": [
            {
                "properties": {
                    "RV_ANALYSIS": value,
                    "TIME": time.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "REFERENCE_TIME": REFERENCE.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            }
        ]
    }


def test_no_rain_comes_back_as_zero():
    at, mm, reference = dwd_radar.parse_reading(answer(REFERENCE, -0.0003))
    assert (at, mm, reference) == (REFERENCE, 0.0, REFERENCE)


def test_a_reading_is_rain_of_5_minutes_given_per_hour():
    # 0.487 mm in 5 minutes: DWD's map draws it yellow (5-7.5 mm/h), checked 6 Dec 2026.
    _, mm, _ = dwd_radar.parse_reading(answer(REFERENCE, 0.487))
    assert mm == pytest.approx(5.844)


def test_nowcast_reads_two_hours_from_the_reference():
    def handler(request: httpx.Request) -> httpx.Response:
        time = request.url.params.get("TIME")
        at = datetime.fromisoformat(time.replace("Z", "+00:00")) if time else REFERENCE
        # Rain from 30 minutes after the latest picture.
        return httpx.Response(200, json=answer(at, 0.125 if at >= REFERENCE + timedelta(minutes=30) else None))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dwd_radar.nowcast(client, 47.99, 11.34)

    block = asyncio.run(run())
    assert block["reference"] == REFERENCE.isoformat()
    assert len(block["steps"]) == 9
    assert block["steps"][0] == {"time": REFERENCE.isoformat(), "mmPerHour": 0.0}
    assert block["steps"][2]["mmPerHour"] == 1.5  # 0.125 mm in 5 minutes
    assert block["steps"][-1]["time"] == (REFERENCE + timedelta(hours=2)).isoformat()


def test_a_dropped_connection_skips_only_that_club(monkeypatch):
    monkeypatch.setenv("RADAR_SOURCE", "wms")
    async def reading(client, lat, lon, time):
        await asyncio.sleep(0)
        if lat == 2:
            # As on 27 Oct 2026: a raw TLS error, not wrapped in an httpx error.
            raise ssl.SSLError("record layer failure")
        if lat == 3 and time is not None:
            # One step fails at once, a sibling later: both must end inside nowcast.
            if time == REFERENCE:
                raise httpx.ReadError("read")
            await asyncio.sleep(0.01)
            raise ssl.SSLError("record layer failure")
        return (time or REFERENCE), 0.0, REFERENCE

    monkeypatch.setattr(dwd_radar, "_reading", reading)
    blocks = asyncio.run(dwd_radar.nowcasts({"a": (1, 1), "b": (2, 2), "c": (3, 3)}))
    assert list(blocks) == ["a"]


EXCEPTION_REPORT = '<?xml version="1.0" ?><ServiceExceptionReport version="1.3.0"><ServiceException>Error rendering</ServiceException></ServiceExceptionReport>'


def _run_nowcast(handler):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dwd_radar.nowcast(client, 47.99, 11.34)

    return asyncio.run(run())


def _time_of(request: httpx.Request):
    time = request.url.params.get("TIME")
    return datetime.fromisoformat(time.replace("Z", "+00:00")) if time else None


def test_a_reading_dwd_refuses_once_is_asked_again():
    # As on 3 Nov 2026: DWD answered 2 of 9 readings with a ServiceExceptionReport.
    refused: set = set()

    def handler(request: httpx.Request) -> httpx.Response:
        at = _time_of(request)
        if at in (REFERENCE + timedelta(minutes=30), REFERENCE + timedelta(minutes=90)) and at not in refused:
            refused.add(at)
            return httpx.Response(200, text=EXCEPTION_REPORT, headers={"content-type": "text/xml"})
        return httpx.Response(200, json=answer(at or REFERENCE, 0.4))

    block = _run_nowcast(handler)
    assert len(refused) == 2
    assert len(block["steps"]) == 9


def test_a_reading_that_keeps_failing_keeps_the_steps_before_it():
    def handler(request: httpx.Request) -> httpx.Response:
        at = _time_of(request)
        if at is not None and at >= REFERENCE + timedelta(minutes=60) and at != REFERENCE + timedelta(minutes=105):
            return httpx.Response(200, text=EXCEPTION_REPORT)
        if at == REFERENCE + timedelta(minutes=105):
            return httpx.Response(200, json=answer(at, 3.0))
        return httpx.Response(200, json=answer(at or REFERENCE, 0.0))

    block = _run_nowcast(handler)
    # No gap: the step at +105 min is left out because +60 to +90 are unknown.
    assert [s["time"] for s in block["steps"]] == [(REFERENCE + timedelta(minutes=m)).isoformat() for m in (0, 15, 30, 45)]


def test_no_radar_when_the_first_step_keeps_failing():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        at = _time_of(request)
        calls.append(at)
        if at == REFERENCE:
            return httpx.Response(200, text=EXCEPTION_REPORT)
        return httpx.Response(200, json=answer(at or REFERENCE, 0.0))

    try:
        _run_nowcast(handler)
    except ValueError:
        pass
    else:
        raise AssertionError("expected no radar block")
    assert calls.count(REFERENCE) == dwd_radar.TRIES


# ---- The open-data file (composite_rv_LATEST.tar) ----------------------------------------------

import io  # noqa: E402
import tarfile  # noqa: E402

import pytest  # noqa: E402

# The attributes of DWD's files as GDAL names them (from composite_rv_20261129_2045, 29 Nov 2026).
TAGS = {
    "what_date": "20261025", "what_time": "094000",
    "where_projdef": "+proj=stere +lat_ts=60 +lat_0=90 +lon_0=10 +x_0=543196.83521776402 +y_0=3622588.8619310022"
                     " +units=m +a=6378137 +b=6356752.3142451802 +no_defs",
    "where_UL_lon": "1.46330151025667", "where_UL_lat": "55.8620871082498", "where_xscale": "1000", "where_yscale": "1000",
    "dataset1_data1_what_gain": "0.000999999931780621", "dataset1_data1_what_offset": "-0.000999999931780621",
    "dataset1_data1_what_nodata": "4294967295",
}
NODATA = 4294967295


def radar_tar(steps=range(0, 121, 5)) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for m in steps:
            body = str(m).encode()  # stands for the HDF5 file; _open_step is replaced below
            info = tarfile.TarInfo(f"composite_rv_20261025_0940_{m:03d}-hd5")
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


@pytest.fixture
def composite(monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("rasterio")
    # mrc-1880's launch point lies in row 953, column 651 of the 1200 x 1100 grid.
    def open_step(content):
        minutes = int(content)
        data = np.zeros((1200, 1100), dtype=np.uint32)
        data[953, 651] = 6 + minutes  # 0.005 mm at +0, rising
        data[0, 0] = NODATA
        return TAGS, data

    monkeypatch.setattr(dwd_radar, "_open_step", open_step)


def test_the_file_gives_the_wms_block(composite):
    blocks = dwd_radar.read_composite(radar_tar(), {"mrc": (47.99667, 11.34745), "edge": (55.86, 1.47)})
    mrc = blocks["mrc"]
    assert mrc["reference"] == REFERENCE.isoformat()
    assert [s["time"] for s in mrc["steps"]] == [(REFERENCE + timedelta(minutes=m)).isoformat() for m in range(0, 121, 15)]
    # 32-bit as DWD's WMS (raw 6 is 0.004999999888241291 mm in 5 minutes), then per hour.
    np = pytest.importorskip("numpy")
    gain, offset = np.float32(0.000999999931780621), np.float32(-0.000999999931780621)
    expected = [round(float(np.float32(6 + m) * gain + offset) * dwd_radar.PER_HOUR, 2) for m in range(0, 121, 15)]
    assert [s["mmPerHour"] for s in mrc["steps"]] == expected
    assert mrc["steps"][0]["mmPerHour"] == 0.06
    assert all(s["mmPerHour"] == 0.0 for s in blocks["edge"]["steps"])  # no data counts as no rain, as from the WMS


def test_a_file_without_all_steps_is_refused(composite):
    with pytest.raises(ValueError):
        dwd_radar.read_composite(radar_tar(range(0, 61, 5)), {"mrc": (47.99667, 11.34745)})


def test_without_the_file_the_wms_is_asked(monkeypatch):
    monkeypatch.delenv("RADAR_SOURCE", raising=False)

    async def no_file(client, points):
        raise httpx.ConnectError("offline")

    async def reading(client, lat, lon, time):
        return (time or REFERENCE), 0.2, REFERENCE

    monkeypatch.setattr(dwd_radar, "from_file", no_file)
    monkeypatch.setattr(dwd_radar, "_reading", reading)
    blocks = asyncio.run(dwd_radar.nowcasts({"a": (1, 1)}))
    assert blocks["a"]["steps"][0]["mmPerHour"] == 0.2
