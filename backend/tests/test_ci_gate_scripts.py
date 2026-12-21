"""The CI gate scripts (plan row 1): each one must fail on the mistake it guards against.

check_translations.py, check_web_parity.py, lock_majors.py and newest_xcode_runner.py,
each run on a small made-up repository in a temporary folder."""
import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_translations = load("check_translations")
check_web_parity = load("check_web_parity")
lock_majors = load("lock_majors")
newest_xcode_runner = load("newest_xcode_runner")


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


BACKEND = {
    "backend/rowfrog/club_forecast.py": 'WEATHER_CREDIT = {\n    "open-meteo": "Weather data by Open-Meteo",\n}\nWARNING_CREDIT = {\n    "dwd": "Warnings by DWD",\n}\n',
    "backend/rowfrog/weather_models.py": 'CHOICES = {\n    "icon": "German model",\n}\n',
}
TABLE = ('let german = [\n    "Wind": "Wind",\n    "Gusts %@": "Böen %@",\n    "Weather data by Open-Meteo": "Wetterdaten von Open-Meteo",\n'
         '    "Warnings by DWD": "Warnungen vom DWD",\n    "German model": "Deutsches Modell",\n]\n')


def translations(tmp_path, monkeypatch, app, table=TABLE):
    write(tmp_path, {**BACKEND, "ios/RowFrog/Localization.swift": table, "ios/RowFrog/View.swift": app})
    monkeypatch.chdir(tmp_path)
    return check_translations.main()


def test_translations_pass_when_every_text_has_german(tmp_path, monkeypatch, capsys):
    assert translations(tmp_path, monkeypatch, 'Text(tr("Wind"))\nText(tr(\n  "Gusts %@", g))\n') == 0
    assert "All 5 texts" in capsys.readouterr().out


def test_translations_fail_on_a_missing_text_and_an_unused_one(tmp_path, monkeypatch, capsys):
    assert translations(tmp_path, monkeypatch, 'Text(tr("Wind"))\nText(tr("Rain"))\n') == 1
    out = capsys.readouterr().out
    assert "no German text for: Rain" in out and "unused German text: Gusts %@" in out


def test_translations_fail_on_different_placeholders_and_a_key_twice(tmp_path, monkeypatch, capsys):
    table = TABLE.replace('"Böen %@"', '"Böen"').replace('    "Wind": "Wind",\n', '    "Wind": "Wind",\n    "Wind": "Wind",\n')
    assert translations(tmp_path, monkeypatch, 'tr("Wind"); tr("Gusts %@", g)\n', table) == 1
    out = capsys.readouterr().out
    assert "placeholders differ: 'Gusts %@'" in out and "German text listed twice: Wind" in out


def parity(tmp_path, monkeypatch, app, web, listed=""):
    write(tmp_path, {"ios/RowFrog/View.swift": app, "ios/RowFrog/Localization.swift": 'tr("Ignored")',
                     "web/public/app/app.js": web, "web/public/vendor/lib.js": "Only in vendor",
                     "web/app-only-texts.txt": listed})
    monkeypatch.chdir(tmp_path)
    return check_web_parity.main()


def test_parity_passes_when_the_website_has_the_text_or_its_pieces(tmp_path, monkeypatch):
    app = 'tr("Wind"); tr("Gusts %@ km/h", g); tr("Home screen widget")'
    web = 'label("Wind"); `Gusts ${g} km/h`'
    assert parity(tmp_path, monkeypatch, app, web, "# app only: widgets\nHome screen widget\n") == 0


def test_parity_fails_on_an_app_only_text_and_on_a_stale_list_line(tmp_path, monkeypatch, capsys):
    assert parity(tmp_path, monkeypatch, 'tr("Wind"); tr("Only in vendor")', 'x("Wind")', "Gone text\n") == 1
    out = capsys.readouterr().out
    assert "only in the app (View.swift): Only in vendor" in out and "no longer in the app: Gone text" in out


def lock(path, packages):
    path.write_text("".join(f'[[package]]\nname = "{n}"\nversion = "{v}"\n\n' for n, v in packages.items()))
    return str(path)


def test_lock_majors_lists_only_major_moves(tmp_path, capsys):
    old = lock(tmp_path / "old.lock", {"numpy": "2.5.4", "ruff": "0.17.1", "certifi": "2026.10.23", "rich": "14.1.0"})
    new = lock(tmp_path / "new.lock", {"numpy": "3.0.0", "ruff": "0.18.0", "certifi": "2026.11.2", "rich": "14.2.0"})
    assert lock_majors.main(["lock_majors.py", old, new]) == 1
    assert capsys.readouterr().out.splitlines() == ["numpy 2.5.4 -> 3.0.0", "ruff 0.17.1 -> 0.18.0"]
    assert lock_majors.main(["lock_majors.py", old, old]) == 0
    assert lock_majors.main(["lock_majors.py", old]) == 2


IMAGE = "### Xcode\n| Version | Build |\n|---|---|\n| {current} | 1A1 |\n| 26.4 | 1B1 |\n"
README = """| Image | YAML Label | Included Software |
|---|---|---|
| macOS 27 | `macos-27` or `macos-27-large` | [macOS-27] |
| macOS 28 Preview | `macos-28` | [macOS-28] |
| macOS 15 deprecated | `macos-15` | [macOS-15] |

[macOS-27]: https://github.com/actions/runner-images/blob/main/images/macos/macos-27-Readme.md
[macOS-28]: https://github.com/actions/runner-images/blob/main/images/macos/macos-28-Readme.md
[macOS-15]: https://github.com/actions/runner-images/blob/main/images/macos/macos-15-Readme.md
"""


def runner(tmp_path, monkeypatch, capsys, xcode28, readme=README):
    write(tmp_path, {"README.md": readme,
                     "macos-27-Readme.md": IMAGE.format(current="27.1 (default)"),
                     "macos-28-Readme.md": IMAGE.format(current=xcode28),
                     "macos-15-Readme.md": IMAGE.format(current="99.0 (default)")})
    monkeypatch.setattr("sys.argv", ["x", str(tmp_path / "README.md"), str(tmp_path)])
    assert newest_xcode_runner.main() == 0
    return capsys.readouterr().out.split()


def test_runner_moves_to_a_newer_released_default_xcode_and_skips_deprecated(tmp_path, monkeypatch, capsys):
    assert runner(tmp_path, monkeypatch, capsys, "28.0 (default)") == ["runner=macos-28", "xcode=28.0"]


def test_runner_stays_when_the_newer_default_is_a_beta(tmp_path, monkeypatch, capsys):
    assert runner(tmp_path, monkeypatch, capsys, "28.0 beta 2 (default)") == ["runner=macos-27", "xcode=27.1"]


def test_runner_falls_back_when_the_list_cannot_be_read(tmp_path, monkeypatch, capsys):
    assert runner(tmp_path, monkeypatch, capsys, "28.0 (default)", readme="nothing here") == [
        f"runner={newest_xcode_runner.FALLBACK[0]}", f"xcode={newest_xcode_runner.FALLBACK[1]}"]
