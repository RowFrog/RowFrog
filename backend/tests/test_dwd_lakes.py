"""Lake views from the DWD ladder, shadow (rowfrog/dwd_lakes.py, decision 0127), offline: a stand-in run store."""

import importlib.util
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from rowfrog import dwd_lakes, lake_view  # noqa: E402
from rowfrog.sources import dwd_ladder, fog_blend  # noqa: E402
from rowfrog.sources.open_meteo import ForecastHour  # noqa: E402

from .test_dwd_ladder import RUNS, FakeStore, flat  # noqa: E402

NOW = datetime(2026, 12, 5, 10, 20, tzinfo=UTC)
# A square lake of about 3 x 3 km near Starnberg.
RING = [(11.30, 47.90), (11.34, 47.90), (11.34, 47.927), (11.30, 47.927), (11.30, 47.90)]


@pytest.fixture
def store_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RW_DWD_STORE_DIR", str(tmp_path / "dwd"))
    monkeypatch.setenv("RW_DWD_LAKES", "shadow")
    return tmp_path / "dwd"


class KeptStore(FakeStore):
    """The ladder's stand-in store, plus the cells kept so far (cell 0 for every point)."""

    def __init__(self, kept=True):
        super().__init__(dict(RUNS))
        del self.wanted  # FakeStore's record of want(); here wanted() is the store's own query
        self.registered: dict[str, np.ndarray] = {}
        self.kept = np.array([0] if kept else [], dtype=np.int64)
        self.values: dict[tuple[str, int], dict] = {}

    def want(self, model, cells):
        self.registered[model] = cells

    def get(self, file, cells):
        """FakeStore's values, worked out once per model (FakeStore builds every variable for each file)."""
        key = (file.model, len(cells))
        if key not in self.values:
            self.values[key] = flat(dwd_ladder.BY_NAME[file.model], len(cells))
        return self.values[key][file.var][file.step]

    def wanted(self, model):
        return self.kept


def hour(t: datetime, humidity_pct: float | None = None) -> ForecastHour:
    return ForecastHour(t, None, None, None, None, None, None, None, None, None, None, humidity_pct=humidity_pct)


def grid():
    return lake_view.build_grid([RING], target_cells=60)


def test_points_are_only_ever_added(store_dir):
    assert dwd_lakes.save_points([(47.9, 11.3), (47.91, 11.31)]) == 2
    assert dwd_lakes.save_points([(47.91, 11.31), (47.92, 11.32)]) == 1, "only the new point"
    assert dwd_lakes.save_points([(47.9, 11.3)]) == 0
    assert dwd_lakes.load_points() == [(47.9, 11.3), (47.91, 11.31), (47.92, 11.32)]


def test_register_puts_the_saved_points_into_every_model(store_dir):
    store = KeptStore()
    assert dwd_lakes.register(store) == 0, "nothing saved yet"
    dwd_lakes.save_points([(47.9, 11.3), (47.91, 11.31)])
    assert dwd_lakes.register(store) == 2
    assert sorted(store.registered) == sorted(m.name for m in dwd_ladder.MODELS)


def test_register_does_nothing_when_off(store_dir, monkeypatch):
    dwd_lakes.save_points([(47.9, 11.3)])
    monkeypatch.setenv("RW_DWD_LAKES", "off")
    store = KeptStore()
    assert dwd_lakes.register(store) == 0
    assert store.registered == {}


def test_kept_only_when_the_store_keeps_the_cells():
    assert dwd_lakes.kept(KeptStore(kept=True), [(47.9, 11.3)])
    assert not dwd_lakes.kept(KeptStore(kept=False), [(47.9, 11.3)])


def test_light_lakes_used_first_then_the_others_in_turn():
    ids = [f"lake:{c}" for c in "abcdef"]
    first = dwd_lakes.pick_light_lakes(ids, {"lake:f"}, NOW.replace(hour=0, minute=0), count=3)
    later = dwd_lakes.pick_light_lakes(ids, {"lake:f"}, NOW.replace(hour=0, minute=30), count=3)
    assert first == {"lake:f", "lake:a", "lake:b"}
    assert later == {"lake:f", "lake:c", "lake:d"}, "the next half hour takes the next lakes"
    assert dwd_lakes.pick_light_lakes(ids, set(ids), NOW, count=2) == {"lake:a", "lake:b"}


def test_fog_from_the_kept_ifs_series_without_asking(monkeypatch):
    def no_call(*a, **k):
        raise AssertionError("the shadow must not ask Open-Meteo")

    monkeypatch.setattr(fog_blend, "fetch_ifs", no_call)
    h = hour(NOW.replace(minute=0), humidity_pct=95.0)
    monkeypatch.setattr(fog_blend, "CACHE", {fog_blend.key((47.9, 11.3)): (NOW, {h.time: 200.0})})
    kept, alone = dwd_lakes.with_fog([(47.9, 11.3), (48.0, 11.0)], [[h], [h]])
    humid = fog_blend.from_humidity(95.0)
    assert kept[0].visibility_m == fog_blend.blend(200.0, humid), "blend with the kept IFS"
    assert alone[0].visibility_m == fog_blend.blend(None, humid), "humidity alone where no IFS series is kept"


def test_shadow_compares_the_same_weather_as_the_same():
    g = grid()
    store = KeptStore()
    points = [(lat, lon) for lon, lat in g.samples]
    ladder, _ = dwd_lakes.ladder_weather(store, points, NOW)
    lake = dwd_lakes.Lake("lake:square", g, dwd_lakes.with_fog(points, ladder))
    row = dwd_lakes.shadow(store, [lake], {"lake:square"}, NOW)
    assert row["lakes"] == 1 and row["points"] == len(points)
    assert row["light lakes"] == 1
    assert set(row["lights"]) == {"0-27", "27-48", "48-78"}
    for band in row["lights"].values():
        assert band["same"] == band["cell_hours"] > 0
    assert row["vs open-meteo"]["0-27"]["wind"] == 0
    assert "none" not in row["coverage"], "every hour to 78 h has a model"
    assert "100.0 % of" in dwd_lakes.line(row)


def test_shadow_counts_changed_lights():
    g = grid()
    store = KeptStore()
    points = [(lat, lon) for lon, lat in g.samples]
    ladder, _ = dwd_lakes.ladder_weather(store, points, NOW)
    stormy = [[replace(h, wind_speed_ms=15.0, wind_gust_ms=25.0) for h in hours] for hours in ladder]
    row = dwd_lakes.shadow(store, [dwd_lakes.Lake("lake:square", g, stormy)], {"lake:square"}, NOW)
    near = row["lights"]["0-27"]
    assert near["om_red"] == near["cell_hours"], "Open-Meteo's storm makes every cell red"
    assert near["same"] < near["cell_hours"]
    changed = near["cell_hours"] - near["same"]
    assert near["wind_waves"] == near["om_worse"] == changed, "wind changed them, and Open-Meteo is the worse one"
    assert near["fog"] == near["storm_rain"] == near["dwd_worse"] == 0
    every = sum(c["cell_hours"] - c["same"] for c in row["lights"].values())
    assert f"(changed: fog 0, storm_rain 0, wind_waves {every})" in dwd_lakes.line(row)


def _changed_by(**fields):
    g = grid()
    store = KeptStore()
    points = [(lat, lon) for lon, lat in g.samples]
    ladder, _ = dwd_lakes.ladder_weather(store, points, NOW)
    calm = [[replace(h, wind_speed_ms=1.0, wind_gust_ms=2.0, visibility_m=20000.0) for h in hours] for hours in ladder]
    om = [[replace(h, **fields) for h in hours] for hours in calm]
    lights = dwd_lakes.LightCount()
    lights.add(g, om, calm, NOW)
    near = lights.bands()["0-27"]
    assert near["same"] < near["cell_hours"], "the field changes the lights"
    return near


@pytest.mark.parametrize(
    ("fields", "cause"),
    [
        ({"visibility_m": 50.0}, "fog"),
        ({"cape_jkg": 3000.0, "weather_code": 95, "precipitation_mm": 8.0}, "storm_rain"),
        ({"wind_speed_ms": 15.0, "wind_gust_ms": 25.0}, "wind_waves"),
    ],
)
def test_changed_lights_are_put_down_to_their_cause(fields, cause):
    near = _changed_by(**fields)
    changed = near["cell_hours"] - near["same"]
    assert near[cause] == changed
    assert sum(near[c] for c in dwd_lakes.CAUSES) == changed


def test_with_fields_takes_only_the_named_fields_at_the_same_hour():
    t = NOW.replace(minute=0)
    mine = [[replace(hour(t), visibility_m=9000.0, wind_speed_ms=3.0), replace(hour(t + timedelta(hours=1)), visibility_m=9000.0)]]
    theirs = [[replace(hour(t), visibility_m=100.0, wind_speed_ms=9.0)]]
    out = dwd_lakes.with_fields(mine, theirs, ("visibility_m",))
    assert out[0][0].visibility_m == 100.0 and out[0][0].wind_speed_ms == 3.0
    assert out[0][1].visibility_m == 9000.0, "no such hour in theirs"


def test_no_lights_without_light_lakes():
    g = grid()
    store = KeptStore()
    points = [(lat, lon) for lon, lat in g.samples]
    ladder, _ = dwd_lakes.ladder_weather(store, points, NOW)
    row = dwd_lakes.shadow(store, [dwd_lakes.Lake("lake:square", g, ladder)], set(), NOW)
    assert row["lights"] == {} and "no lights compared" in dwd_lakes.line(row)


def test_from_now_drops_past_hours():
    hours = [hour(NOW.replace(minute=0) + timedelta(hours=k)) for k in range(-2, 100)]
    out = dwd_lakes.from_now([hours], NOW)[0]
    assert out[0].time == NOW.replace(minute=0) and len(out) == dwd_lakes.HOURS


# ---- the publisher's step (scripts/publish_static.py) -------------------------

_spec = importlib.util.spec_from_file_location("publish_static", Path(__file__).resolve().parents[2] / "scripts" / "publish_static.py")
publish = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish)


@pytest.fixture
def plan(store_dir, monkeypatch):
    from rowfrog import api

    g = grid()
    monkeypatch.setenv("RW_DWD_LADDER", "on")
    monkeypatch.setattr(api, "lake_grid", lambda lake_id, rings: g)
    monkeypatch.setattr(publish.outlines, "load", lambda lake_id: [RING])
    monkeypatch.setattr(publish.this_run, "counts", publish.RunCounts())
    store = KeptStore()
    points = [(lat, lon) for lon, lat in g.samples]
    weather, _ = dwd_lakes.ladder_weather(store, points, NOW)
    state = SimpleNamespace(lakes={"lake:square": (NOW, len(points), weather)})
    return SimpleNamespace(now=NOW, state=state, all_lakes=["lake:square"], used_lakes=set()), store


def test_publisher_saves_the_points_and_waits_for_the_store(plan, capsys):
    p, store = plan
    publish.this_run.counts.lakes["lake:square"] = "fresh"
    assert publish._dwd_lakes_row(p, dwd_lakes, store) is None
    assert "does not keep the lake cells yet" in capsys.readouterr().out
    assert len(dwd_lakes.load_points()) == len(p.state.lakes["lake:square"][2])


def test_publisher_compares_new_lakes(plan):
    p, store = plan
    dwd_lakes.save_points([(lat, lon) for lon, lat in grid().samples])
    publish.this_run.counts.lakes["lake:square"] = "fresh"
    row = publish._dwd_lakes_row(p, dwd_lakes, store)
    assert row["lakes"] == 1 and row["light lakes"] == 1


def test_publisher_has_nothing_to_compare_without_new_lake_weather(plan, capsys):
    p, store = plan
    publish.this_run.counts.lakes["lake:square"] = "kept"
    assert publish._dwd_lakes_row(p, dwd_lakes, store) is None
    assert "no new lake weather" in capsys.readouterr().out


def test_publisher_writes_the_row_as_a_json_line(plan, tmp_path, monkeypatch, capsys):
    p, _ = plan
    row = {"lakes": 1, "points": 4, "seconds": 2.0, "cpu_s": 1.5, "lights": {}, "light lakes": 0}
    monkeypatch.setattr(publish, "_dwd_lakes_row", lambda plan, mod, store: row)
    publish.dwd_lakes_shadow(p, tmp_path / "dwd_lakes")
    assert "dwd lakes shadow: 1 lakes, 4 points" in capsys.readouterr().out
    assert (tmp_path / "dwd_lakes" / "compare_2026-12.jsonl").read_text().count("\n") == 1


def test_publisher_shadow_never_stops_the_run(plan, monkeypatch, capsys):
    p, _ = plan

    def broken(plan, mod, store):
        raise ValueError("bad file")

    monkeypatch.setattr(publish, "_dwd_lakes_row", broken)
    publish.dwd_lakes_shadow(p, None)
    assert "dwd lakes shadow failed: ValueError: bad file" in capsys.readouterr().out


def test_publisher_shadow_off(plan, monkeypatch, capsys):
    p, _ = plan
    monkeypatch.setenv("RW_DWD_LAKES", "off")
    monkeypatch.setattr(publish, "_dwd_lakes_row", lambda *a: pytest.fail("must not run"))
    publish.dwd_lakes_shadow(p, None)
    assert capsys.readouterr().out == ""


def test_publisher_ladder_step_registers_the_saved_lake_points(store_dir):
    dwd_lakes.save_points([(47.9, 11.3)])
    store = KeptStore()
    publish._dwd_lakes_register(store)
    assert len(store.registered) == len(dwd_ladder.MODELS)
