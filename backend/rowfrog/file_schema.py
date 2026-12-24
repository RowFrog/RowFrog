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
from collections.abc import Callable
from itertools import repeat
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


# ---- the quick check --------------------------------------------------------------------------
# An all-club run writes about 1,000 files, and checking them value by value took about 40 s on the
# Pi (decision 0094, 19 Dec 2026: runs ran out of the 30 s budget). Almost every file fits, so each
# schema is turned once into small yes/no functions, and long arrays of plain values are checked in
# C loops (map, isinstance, list.count) instead of one Python call per value. Only a file that doesn't
# fit goes through problems() above, which writes its problem lines, so the results stay the same.

# fits(value, null_counts, path): True when the value fits; path is the null-count path, only built
# where a field marked "x-count-null" lies below (else None).
Fits = Callable[[object, dict, "str | None"], bool]


class _NeedsProblems(Exception):
    """A schema keyword the quick check doesn't take: problems() runs and reports it."""


def _counts_null_below(schema: dict) -> bool:
    """Whether this schema or one below it has a field marked "x-count-null"."""
    if schema.get("x-count-null"):
        return True
    below = list(schema.get("properties", {}).values())
    for key in ("additionalProperties", "items"):
        if isinstance(schema.get(key), dict):
            below.append(schema[key])
    return any(_counts_null_below(sub) for sub in below)


def _types(schema: dict) -> list[str]:
    return schema["type"] if isinstance(schema["type"], list) else [schema["type"]]


# The same tests as TYPES, a little quicker: bool can't be subclassed, so "not a bool" is a type compare.
_QUICK_TYPES = {
    **TYPES,
    "integer": lambda v: isinstance(v, int) and type(v) is not bool,
    "number": lambda v: isinstance(v, (int, float)) and type(v) is not bool,
}


def _one_of(types: list[str]) -> Callable[[object], bool]:
    tests = [_QUICK_TYPES[t] for t in types if t != "null"]
    if len(tests) == 1 and len(types) == 2:  # the usual pair: a type or null
        test = tests[0]
        return lambda v: v is None or test(v)
    tests = [_QUICK_TYPES[t] for t in types]
    return tests[0] if len(tests) == 1 else (lambda v: any(test(v) for test in tests))


# The Python classes behind the plain types, for the C-loop check of a long array. integer and number
# also need "not a bool", as in TYPES (bool is a subclass of int).
_PLAIN = {"string": str, "boolean": bool, "integer": int, "number": (int, float)}


def _all_plain(types: list[str]) -> Callable[[list], bool] | None:
    """A test that every value of an array has one of `types` (one plain type, maybe also null),
    run in C loops; None when the types need the value-by-value way."""
    rest = [t for t in types if t != "null"]
    if len(rest) != 1 or rest[0] not in _PLAIN:
        return None
    cls, nullable, no_bool = _PLAIN[rest[0]], "null" in types, rest[0] in ("integer", "number")

    def test(values: list) -> bool:
        nones = values.count(None) if nullable else 0
        if sum(map(isinstance, values, repeat(cls))) + nones != len(values):
            return False
        return not (no_bool and any(map(isinstance, values, repeat(bool))))
    return test


def _all_items(items: dict) -> Callable[[list], bool] | None:
    """The quick yes for an array whose items schema says no more than a plain type (as _all_fit)."""
    if not items.keys() <= SIMPLE or "type" not in items or items.get("x-count-null"):
        return None
    types = _types(items)
    if any(t in ("object", "array") for t in types):
        return None
    one = _one_of(types)
    return _all_plain(types) or (lambda values: all(map(one, values)))


def _object_fits(schema: dict) -> Fits | None:
    """For a dict: required keys there, each named property fits, and for a map every other key's value fits."""
    required = tuple(schema.get("required", []))
    named = tuple((k, _quick(sub), _counts_null_below(sub)) for k, sub in schema.get("properties", {}).items())
    extra = schema.get("additionalProperties")
    rest = (_quick(extra), _counts_null_below(extra)) if isinstance(extra, dict) else None
    if not (required or named or rest):
        return None
    names = frozenset(k for k, _, _ in named)

    def fits(value, counts, path):
        if not all(k in value for k in required):
            return False
        for k, f, counted in named:
            if k in value and not f(value[k], counts, f"{path}.{k}" if counted else None):
                return False
        return rest is None or _map_fits(rest, names, value, counts, path)
    return fits


def _map_fits(rest: tuple[Fits, bool], names: frozenset, value: dict, counts: dict, path: str | None) -> bool:
    """Every key of a map that is not a named property fits additionalProperties."""
    fits, counted = rest
    return all(fits(v, counts, f"{path}.{k}" if counted else None) for k, v in value.items() if k not in names)


def _array_fits(schema: dict) -> Fits | None:
    """For a list or tuple: every item fits `items`, by the C-loop yes for plain items, else item by item."""
    if "items" not in schema:
        return None
    item, plain, counted = _quick(schema["items"]), _all_items(schema["items"]), _counts_null_below(schema["items"])

    def fits(value, counts, path):
        if plain is not None and plain(value):
            return True
        return all(map(item, value, repeat(counts), repeat(f"{path}[]" if counted else None)))
    return fits


def _quick(schema: dict) -> Fits:
    """The yes/no check of one schema, the same answer as `not problems(schema, value)`."""
    if {k for k in schema if not k.startswith("x-")} - KNOWN:
        def unknown(value, counts, path):
            raise _NeedsProblems
        return unknown
    counted = bool(schema.get("x-count-null"))
    type_ok = _one_of(_types(schema)) if "type" in schema else None
    enum = schema.get("enum")
    in_dict, in_list = _object_fits(schema), _array_fits(schema)

    def fits(value, counts, path):
        if counted:
            _count_null(counts, path, value)
        if type_ok is not None and not type_ok(value):
            return False
        if enum is not None and value not in enum:
            return False
        # As problems(): object rules apply to a dict, items rules to a list or tuple, whatever the type said.
        if isinstance(value, dict):
            return in_dict is None or in_dict(value, counts, path)
        if isinstance(value, (list, tuple)):
            return in_list is None or in_list(value, counts, path)
        return True
    return fits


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
        self.quick = {name: _quick(schema) for _, name, schema in schemas}

    def check(self, relative: str, body) -> list[str]:
        """The problems of one file at `relative` (a path inside /v1, such as clubs/x/forecast)."""
        for pattern, name, schema in self.schemas:
            if pattern.match(relative):
                self.checked += 1
                if self._fits_quickly(name, body):
                    return []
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

    def _fits_quickly(self, name: str, body) -> bool:
        """The quick check; its null counts are kept only when the file fits, since a file that
        doesn't fit is counted again by problems()."""
        counts: dict[str, list[int]] = {}
        try:
            if not self.quick[name](body, counts, "$"):
                return False
        except _NeedsProblems:
            return False
        for path, (null, total) in counts.items():
            seen = self.nulls.setdefault(path, [0, 0])
            seen[0] += null
            seen[1] += total
        return True

    def result(self) -> str:
        """"ok", "no-schemas", or "DIFF <file> <first problem>" (the run info's `schema`)."""
        if not self.schemas:
            return "no-schemas"
        return "ok" if self.first is None else f"DIFF {self.first}"[:300]
