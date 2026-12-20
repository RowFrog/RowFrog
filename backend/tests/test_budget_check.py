"""budget_check.main, offline: the usage counter, Cloudflare and the call log are stand-ins."""

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rowfrog import call_log, cloudflare_usage, published_sizes, source_status, timing, usage

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("budget_check", ROOT / "scripts" / "budget_check.py")
budget_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(budget_check)


@pytest.fixture
def offline(monkeypatch):
    """Every outside call answers from here; returns what the run sent to the Costs page."""
    sent = {}
    today = datetime.now(UTC).date().isoformat()
    monkeypatch.setattr(source_status, "start", lambda job: None)
    monkeypatch.setattr(source_status, "RECORDER", None)
    monkeypatch.setattr(timing, "start", lambda job, folder: None)
    monkeypatch.setattr(budget_check.atexit, "register", lambda f: None)
    for name in ("start", "finish"):
        monkeypatch.setattr(call_log, name, lambda *a, **k: None)
    monkeypatch.setattr(call_log, "run_info", lambda *a, **k: sent.setdefault("run_info", (a, k)))
    monkeypatch.setattr(call_log, "recent_entries", lambda folder, day: [])
    monkeypatch.setattr(call_log, "folder", lambda: None)
    monkeypatch.setattr(usage, "budget", lambda days=35: [{"day": today, "service": "open-meteo", "job": "publish", "calls": 100}])
    monkeypatch.setattr(usage, "calls", lambda days=8: None)
    monkeypatch.setattr(usage, "report_budget", lambda body: sent.setdefault("budget", body))
    monkeypatch.setattr(usage, "report_lines", lambda body: sent.setdefault("lines", body))
    monkeypatch.setattr(cloudflare_usage, "daily", lambda day: [])
    monkeypatch.setattr(cloudflare_usage, "r2_daily", lambda day: None)
    monkeypatch.setattr(cloudflare_usage, "r2_storage", lambda day: None)
    monkeypatch.setattr(cloudflare_usage, "app_requests", lambda day: None)
    monkeypatch.setattr(published_sizes, "folder", lambda: None)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return sent


def test_a_run_writes_the_report_its_data_and_the_costs_page_copy(tmp_path, monkeypatch, offline):
    monkeypatch.setattr(budget_check.sys, "argv", ["budget_check.py", str(tmp_path / "out.md")])
    # R2's figures could not be read: a warning, so the run says something needs attention.
    assert budget_check.main() == 2
    text = (tmp_path / "out.md").read_text(encoding="utf-8")
    assert "R2 figures could not be read" in text
    data = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert "open-meteo" in data["daily"]
    assert offline["budget"]["markdown"] + "\n" == text and offline["budget"]["summary"] == data
    assert (tmp_path / "call_costs_latest.json").exists()
    assert offline["run_info"][1] == {"level": "warn"}


def test_without_the_usage_counter_only_the_warning_is_written(tmp_path, monkeypatch, offline):
    monkeypatch.setattr(usage, "budget", lambda days=35: None)
    monkeypatch.setattr(budget_check.sys, "argv", ["budget_check.py", str(tmp_path / "out.md")])
    assert budget_check.main() == 2
    assert "The usage counter did not answer" in (tmp_path / "out.md").read_text(encoding="utf-8")
    assert "daily" not in json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert "budget" not in offline
