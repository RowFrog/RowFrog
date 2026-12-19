"""ios_fallback_legs.py (decision 0122): an info job that found no Apple Silicon
runner gets an Intel twin; nothing else does."""
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ios_fallback_legs", ROOT / "scripts" / "ios_fallback_legs.py")
fallback = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fallback)


def job(name, conclusion, runner="GitHub Actions 1"):
    return {"name": name, "conclusion": conclusion, "runner_name": runner}


def test_only_jobs_without_a_runner_fall_back():
    jobs = [job("ios (Xcode 26)", "cancelled", runner=""),
            job("ios (iOS 18)", "success"),
            job("ios (newest Xcode)", "cancelled", runner=None),
            job("backend", "success")]
    assert [leg["name"] for leg in fallback.legs(jobs)] == ["Xcode 26 on Intel"]


def test_a_cancel_after_a_runner_took_the_job_is_no_fallback():
    # Cancelled by a newer push or by hand while running: a runner had the job.
    assert fallback.legs([job("ios (iOS 18)", "cancelled")]) == []
    assert fallback.legs([job("ios (iOS 18)", "failure", runner="")]) == []


def test_a_leg_carries_the_intel_runner_and_limits():
    (leg,) = fallback.legs([job("ios (iOS 18)", "cancelled", runner="")])
    assert leg == {"name": "iOS 18 on Intel", "decides": False, "runner": "macos-15-intel", "ios": "18",
                   "unit_minutes": 25, "job_minutes": 60, "ui_minutes": 30}


def test_main_writes_the_output_line_and_a_warning(tmp_path, capsys):
    out = tmp_path / "output"
    env = {"GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "5", "GITHUB_RUN_ATTEMPT": "2", "GITHUB_OUTPUT": str(out)}
    asked = []

    def fetch(path):
        asked.append(path)
        return {"jobs": [job("ios (Xcode 26)", "cancelled", runner=""), job("ios (iOS 18)", "cancelled", runner="")]}

    assert fallback.main(fetch=fetch, env=env) == 0
    assert asked == ["repos/o/r/actions/runs/5/attempts/2/jobs?per_page=100"]
    line = out.read_text()
    assert line.startswith("legs=") and line.endswith("\n")
    assert [leg["name"] for leg in json.loads(line[5:])] == ["Xcode 26 on Intel", "iOS 18 on Intel"]
    warnings = capsys.readouterr().out.splitlines()
    assert warnings == [f"::warning::{name}: no Apple Silicon runner within 15 minutes, so it runs on Intel. "
                        "Ask the owner before merging." for name in ("Xcode 26", "iOS 18")]


def test_main_without_output_file_prints_an_empty_list(capsys):
    env = {"GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "5", "GITHUB_RUN_ATTEMPT": "1"}
    assert fallback.main(fetch=lambda path: {"jobs": [job("ios (Xcode 26)", "success")]}, env=env) == 0
    assert capsys.readouterr().out == "legs=[]\n"


def test_every_info_job_in_ci_has_an_intel_twin():
    """The info legs in ci.yml (job ios-info) and INTEL name the same jobs with the same limits."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    info = ci.split("\n  ios-info:\n", 1)[1].split("\n  ios-no-runner:\n", 1)[0]
    legs = re.findall(r"- name: (.+)\n\s+runner: (\S+)\n\s+ios: \"(\d+)\"\n\s+decides: false\n"
                      r"\s+unit_minutes: (\d+)\n\s+job_minutes: (\d+)\n\s+ui_minutes: (\d+)", info)
    assert {name for name, *_ in legs} == set(fallback.INTEL)
    for name, runner, ios, unit, whole, ui in legs:
        assert not runner.endswith("-intel")
        intel = fallback.INTEL[name]
        assert (ios, int(unit), int(whole), int(ui)) == (intel["ios"], intel["unit_minutes"],
                                                         intel["job_minutes"], intel["ui_minutes"])
