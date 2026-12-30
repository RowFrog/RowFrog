"""ci_time_review.py (plan row 30): reads the limits from a workflow, the green
times from GitHub runs (a made-up fetch here), and flags tight and loose limits."""
import importlib.util
from pathlib import Path

import yaml

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
spec = importlib.util.spec_from_file_location("ci_time_review", SCRIPTS / "ci_time_review.py")
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)

WORKFLOW = yaml.safe_load("""
jobs:
  backend:
    runs-on: ubuntu-latest
    steps:
      - run: true
  ios:
    strategy:
      matrix:
        include:
          - name: fast
            unit_minutes: 20
          - name: slow
            unit_minutes: 30
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v7
      - name: Unit tests
        timeout-minutes: ${{ matrix.unit_minutes }}
        run: true
      - name: UI tests
        timeout-minutes: 40
        run: true
""")


def test_limits_fill_in_the_matrix_and_skip_jobs_without_limits():
    assert review.limits(WORKFLOW) == {
        ("ios (fast)", ""): 60, ("ios (fast)", "Unit tests"): 20, ("ios (fast)", "UI tests"): 40,
        ("ios (slow)", ""): 60, ("ios (slow)", "Unit tests"): 30, ("ios (slow)", "UI tests"): 40,
    }


def at(minute):
    return f"2026-12-04T10:{minute:02d}:00Z"


def fake_fetch(path):
    if path.endswith("per_page=2"):
        return {"workflow_runs": [{"id": 1}, {"id": 2}]}
    run = int(path.split("/runs/")[1].split("/")[0])
    unit_end = 10 if run == 1 else 18
    return {"jobs": [
        {"name": "ios (fast)", "conclusion": "success", "started_at": at(0), "completed_at": at(30),
         "steps": [{"name": "Unit tests", "conclusion": "success", "started_at": at(2), "completed_at": at(unit_end)},
                   {"name": "UI tests", "conclusion": "skipped", "started_at": None, "completed_at": None}]},
        # A red job never counts: its times say nothing about a good run.
        {"name": "ios (slow)", "conclusion": "failure", "started_at": at(0), "completed_at": at(59), "steps": []},
    ]}


def test_green_times_count_only_green_jobs_and_steps():
    times = review.green_times(fake_fetch, "ci.yml", 2)
    assert times == {("ios (fast)", ""): [30, 30], ("ios (fast)", "Unit tests"): [8, 16]}


def test_flags():
    assert review.flag(20, 12, 16) == "tight"
    assert review.flag(60, 15, 30) == "loose"
    assert review.flag(40, 20, 25) == "ok"


def test_report_and_main(monkeypatch, capsys, tmp_path):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(yaml.safe_dump(WORKFLOW))
    monkeypatch.setattr(review, "ROOT", tmp_path)
    assert review.main(["--runs", "2"], fetch=fake_fetch) == 0
    out = capsys.readouterr().out
    assert "| ios (fast) | Unit tests | 20 min | 2 | 12.0 min | 16.0 min | tight |" in out
    assert "| ios (fast) | (whole job) | 60 min | 2 | 30.0 min | 30.0 min | ok |" in out
    assert "| ios (slow) | UI tests | 40 min | 0 | - | - | no data |" in out


def test_no_limits(monkeypatch, capsys, tmp_path):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "plain.yml").write_text("jobs:\n  a:\n    steps:\n      - run: true\n")
    monkeypatch.setattr(review, "ROOT", tmp_path)
    assert review.main(["--workflow", "plain.yml"], fetch=fake_fetch) == 0
    assert "No time limits" in capsys.readouterr().out


def test_named_jobs_and_includes_built_at_run_time():
    """ci.yml names its iOS jobs "ios (${{ matrix.name }})", and the Intel
    fallback job builds its matrix at run time from ios_fallback_legs.py."""
    workflow = yaml.safe_load("""
jobs:
  ios-info:
    name: ios (${{ matrix.name }})
    strategy:
      matrix:
        include:
          - name: Xcode 26
            job_minutes: 50
    timeout-minutes: ${{ matrix.job_minutes }}
    steps: []
  ios-intel:
    name: ios (${{ matrix.name }})
    strategy:
      matrix:
        include: ${{ fromJSON(needs.ios-no-runner.outputs.legs) }}
    timeout-minutes: ${{ matrix.job_minutes }}
    steps:
      - name: Run the UI tests (taps in the app)
        timeout-minutes: ${{ matrix.ui_minutes }}
        run: true
""")
    found = review.limits(workflow)
    assert found[("ios (Xcode 26)", "")] == 50
    assert found[("ios (Xcode 26 on Intel)", "")] == 75
    assert found[("ios (Xcode 26 on Intel)", "Run the UI tests (taps in the app)")] == 40
    assert found[("ios (iOS 18 on Intel)", "")] == 60


def test_the_real_ci_workflow_reads():
    workflow = yaml.safe_load((review.ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert review.limits(workflow)
