import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "swift_lint_check", Path(__file__).resolve().parents[2] / "scripts" / "swift_lint_check.py")
lint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint)

OUTPUT = """\
ios/RowFrog/A.swift:3:5: warning: [Indentation] replace leading whitespace with 4 spaces
ios/RowFrog/A.swift:9:1: warning: [Indentation] replace leading whitespace with 8 spaces
ios/RowFrog/B.swift:12:17: warning: [NeverUseImplicitlyUnwrappedOptionals] use 'Int' or 'Int?' instead of 'Int!'
some other line swift-format prints
""".splitlines()


def test_findings_are_read_per_rule_and_other_lines_skipped():
    found = lint.findings(OUTPUT)
    assert [rule for rule, _, _ in found] == ["Indentation", "Indentation", "NeverUseImplicitlyUnwrappedOptionals"]
    assert found[2][1] == "ios/RowFrog/B.swift:12:17"


def test_an_enforced_rule_over_its_limit_fails_and_lists_its_findings():
    report, ok = lint.check(lint.findings(OUTPUT), {"NeverUseImplicitlyUnwrappedOptionals": 0})
    assert not ok
    assert "`ios/RowFrog/B.swift:12:17` [NeverUseImplicitlyUnwrappedOptionals]" in report
    assert "| `Indentation` | 2 |" in report


def test_rules_that_are_only_counted_never_fail():
    report, ok = lint.check(lint.findings(OUTPUT), {"NoPlaygroundLiterals": 0})
    assert ok
    assert "| `NoPlaygroundLiterals` | 0 | 0 |" in report
    assert "Not enforced yet (count only): 3 findings" in report


def test_the_enforced_file_names_known_rules_with_a_limit():
    import json
    data = json.loads((Path(__file__).resolve().parents[2] / "ios" / "swift-lint-enforced.json").read_text())
    assert data["enforced"]
    assert all(isinstance(n, int) and n >= 0 for n in data["enforced"].values())
