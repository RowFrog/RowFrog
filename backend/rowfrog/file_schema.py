"""Checks a published /v1 file against its JSON Schema in testdata/schema/v1 (decision 0094).

The side that writes a file checks what it writes (testdata/schema/files/README.md), so the
forecast run checks each file it writes, not the Pi's own scripts. The checker is small on
purpose: it knows only the schema keywords the files use (KNOWN), the same as the tests'
(backend/tests/test_schema.py) and the website's (web/tests/schema.test.mjs).

A file's schema is found by its path: the schema's title, such as /v1/clubs/{id}/forecast,
with {id} and {code} standing for one path part. A file no schema names is not checked."""

from __future__ import annotations

import json
import re
from pathlib import Path

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "testdata" / "schema" / "v1"
KNOWN = {"$schema", "title", "description", "type", "properties", "required", "items", "enum", "additionalProperties"}
TYPES = {
    "object": lambda v: isinstance(v, dict),
    # A tuple writes as a JSON array; the run checks bodies before they are written.
    "array": lambda v: isinstance(v, (list, tuple)),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


class UnknownKeyword(ValueError):
    """A schema uses a keyword the checker doesn't know, so it can't say whether a file fits."""


def problems(schema: dict, value, path: str = "$", nulls: dict | None = None) -> list[str]:
    """What in `value` doesn't fit `schema`, one line each (empty: it fits).

    A field marked "x-count-null" may be null, but a bug could make it null everywhere,
    so `nulls` (when given) counts it: field path (array indexes as []) -> [null, all]."""
    unknown = {k for k in schema if not k.startswith("x-")} - KNOWN
    if unknown:
        raise UnknownKeyword(f"{path}: the checker doesn't know {sorted(unknown)}")
    if nulls is not None and schema.get("x-count-null"):
        _count_null(nulls, path, value)
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(TYPES[t](value) for t in types):
            return [f"{path}: {type(value).__name__} where the schema says {'/'.join(types)}"]
    found = []
    if "enum" in schema and value not in schema["enum"]:
        found.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, dict):
        found += _object_problems(schema, value, path, nulls)
    elif isinstance(value, (list, tuple)) and "items" in schema:
        found += _array_problems(schema["items"], value, path, nulls)
    return found


def _count_null(nulls: dict, path: str, value) -> None:
    """Counts a field marked "x-count-null": field path (array indexes as []) -> [null, all]."""
    seen = nulls.setdefault(re.sub(r"\[\d+\]", "[]", path), [0, 0])
    seen[0] += value is None
    seen[1] += 1


def _object_problems(schema: dict, value: dict, path: str, nulls: dict | None) -> list[str]:
    """Missing required keys, then what in each named property (and, for a map, every other key) doesn't fit."""
    found = [f"{path}.{k}: missing" for k in schema.get("required", []) if k not in value]
    properties = schema.get("properties", {})
    for k, sub in properties.items():
        if k in value:
            found += problems(sub, value[k], f"{path}.{k}", nulls)
    if isinstance(schema.get("additionalProperties"), dict):  # a map: every other key's value (testdata/schema/files)
        for k, v in value.items():
            if k not in properties:
                found += problems(schema["additionalProperties"], v, f"{path}.{k}", nulls)
    return found


def _array_problems(items: dict, value, path: str, nulls: dict | None) -> list[str]:
    """What in each item doesn't fit `items`; a quick yes when all plain items fit."""
    if _all_fit(items, value) and not items.get("x-count-null"):
        return []
    found = []
    for i, item in enumerate(value):
        found += problems(items, item, f"{path}[{i}]", nulls)
    return found


SIMPLE = {"type", "title", "description"}


def _all_fit(items: dict, values) -> bool:
    """A quick yes for long arrays of plain values or of arrays of them (a lake view's grids):
    True when every item fits an items schema that says no more than a type. False means "look
    one by one", which also finds the item that doesn't fit."""
    if not items.keys() <= SIMPLE or "type" not in items:
        return False
    types = items["type"] if isinstance(items["type"], list) else [items["type"]]
    if any(t in ("object", "array") for t in types):
        return False
    tests = [TYPES[t] for t in types]
    if len(tests) == 1:  # the usual case, without a generator per value
        return all(map(tests[0], values))
    return all(any(test(v) for test in tests) for v in values)


def _pattern(title: str) -> re.Pattern:
    parts = title.removeprefix("/v1/").split("/")
    return re.compile("/".join("[^/]+" if p.startswith("{") else re.escape(p) for p in parts) + r"\Z")


def load(folder: Path = SCHEMA_DIR) -> list[tuple[re.Pattern, str, dict]]:
    """(path pattern, schema file name, schema) for every schema in `folder`; empty when there is none."""
    found = []
    for f in sorted(folder.glob("*.schema.json")) if folder.is_dir() else []:
        schema = json.loads(f.read_text(encoding="utf-8"))
        found.append((_pattern(schema["title"]), f.name, schema))
    return found


class Checker:
    """Counts the files checked in a run and keeps the first problem, for the run's info."""

    def __init__(self, schemas: list[tuple[re.Pattern, str, dict]]):
        self.schemas = schemas
        self.checked = 0
        self.bad = 0
        self.first: str | None = None
        self.nulls: dict[str, list[int]] = {}  # fields marked x-count-null: path -> [null, all]

    def check(self, relative: str, body) -> list[str]:
        """The problems of one file at `relative` (a path inside /v1, such as clubs/x/forecast)."""
        for pattern, name, schema in self.schemas:
            if pattern.match(relative):
                self.checked += 1
                try:
                    found = problems(schema, body, nulls=self.nulls)
                except UnknownKeyword as e:
                    found = [f"{name}: {e}"]
                if found:
                    self.bad += 1
                    if self.first is None:
                        self.first = f"{relative} {found[0]}"
                return found
        return []

    def result(self) -> str:
        """"ok", "no-schemas", or "DIFF <file> <first problem>" (the run info's `schema`)."""
        if not self.schemas:
            return "no-schemas"
        return "ok" if self.first is None else f"DIFF {self.first}"[:300]
