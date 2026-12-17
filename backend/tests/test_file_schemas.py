"""The files RowFrog and the Pi's own jobs pass to each other (testdata/schema/files, README there).

The side that writes a file checks what it writes against the file's schema; the side that
reads it tests its reader against the sample. RowFrog writes sources_status.json and reads
services_state.json (its schema and sample come from the Pi project)."""

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rowfrog import call_log, source_status

# The same small checker as the /v1 schemas (test_schema.py).
_spec = importlib.util.spec_from_file_location("schema_checker", Path(__file__).with_name("test_schema.py"))
_checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_checker)
problems = _checker.problems

FILES = Path(__file__).resolve().parents[2] / "testdata" / "schema" / "files"
SCHEMA_FILES = sorted(FILES.glob("*.schema.json"))


@pytest.mark.parametrize("schema_file", SCHEMA_FILES, ids=lambda p: p.name)
def test_sample_fits_schema(schema_file):
    schema = json.loads(schema_file.read_text())
    sample = json.loads((FILES / "samples" / schema["x-sample"]).read_text())
    assert problems(schema, sample) == []


def test_every_sample_has_a_schema():
    covered = {json.loads(f.read_text())["x-sample"] for f in SCHEMA_FILES}
    assert {p.name for p in (FILES / "samples").iterdir()} - covered == set()


def test_what_rowfrog_writes_fits_the_sources_status_schema(tmp_path):
    schema = json.loads((FILES / "sources_status.schema.json").read_text())
    now = datetime(2026, 11, 29, 18, tzinfo=UTC)
    ok, failing = source_status.Tally(), source_status.Tally()
    ok.add(True, when=now)
    ok.add_bytes(1000, 200)
    failing.add(False, "timeout", when=now, request="GET a")
    failing.add(True, when=now, request="GET a")
    failing.add(False, "dns", when=now)
    path = tmp_path / source_status.FILE_NAME
    source_status.write(path, source_status.JobRun("publish", {"openmeteo": ok, "dwd": failing}), now)
    # A second job keeps the first one's entries; a source without a known size stays null.
    github = source_status.Tally()
    github.add(True, when=now + timedelta(minutes=1))
    body = source_status.write(path, source_status.JobRun("follow", {"github": github}), now + timedelta(minutes=1))
    assert set(body["sources"]) == {"openmeteo", "dwd", "github"}
    assert problems(schema, json.loads(path.read_text())) == []
    # Every field the writer sends is named in the schema, so the readers know of it.
    named = set(schema["properties"]["sources"]["additionalProperties"]["properties"])
    assert named == set(source_status.FIELDS)


@pytest.mark.skipif(not (FILES / "samples" / "services_state.json").is_file(),
                    reason="services_state.json sample not here yet (the Pi project sends it)")
def test_rowfrog_reads_the_services_state_sample(tmp_path, monkeypatch):
    sample = json.loads((FILES / "samples" / "services_state.json").read_text())
    when = datetime.fromisoformat(str(sample["time"]).replace("Z", "+00:00"))
    path = tmp_path / "services_state.json"
    path.write_text(json.dumps(sample))
    monkeypatch.setenv("SERVICES_STATE", str(path))
    assert call_log.services_state(when) == str(sample["state"]).lower()
