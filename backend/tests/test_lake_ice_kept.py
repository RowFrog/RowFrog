"""Kept masks and read files of the satellite ice map give exactly the passes a fresh look gives."""

import copy
import random
from datetime import date

import pytest

np = pytest.importorskip("numpy")
rasterio = pytest.importorskip("rasterio")
affine = pytest.importorskip("affine")
httpx = pytest.importorskip("httpx")

from rowfrog.sources import lake_ice_satellite as ice  # noqa: E402

TODAY = date(2026, 12, 5)
# A small piece of the LIE250 grid (0.0025° pixels) over 9-13° E, 46-48° N.
GRID = affine.Affine(0.0025, 0.0, 8.99875, 0.0, -0.0025, 48.00125)
SHIFTED = affine.Affine(0.0025, 0.0, 8.99750, 0.0, -0.0025, 48.00250)


def wobbly_lake(rng, lon, lat, size, points):
    ring = []
    for k in range(points):
        a = 2 * np.pi * k / points
        r = size * (0.5 + rng.random())
        ring.append((lon + r * np.cos(a), lat + 0.6 * r * np.sin(a)))
    return ring + ring[:1]


def tif(seed, grid=GRID) -> bytes:
    rng = np.random.default_rng(seed)
    data = rng.choice(np.array([0, 1, 2, 3], dtype=np.uint8), size=(800, 1600))
    with rasterio.io.MemoryFile() as mem:
        with mem.open(driver="GTiff", width=1600, height=800, count=1, dtype="uint8", crs="EPSG:4326", transform=grid) as ds:
            ds.write(data, 1)
        return mem.read()


class Service:
    """The CDSE catalogue, token and download, answering from made-up files."""

    def __init__(self, files):
        self.files = files  # product id -> (day, tif bytes)
        self.downloads = 0
        self.tokens = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host.startswith("identity"):
            self.tokens += 1
            return httpx.Response(200, json={"access_token": "t"})
        if "Products(" in request.url.path:
            self.downloads += 1
            pid = request.url.path.split("Products(")[1].split(")")[0]
            return httpx.Response(200, content=self.files[pid][1])
        return httpx.Response(200, json={"value": [
            {"Id": pid, "ContentDate": {"Start": f"{day.isoformat()}T10:00:00.000Z"}} for pid, (day, _) in self.files.items()
        ]})


@pytest.fixture
def service(monkeypatch):
    def make(files):
        s = Service(files)
        real = httpx.Client
        monkeypatch.setattr(ice, "configured", lambda: True)
        monkeypatch.setenv("CDSE_CLIENT_ID", "id")
        monkeypatch.setenv("CDSE_CLIENT_SECRET", "secret")
        monkeypatch.delenv("CDSE_USERNAME", raising=False)
        monkeypatch.setattr(ice.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(s.handler)))
        return s
    return make


def lakes(seed=3):
    rng = random.Random(seed)
    return {f"lake-{i}": wobbly_lake(rng, 9.5 + rng.random() * 3, 46.4 + rng.random() * 1.2, 0.03 + rng.random() * 0.1, rng.randint(5, 200))
            for i in range(12)}


def test_a_second_look_reads_nothing_again_and_gives_the_same(service):
    files = {f"p{d}": (date(2026, 12, d), tif(d)) for d in (1, 2, 3, 4)}
    shores = lakes()
    s = service(files)
    fresh = ice.fetch(shores, TODAY)
    kept = ice.Kept()
    first = ice.fetch(shores, TODAY, kept)
    downloads = s.downloads
    again = ice.fetch(shores, TODAY, kept)
    assert len(fresh) >= 6 and all(len(v) == 4 for v in fresh.values())
    assert fresh == first == again
    assert all(p.classes == q.classes for lake in fresh for p, q in zip(fresh[lake], again[lake], strict=True))
    assert s.downloads == downloads  # nothing downloaded the second time
    assert len(kept.masks) == len(shores)


def test_a_new_day_and_a_new_grid_rebuild_only_what_changed(service):
    files = {f"p{d}": (date(2026, 12, d), tif(d)) for d in (1, 2, 3)}
    shores = lakes()
    s = service(files)
    kept = ice.Kept()
    ice.fetch(shores, TODAY, kept)
    masks = copy.deepcopy(kept.masks)
    # Day 1 drops out, day 4 comes on a shifted grid.
    del files["p1"]
    files["p4"] = (date(2026, 12, 4), tif(4, SHIFTED))
    before = s.downloads
    got = ice.fetch(shores, TODAY, kept)
    assert got == ice.fetch(shores, TODAY)
    assert s.downloads - before == 1 + 3  # only day 4 with kept; the fresh look reads all three
    assert set(kept.reads) == {"p2", "p3", "p4"}
    assert kept.masks != masks  # the shifted grid made new masks


def test_a_changed_outline_reads_the_files_again(service):
    files = {"p1": (date(2026, 12, 1), tif(1))}
    shores = lakes()
    s = service(files)
    kept = ice.Kept()
    ice.fetch(shores, TODAY, kept)
    shores["lake-0"] = shores["lake-0"][:-3] + shores["lake-0"][:1]
    before = s.downloads
    assert ice.fetch(shores, TODAY, kept) == ice.fetch(shores, TODAY)
    assert s.downloads - before == 2


def test_the_log_line_says_what_was_kept_and_why_masks_were_rebuilt(service):
    files = {"p1": (date(2026, 12, 1), tif(1))}
    shores = lakes()
    service(files)
    kept = ice.Kept()
    ice.fetch(shores, TODAY, kept)
    masks = len(kept.masks)
    assert ice.look_line() == f"ice masks: {masks} of {masks} rebuilt (new {masks}) · files 1 read, 0 reused"
    ice.fetch(shores, TODAY, kept)
    assert ice.look_line() == "ice masks: all 0 kept · files 0 read, 1 reused"  # the file itself was kept
    shores["lake-0"] = shores["lake-0"][:-3] + shores["lake-0"][:1]
    ice.fetch(shores, TODAY, kept)
    assert ice.look_line() == f"ice masks: 1 of {masks} rebuilt (outline 1) · files 1 read, 0 reused"
    files["p2"] = (date(2026, 12, 2), tif(2, SHIFTED))
    ice.fetch(shores, TODAY, kept)
    line = ice.look_line()
    assert line.startswith("ice masks: ") and "grid " in line and "files 1 read, 1 reused" in line
    ice.look.clear()
    assert ice.look_line() is None
