"""The Mac's git hooks: inbox/main.bundle follows main's upstream (origin or pi), and the weekly
backup runs regardless (owner, 29 Nov 2026). Runs scripts/local/test-hooks-upstream.sh."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "local" / "test-hooks-upstream.sh"


@pytest.mark.skipif(not shutil.which("git") or not shutil.which("bash"), reason="needs git and bash")
def test_main_bundle_follows_upstream():
    r = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
