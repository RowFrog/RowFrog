"""scripts/check_new_code_tests.py: a new logic file needs a test that names it."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_new_code_tests.py"
spec = importlib.util.spec_from_file_location("check_new_code_tests", SCRIPT)
check_new_code_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_new_code_tests)


def repo(tmp_path, monkeypatch, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (tmp_path / "backend").mkdir(exist_ok=True)
    (tmp_path / "backend" / "pyproject.toml").write_text('[tool.coverage.run]\nomit = [\n    "*/scripts/*_probe.py",\n]\n')
    monkeypatch.setattr(check_new_code_tests, "ROOT", str(tmp_path))
    monkeypatch.setattr(check_new_code_tests, "CACHE", {})
    return lambda *paths: {p: ok for p, _, ok in check_new_code_tests.check(paths)}


def test_a_python_file_is_tested_when_a_test_names_it(tmp_path, monkeypatch):
    check = repo(tmp_path, monkeypatch, {
        "backend/rowfrog/outage.py": "x = 1\n",
        "backend/rowfrog/lonely.py": "x = 1\n",
        "backend/tests/test_outage.py": "from rowfrog import outage\n"})
    assert check("backend/rowfrog/outage.py", "backend/rowfrog/lonely.py") == {
        "backend/rowfrog/outage.py": True, "backend/rowfrog/lonely.py": False}


def test_research_scripts_views_and_opt_outs_need_no_test(tmp_path, monkeypatch):
    repo(tmp_path, monkeypatch, {
        "scripts/radar_probe.py": "x = 1\n",
        "scripts/one_off.py": "# No test needed: run once by hand on 3 Dec\n",
        "ios/RowFrog/CloseButton.swift": "struct CloseButton: View {\n  var body: some View { EmptyView() }\n}\n",
        "ios/RowFrogTests/Empty.swift": ""})
    rows = check_new_code_tests.check(["scripts/radar_probe.py", "scripts/one_off.py", "ios/RowFrog/CloseButton.swift"])
    assert all(ok for _, _, ok in rows)
    assert "opted out: run once by hand on 3 Dec" in [why for _, why, _ in rows]


def test_a_swift_file_counts_when_a_test_names_a_type_it_declares(tmp_path, monkeypatch):
    check = repo(tmp_path, monkeypatch, {
        "ios/RowFrog/Pacing.swift": "enum TipPacing {\n  static let gap = 3\n}\n",
        "ios/RowFrogTests/TipPacingTests.swift": "final class T: XCTestCase { func test() { _ = TipPacing.gap } }\n"})
    assert check("ios/RowFrog/Pacing.swift") == {"ios/RowFrog/Pacing.swift": True}


def test_only_whole_words_count_and_other_folders_are_ignored(tmp_path, monkeypatch):
    check = repo(tmp_path, monkeypatch, {
        "web/public/app/lake.js": "export const a = 1;\n",
        "web/tests/lakeview.test.mjs": "import '../public/app/lakeview.js';\n",
        "docs/notes.md": "lake\n"})
    assert check("web/public/app/lake.js", "docs/notes.md") == {"web/public/app/lake.js": False}


def test_main_fails_on_an_untested_new_file_and_lists_it(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, {"cloudflare/usage/counter.js": "export default {};\n", "cloudflare/tests/x.test.mjs": ""})
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("cloudflare/usage/counter.js\nREADME.md\n"))
    assert check_new_code_tests.main(["--files", "-"]) == 1
    assert "cloudflare/usage/counter.js" in capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("README.md\n"))
    assert check_new_code_tests.main(["--files", "-"]) == 0
