"""Raw lowest-layer values kept for computing visibility ourselves (fog_inputs, decision 0107). Offline: a fake run store."""

import gzip
import json
from datetime import datetime, timezone

import pytest

np = pytest.importorskip("numpy")

from rowfrog.sources import dwd_ladder as dl  # noqa: E402
from rowfrog.sources import fog_inputs as fi  # noqa: E402

NOW = datetime(2026, 12, 12, 14, 20, tzinfo=timezone.utc)
RUC_RUN = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
RUC_OFF_HOUR = datetime(2026, 12, 12, 13, tzinfo=timezone.utc)
D2_RUN = datetime(2026, 12, 12, 9, tzinfo=timezone.utc)


class Store:
    """Keeps (model, run, var, step) -> values; the ladder's own fields are always there."""

    def __init__(self, served=None, missing_fields=False):
        self.served = served if served is not None else {"icon-d2-ruc": RUC_RUN, "icon-d2": D2_RUN}
        self.missing_fields = missing_fields
        self.wanted, self.fills, self.gets = {}, [], []

    def cells(self, model, lats, lons):
        return np.arange(len(lats))

    def want(self, model, cells):
        self.wanted[model] = cells

    def newest_complete(self, model, vars, steps):
        assert vars == list(dl.BY_NAME[model].variables)  # only ever asked for the ladder's run
        return self.served.get(model)

    def fill(self, model, run, vars, steps, client, budget_s=None):
        self.fills.append((model, run, tuple(vars), tuple(steps)))
        return {"requests": len(vars) * len(steps)}

    def missing(self, model, run, vars, steps):
        return [(v, s) for v in vars for s in steps] if self.missing_fields else []

    def get(self, model, run, var, step, cells):
        self.gets.append(var)
        value = {"QC": 2.5e-4, "PS": 95123.4, "TD_2M": 272.15, "RELHUM_2M": 99.0}.get(var.split("/")[0], 1.0)
        out = np.full(len(cells), value, dtype=np.float32)
        out[-1] = np.nan  # a point outside the model
        return out


@pytest.fixture
def where(tmp_path, monkeypatch):
    monkeypatch.setenv("RW_FOG_INPUTS_DIR", str(tmp_path))
    return tmp_path


def test_lowest_layer_paths_build_dwd_urls():
    from rowfrog.sources import icon_native

    url = icon_native.url("icon-d2-ruc", fi.FIELDS[0], RUC_RUN, 3)
    assert url.endswith("icon-d2-ruc/p/QC/lvt1/150/lv1/63/r/2026-12-12T12:00/s/PT003H00M.grib2")
    assert fi.layer("QG", 65) in fi.FIELDS and len(fi.FIELDS) == 18


def test_register_keeps_every_test_point_in_both_models():
    store = Store()
    fi.register(store)
    assert set(store.wanted) == {"icon-d2-ruc", "icon-d2"}
    assert all(len(c) == len(fi.POINTS) for c in store.wanted.values())


def test_refresh_fills_only_the_run_the_ladder_serves():
    store = Store(served={"icon-d2-ruc": RUC_RUN})
    lines = fi.refresh(store, client=None, budget=60)
    assert store.fills == [("icon-d2-ruc", RUC_RUN, fi.FIELDS, tuple(dl.steps(dl.BY_NAME["icon-d2-ruc"])))]
    assert lines[1] == "icon-d2: no run to keep now"


def test_only_every_third_ruc_run_is_kept():
    store = Store(served={"icon-d2-ruc": RUC_OFF_HOUR, "icon-d2": D2_RUN})
    fi.refresh(store, client=None, budget=60)
    assert [f[0] for f in store.fills] == ["icon-d2"]


def test_refresh_stops_when_the_budget_is_used():
    store = Store()
    lines = fi.refresh(store, client=None, budget=0)
    assert store.fills == [] and all("time budget used" in line for line in lines)


def test_log_writes_each_run_once_with_rounded_values(where):
    store = Store()
    assert fi.log(store, NOW) == ["icon-d2-ruc 12 12 UTC written", "icon-d2 12 09 UTC written"]
    assert fi.log(store, NOW) == []  # remembered
    with gzip.open(where / "inputs_2026-12.jsonl.gz", "rt") as f:
        rows = [json.loads(line) for line in f]
    ruc, d2 = rows
    assert ruc["model"] == "icon-d2-ruc" and ruc["steps"] == list(range(1, 28))
    assert d2["steps"][0] == 26 and d2["steps"][-1] == 48
    assert ruc["points"][0] == "01262" and len(ruc["points"]) == len(fi.POINTS)
    layers = {f"{h}_{n}" for h in ("QC", "QI", "QR", "QS", "QG") for n in (63, 64, 65)}
    assert set(ruc["fields"]) == layers | {"CLC_65", "PS", "TD_2M", "T_2M", "RELHUM_2M", "U_10M", "V_10M", "CLCL"}
    first_hour = ruc["fields"]["QC_65"][0]
    assert first_hour[0] == 0.00025 and first_hour[-1] is None
    assert ruc["fields"]["PS"][0][0] == 95100.0  # three significant digits


def test_log_waits_while_a_field_is_missing_and_downloads_nothing(where):
    store = Store(missing_fields=True)
    assert fi.log(store, NOW) == []
    assert store.gets == []  # the store's get would download what is missing
    assert not (where / "inputs_2026-12.jsonl.gz").exists()


def test_off_switch(monkeypatch):
    monkeypatch.setenv("RW_FOG_INPUTS", "off")
    assert not fi.on()
    monkeypatch.setenv("RW_FOG_INPUTS", "on")
    assert fi.on()


def test_stations_are_unique_and_in_the_icon_d2_area():
    ids = [p[0] for p in fi.POINTS]
    assert len(ids) == len(set(ids)) == 25
    # all in southern Germany, well inside the ICON-D2 area
    assert all(46 < p[2] < 55 and 5 < p[3] < 16 for p in fi.POINTS)


def test_the_real_run_store_keeps_layer_paths_beside_the_ladder_files(tmp_path, monkeypatch):
    """A field name with slashes is a folder path in the store; runs() and missing() still work."""
    from rowfrog.sources import dwd_store

    monkeypatch.setenv("RW_DWD_STORE_DIR", str(tmp_path))
    cells = np.array([3, 7])
    dwd_store.want("icon-d2", cells)
    stored = dwd_store._prepare_run("icon-d2", D2_RUN)
    for step in (26, 27):
        dwd_store._save(dwd_store._file("icon-d2", D2_RUN, fi.FIELDS[0], step), np.array([1e-4, 2e-4], dtype=np.float32))
    assert dwd_store.runs("icon-d2") == [D2_RUN]
    assert dwd_store.missing("icon-d2", D2_RUN, [fi.FIELDS[0]], [26, 27]) == []
    assert dwd_store.missing("icon-d2", D2_RUN, [fi.FIELDS[0]], [28]) == [(fi.FIELDS[0], 28)]
    got = dwd_store.get("icon-d2", D2_RUN, fi.FIELDS[0], 27, np.array([7]))
    assert list(stored) == [3, 7] and abs(float(got[0]) - 2e-4) < 1e-9
