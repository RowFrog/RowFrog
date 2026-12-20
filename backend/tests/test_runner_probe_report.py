"""runner_probe_report.py (plan row 26): the info jobs on Intel next to Apple
Silicon, from GitHub's job list (a made-up fetch here)."""
import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "probes"
spec = importlib.util.spec_from_file_location("runner_probe_report", SCRIPTS / "runner_probe_report.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def at(minute):
    return f"2026-12-07T10:{minute:02d}:00Z"


def job(name, labels, conclusion, minutes, runner="GitHub Actions 1"):
    """A job as the API lists it; minutes = (created, started, done) past 10:00, None when it never started or ended."""
    created, started, done = minutes
    return {"name": name, "labels": labels, "conclusion": conclusion, "runner_name": runner,
            "created_at": at(created), "started_at": at(started) if started is not None else None,
            "completed_at": at(done) if done is not None else None}


JOBS = {
    1: [job("ios (Xcode 26)", ["macos-26-intel"], "success", (0, 2, 40)),
        job("ios (iOS 18)", ["macos-15-intel"], "failure", (0, 1, 30)),
        job("ios (newest Xcode)", ["xcode-27"], "success", (0, 1, 20)),
        job("backend", ["ubuntu-latest"], "success", (0, 0, 2))],
    2: [job("ios (Xcode 26)", ["macos-26"], "success", (0, 10, 30)),
        job("ios (iOS 18)", ["macos-15"], "cancelled", (0, None, None), runner=""),
        job("ios (Xcode 26)", ["macos-26"], "skipped", (0, None, None))],
}


def fake_fetch(path):
    if "/workflows/ci.yml/runs" in path:
        return {"workflow_runs": [{"id": 1}, {"id": 2}]}
    return {"jobs": JOBS[int(path.split("/runs/")[1].split("/")[0])]}


def test_runner_kind_from_labels():
    assert probe.kind(["macos-26-intel"]) == "Intel"
    assert probe.kind(["macos-15"]) == "Apple Silicon"


def test_collect_keeps_only_the_info_jobs_and_sorts_by_runner():
    found = probe.collect(fake_fetch, "2026-12-07")
    assert set(found) == {("ios (Xcode 26)", "Intel"), ("ios (iOS 18)", "Intel"),
                          ("ios (Xcode 26)", "Apple Silicon"), ("ios (iOS 18)", "Apple Silicon")}
    assert found[("ios (Xcode 26)", "Apple Silicon")] == [{"conclusion": "success", "no_runner": False, "wait": 10.0, "took": 20.0}]
    assert found[("ios (iOS 18)", "Apple Silicon")][0]["no_runner"] is True


def test_report_and_main(capsys):
    assert probe.main(["--since", "2026-12-07"], fetch=fake_fetch) == 0
    out = capsys.readouterr().out
    assert "| ios (Xcode 26) | Apple Silicon | 1 | 1 | 0 | 0 (0) | 10.0 / 10.0 | 20.0 / 20.0 |" in out
    assert "| ios (iOS 18) | Apple Silicon | 1 | 0 | 0 | 1 (1) | - | - |" in out
    assert "| ios (iOS 18) | Intel | 1 | 0 | 1 | 0 (0) | 1.0 / 1.0 | 29.0 / 29.0 |" in out
