"""scripts/dwd_download.py (decision 0126), offline: a stand-in run store, no DWD requests."""

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from rowfrog import call_log, locations, source_status, timing  # noqa: E402
from rowfrog.sources import dwd_ladder, dwd_store, fog_inputs  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("dwd_download", ROOT / "scripts" / "dwd_download.py")
dwd_download = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dwd_download)

NOW = datetime(2026, 12, 20, 16, 50, tzinfo=UTC)
POINTS = [(47.9, 11.3), (47.7, 11.2)]


class FakeStore:
    """Every point in cell 0 (fog points in cell 1); a model is complete once filled."""

    def __init__(self):
        self.wanted: dict[str, list] = {}
        self.filled: list[tuple[str, datetime, int]] = []
        self.runs: dict[str, datetime] = {}

    def cells(self, model, lats, lons):
        return np.zeros(len(lats), dtype=np.int64)

    def want(self, model, cells):
        self.wanted.setdefault(model, []).append(len(cells))

    def newest_complete(self, model, vars, steps):
        return self.runs.get(model)

    def fill(self, files, client, budget_s=None):
        self.filled.append((files.model, files.run, tuple(files.vars)))
        self.runs[files.model] = files.run
        return dwd_store.Stats(requests=len(files.vars) * len(files.steps))


@pytest.fixture
def every_run_published(monkeypatch):
    """DWD has every run (HEAD answers yes), without a request."""
    from rowfrog.sources import icon_native

    monkeypatch.setattr(icon_native, "head_ok", lambda client, url: True)


@pytest.fixture
def fog_on(monkeypatch):
    monkeypatch.delenv("RW_FOG_INPUTS", raising=False)  # the Pi gate runs the tests with rowfrog.env loaded


def test_download_registers_every_point_then_fills_the_newest_runs(every_run_published, fog_on):
    store = FakeStore()
    lines = dwd_download.download(store, None, NOW, POINTS, budget=600)
    # The club points for all four models, the fog-inputs test's points for its two.
    assert store.wanted["icon-d2-ruc"] == [len(POINTS), len(fog_inputs.POINTS)]
    assert store.wanted["icon-eu"] == [len(POINTS)]
    ladder = [(m, r) for m, r, names in store.filled if names != tuple(fog_inputs.FIELDS)]
    assert ladder == [(m.name, dwd_ladder.runs_to_try(m, NOW)[0]) for m in dwd_ladder.MODELS]
    assert [line.split(":")[0] for line in lines[:4]] == [f"ladder {m.label}" for m in dwd_ladder.MODELS]
    assert all(line.startswith("fog inputs ") for line in lines[4:]) and len(lines) == 6


def test_fog_inputs_off_downloads_only_the_ladder(every_run_published, monkeypatch):
    monkeypatch.setenv("RW_FOG_INPUTS", "off")
    store = FakeStore()
    lines = dwd_download.download(store, None, NOW, POINTS, budget=600)
    assert len(lines) == 4 and not any("fog" in line for line in lines)
    assert store.wanted["icon-d2-ruc"] == [len(POINTS)]


def test_no_time_left_downloads_nothing(every_run_published, fog_on):
    store = FakeStore()
    lines = dwd_download.download(store, None, NOW, POINTS, budget=0)
    assert all("not looked at" in line for line in lines[:4])
    assert store.filled == []


def test_summary_counts_files_megabytes_and_failures():
    stats = dwd_store.Stats()
    stats.add("icon-d2-ruc", requests=3, nbytes=2_500_000)
    stats.add("icon-eu", requests=1, failed=1)
    line, failed = dwd_download.summary(stats)
    assert line == "dwd download: 4 files, 2.5 MB in, 1 failed; models icon-d2-ruc, icon-eu"
    assert failed
    assert dwd_download.summary(dwd_store.Stats()) == ("dwd download: 0 files, 0.0 MB in, 0 failed; models none", False)


def test_summary_says_when_the_store_is_full():
    stats = dwd_store.Stats(full=True)
    line, failed = dwd_download.summary(stats)
    assert line.endswith("; dwd store full: no space left, files not kept")
    assert failed, "a full store is a warning in the journal"


def test_summary_says_when_the_store_used_its_reserve():
    line, failed = dwd_download.summary(dwd_store.Stats(reserve_used=True))
    assert line.endswith("; dwd store reserve used: disk nearly full, free space")
    assert failed, "the reserve in use is a warning in the journal"


def test_club_points_once_each(monkeypatch):
    club = lambda lat, lon: SimpleNamespace(launch_point=SimpleNamespace(lat=lat, lon=lon))  # noqa: E731
    clubs = {"a": club(47.9, 11.3), "b": club(47.9, 11.3), "c": club(47.7, 11.2)}
    monkeypatch.setattr(locations, "load", lambda: SimpleNamespace(clubs=clubs))
    assert dwd_download.club_points() == POINTS


def test_budget_from_the_environment(monkeypatch):
    monkeypatch.delenv("RW_DWD_DOWNLOAD_BUDGET_S", raising=False)
    assert dwd_download.budget_s() == 600
    monkeypatch.setenv("RW_DWD_DOWNLOAD_BUDGET_S", "120")
    assert dwd_download.budget_s() == 120


@pytest.fixture
def records(monkeypatch):
    """The job's records stand in: what call_log.run_info got."""
    got = {}
    monkeypatch.setattr(source_status, "start", lambda job: got.setdefault("job", job))
    monkeypatch.setattr(source_status, "RECORDER", None)
    monkeypatch.setattr(timing, "start", lambda job, folder: None)
    monkeypatch.setattr(dwd_download.atexit, "register", lambda f: None)
    monkeypatch.setattr(call_log, "start", lambda job: None)
    monkeypatch.setattr(call_log, "finish", lambda: None)
    monkeypatch.setattr(call_log, "run_info", lambda status: got.setdefault("status", status))
    monkeypatch.setattr(dwd_download, "club_points", lambda: POINTS)
    monkeypatch.setattr(dwd_store, "totals", dwd_store.Stats())
    monkeypatch.delenv("RW_DWD_LADDER", raising=False)
    return got


def test_main_prints_the_lines_and_the_summary(records, monkeypatch, capsys):
    monkeypatch.setattr(dwd_download, "download", lambda store, client, now, points, budget: ["ladder ICON-D2-RUC: kept"])
    assert dwd_download.main() == 0
    out = capsys.readouterr()
    assert "  ladder ICON-D2-RUC: kept\n" in out.out and "  dwd download: 0 files" in out.out
    assert out.err == ""
    assert records == {"job": "dwd-download", "status": "ok"}


def test_main_warns_on_failed_downloads(records, monkeypatch, capsys):
    def failing(store, client, now, points, budget):
        dwd_store.totals.add("icon-eu", requests=2, failed=2)
        return []

    monkeypatch.setattr(dwd_download, "download", failing)
    assert dwd_download.main() == 0
    assert capsys.readouterr().err.startswith("WARNING: dwd download: 2 files, 0.0 MB in, 2 failed")


def test_main_fails_when_the_job_breaks(records, monkeypatch, capsys):
    def broken(store, client, now, points, budget):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(dwd_download, "download", broken)
    assert dwd_download.main() == 1
    assert "ERROR: dwd download failed: OSError" in capsys.readouterr().err
    assert records["status"] == "error"


def test_main_does_nothing_with_the_ladder_off(records, monkeypatch, capsys):
    monkeypatch.setenv("RW_DWD_LADDER", "off")
    monkeypatch.setattr(dwd_download, "download", lambda *a: pytest.fail("downloaded with the ladder off"))
    assert dwd_download.main() == 0
    assert "ladder off" in capsys.readouterr().out
    assert "job" not in records


def test_the_figures_go_into_the_timing_row(monkeypatch):
    got = {}
    monkeypatch.setattr(timing, "value", lambda name, number: got.__setitem__(name, number))
    stats = dwd_store.Stats()
    stats.add("icon-d2-ruc", requests=3, nbytes=2_500_000)
    stats.add("icon-eu", requests=1, failed=1)
    dwd_download.to_timing(stats)
    assert got == {"files": 4, "mb_in": 2.5, "failed": 1, "models": 2}
