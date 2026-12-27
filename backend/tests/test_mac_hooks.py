"""The Mac's git hooks: inbox/main.bundle follows main's upstream (origin or pi), and the weekly
backup runs regardless (owner, 29 Nov 2026). Runs scripts/local/test-hooks-upstream.sh.

The script must never touch the repository it is called from: on 29 Nov 2026 the Pi's follow.sh
ran these tests with GIT_DIR set to its mirror, and the script's git commands changed the mirror's
config. So the script drops every GIT_* variable, this file strips them too, and the second test
points GIT_DIR at a decoy repository and checks it is untouched."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "local" / "test-hooks-upstream.sh"
needs_git = pytest.mark.skipif(not shutil.which("git") or not shutil.which("bash"), reason="needs git and bash")


def clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def snapshot(git_dir):
    """Config and all refs of a repository, to see whether anything changed."""
    def git(*args):
        return subprocess.run(["git", f"--git-dir={git_dir}", *args], capture_output=True, text=True,
                              env=clean_env()).stdout
    return (git_dir / "config").read_text(), git("for-each-ref"), git("rev-parse", "HEAD")


@pytest.fixture(scope="module")
def decoy_run(tmp_path_factory):
    """One run of the script with GIT_DIR pointing at a decoy repository: the script takes about 10 s
    (fixed waits for the background hook), so both tests share it. The script drops every GIT_*
    variable, so this run tests the hooks as a run without GIT_DIR would."""
    tmp_path = tmp_path_factory.mktemp("hooks")
    decoy = tmp_path / "decoy.git"
    env = clean_env()
    subprocess.run(["git", "init", "-q", "--bare", str(decoy)], check=True, env=env)
    before = snapshot(decoy)
    env = {**env, "GIT_DIR": str(decoy), "GIT_WORK_TREE": str(tmp_path)}
    r = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, timeout=180, env=env)
    return r, before, snapshot(decoy)


@needs_git
def test_main_bundle_follows_upstream(decoy_run):
    r, _, _ = decoy_run
    assert r.returncode == 0, r.stdout + r.stderr


@needs_git
def test_script_never_touches_the_callers_repository(decoy_run):
    r, before, after = decoy_run
    assert r.returncode == 0, r.stdout + r.stderr
    assert after == before
