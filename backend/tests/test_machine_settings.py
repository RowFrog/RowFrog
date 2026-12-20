"""Every environment variable the code reads is either cleared for the tests or kept on purpose
(conftest.py), so a machine's own settings never change a test result (Pi gate, 6 Dec 2026)."""

import os
import re
from pathlib import Path

from tests import conftest

ROOT = Path(__file__).resolve().parents[2]
READS = re.compile(r'(?:environ\.get\(|environ\[|getenv\(|setdefault\()\s*"([A-Z][A-Z0-9_]*)"')
POOL_SETTINGS = re.compile(r'"([A-Z][A-Z0-9_]*_(?:WORKERS|AT_ONCE))"')
CONSTANTS = re.compile(r'^[A-Z_]+ = "(RW_[A-Z0-9_]+)"$', re.M)


def names_read() -> set[str]:
    found = set()
    for folder in (ROOT / "backend" / "rowfrog", ROOT / "scripts"):
        for path in folder.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for pattern in (READS, POOL_SETTINGS, CONSTANTS):
                found.update(pattern.findall(text))
    return found


def test_every_setting_the_code_reads_is_listed():
    listed = set(conftest.MACHINE_SETTINGS) | set(conftest.KEPT_SETTINGS)
    assert names_read() - listed == set(), "add the new setting to MACHINE_SETTINGS or KEPT_SETTINGS in conftest.py"
    assert {"GKD_AT_ONCE", "RW_USAGE_URL", "CLUB_INPUTS_AT_ONCE", "RW_TRANSPORT"} <= names_read()


def test_machine_settings_are_gone_while_tests_run():
    assert not [name for name in conftest.MACHINE_SETTINGS if name in os.environ and name not in ("RW_FOG_IFS", "RW_DWD_LADDER", "RW_DWD_LAKES", "RW_DWD_STORE_RESERVE_MB")]
