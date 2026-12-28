"""The CI gate scripts, second batch (plan row 1): build_web.py, check_versions.py and
check_pins_available.py, each on a made-up repository or with the network faked."""
import importlib.util
import json
import stat
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_web = load("build_web")
check_versions = load("check_versions")
check_pins_available = load("check_pins_available")


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")


# ---- build_web.py -------------------------------------------------------------

def site(tmp_path, monkeypatch, app_js, strings_de="{}"):
    from io import BytesIO

    from PIL import Image

    icon = BytesIO()
    Image.new("RGB", (64, 64), "green").save(icon, "PNG")
    write(tmp_path, {
        "ios/RowFrog/Localization.swift": 'let german = [\n    "Wind": "Wind",\n    "Rain": "Regen",\n'
                                          '    "Light rain": "Leichter Regen",\n    "Gusts %@":\n        "Böen %@",\n'
                                          '    "Data by Open-Meteo": "Daten von Open-Meteo",\n]\n',
        "ios/RowFrog/Backgrounds/a.jpg": b"jpg",
        "ios/RowFrog/Charts/route.json": '{"id": "route"}\n',
        "ios/RowFrog/Assets.xcassets/AppIcon.appiconset/light.png": icon.getvalue(),
        "ios/project.yml": 'settings:\n  MARKETING_VERSION: "0.3.1"\n',
        "backend/rowfrog/club_forecast.py": 'WEATHER_CREDIT = {\n    "open-meteo": "Data by Open-Meteo",\n}\n',
        "web/strings-de.json": strings_de,
        "web/public/index.html": "<footer>Build 1 · dev</footer>",
        "web/public/app/shared.js": 'export const BUILD = { build: "1", commit: "dev" };\n',
        "web/public/app/app.js": app_js,
    })
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ROWFROG_BUILD", "723")
    monkeypatch.setenv("ROWFROG_COMMIT", "22a69ce0123")


def test_build_web_collects_every_text_form_and_writes_the_site(tmp_path, monkeypatch):
    app = ('t("Wind"); t(mm < 2.5 ? "Light rain" : "Rain"); t("Gusts %@", g); '
           'tk("All", "Cloud line: All"); key("Site only")\n')
    site(tmp_path, monkeypatch, app, '{"Cloud line: All": "Alle", "Site only": "Nur Website"}')
    assert build_web.main() == 0
    dist = tmp_path / "web" / "dist"
    de = json.loads((dist / "app" / "de.json").read_text(encoding="utf-8"))
    assert set(de) == {"Wind", "Light rain", "Rain", "Gusts %@", "Cloud line: All", "Site only", "Data by Open-Meteo"}
    assert de["Gusts %@"] == "Böen %@"
    assert json.loads((dist / "app" / "version.json").read_text())["summary"] == "0.3.1 (723) · 22a69ce"
    assert '{"build": "723", "commit": "22a69ce"}' in (dist / "app" / "shared.js").read_text()
    assert "Build 723 · 22a69ce" in (dist / "index.html").read_text(encoding="utf-8")
    assert (dist / "app" / "charts" / "route.js").read_text() == 'export default {"id": "route"};\n'
    assert (dist / "app" / "backgrounds" / "a.jpg").exists()
    assert all((dist / name).exists() for name in ("icon-180.png", "icon-512.png", "apple-touch-icon.png", "favicon.ico"))


def test_build_web_refuses_a_text_without_german_or_with_other_placeholders(tmp_path, monkeypatch, capsys):
    site(tmp_path, monkeypatch, 't("Wind"); t("Fog"); t("Waves %@")\n', '{"Waves %@": "Wellen"}')
    assert build_web.main() == 1
    assert capsys.readouterr().out.split("\n", 1)[1].split() == ["Fog", "Waves", "%@"]
    assert not (tmp_path / "web" / "dist").exists()


def test_build_web_stamp_stops_when_the_placeholder_is_gone(tmp_path):
    page = tmp_path / "index.html"
    page.write_text("no build line")
    with pytest.raises(SystemExit, match="not found"):
        build_web.stamp(page, "Build 1 · dev", "Build 2 · abc")


def test_build_web_number_falls_back_without_git(tmp_path, monkeypatch):
    monkeypatch.delenv("ROWFROG_BUILD", raising=False)
    monkeypatch.delenv("ROWFROG_COMMIT", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))  # no git
    assert build_web.build_and_commit() == ("1", "dev")


# ---- check_versions.py ----------------------------------------------------------

def tool(folder, name, output):
    path = folder / name
    path.write_text(f"#!/bin/sh\necho '{output}'\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def pins(tmp_path, monkeypatch, files):
    write(tmp_path, files)
    monkeypatch.setattr(check_versions, "TOP", tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(bin_dir))
    return bin_dir


def test_versions_node_same_different_and_missing(tmp_path, monkeypatch):
    bin_dir = pins(tmp_path, monkeypatch, {".nvmrc": "v22.23.4\n"})
    assert check_versions.check_node() == [(False, "Node: not installed, pinned 22.23.4 (.nvmrc)")]
    tool(bin_dir, "node", "v22.23.4")
    assert check_versions.check_node() == [(True, "Node 22.23.4 (.nvmrc)")]
    tool(bin_dir, "node", "v22.23.5")
    assert check_versions.check_node() == [(False, "Node 22.23.5, pinned 22.23.4 (.nvmrc)")]


def test_versions_xcodegen_reads_the_last_word(tmp_path, monkeypatch):
    bin_dir = pins(tmp_path, monkeypatch, {".xcodegen-version": "2.45.1\n"})
    tool(bin_dir, "xcodegen", "Version: 2.45.1")
    assert check_versions.check_xcodegen()[0][0] is True
    tool(bin_dir, "xcodegen", "Version: 2.44.0")
    assert check_versions.check_xcodegen() == [(False, "XcodeGen 2.44.0, pinned 2.45.1 (.xcodegen-version)")]


def test_versions_uv_reads_the_second_word(tmp_path, monkeypatch):
    bin_dir = pins(tmp_path, monkeypatch, {".uv-version": "0.14.0\n"})
    monkeypatch.delenv("UV", raising=False)
    assert check_versions.check_uv() == [(False, "uv: not installed, pinned 0.14.0 (.uv-version)")]
    tool(bin_dir, "uv", "uv 0.14.0 (MacPorts 2026-12-24 aarch64-apple-darwin)")
    assert check_versions.check_uv() == [(True, "uv 0.14.0 (.uv-version)")]
    tool(bin_dir, "uv", "uv 0.13.10")
    assert check_versions.check_uv() == [(False, "uv 0.13.10, pinned 0.14.0 (.uv-version)")]


def test_versions_npm_ignores_other_platforms_builds_but_not_a_wrong_version(tmp_path, monkeypatch):
    lock = {"packages": {"": {}, "node_modules/wrangler": {"version": "4.1.0"},
                         "node_modules/@esbuild/darwin-arm64": {"version": "0.25.0", "optional": True}}}
    pins(tmp_path, monkeypatch, {"package-lock.json": json.dumps(lock)})
    assert check_versions.check_npm()[0] == (False, "npm tools: node_modules missing; run `npm run setup`")
    installed = {"packages": {"node_modules/wrangler": {"version": "4.1.0"}}}
    write(tmp_path, {"node_modules/.package-lock.json": json.dumps(installed)})
    assert check_versions.check_npm() == [(True, "npm tools match package-lock.json")]
    installed["packages"]["node_modules/wrangler"]["version"] = "4.0.9"
    write(tmp_path, {"node_modules/.package-lock.json": json.dumps(installed)})
    ok, text = check_versions.check_npm()[0]
    assert not ok and "wrangler 4.0.9 (lock 4.1.0)" in text


def test_versions_main_exits_1_on_a_difference_and_writes_the_summary(tmp_path, monkeypatch, capsys):
    bin_dir = pins(tmp_path, monkeypatch, {".nvmrc": "22.23.4\n"})
    tool(bin_dir, "node", "v22.23.5")
    summary = tmp_path / "summary.md"
    monkeypatch.setattr("sys.argv", ["check_versions.py", "--node", "--summary", str(summary)])
    assert check_versions.main() == 1
    assert capsys.readouterr().out.startswith("DIFF   Node 22.23.5")
    assert "| **DIFF** | Node 22.23.5, pinned 22.23.4 (.nvmrc) |" in summary.read_text()


def test_versions_python_without_an_environment(tmp_path, monkeypatch):
    pins(tmp_path, monkeypatch, {".python-version": "3.15.2\n"})
    assert check_versions.check_python(tmp_path / "none", ["satellite"])[0][0] is False


# ---- check_pins_available.py -------------------------------------------------------

PORTFILE = "PortSystem 1.0\ngithub.setup astral-sh uv {v}\n"
NODE_PORTFILE = "PortSystem 1.0\nversion {v}\n"
FORMULA = 'class Uv < Formula\n  url "https://github.com/astral-sh/uv/archive/refs/tags/{v}.tar.gz"\nend\n'


def fake_web(monkeypatch, pages, heads=()):
    def get(url):
        if url not in pages:
            raise OSError(f"404 {url}")
        return pages[url]

    monkeypatch.setattr(check_pins_available, "get", get)
    monkeypatch.setattr(check_pins_available, "release_has", lambda url: url in heads)


def test_pins_read_macports_and_homebrew_versions(monkeypatch):
    p = check_pins_available
    fake_web(monkeypatch, {
        f"{p.PORTS}/devel/uv/Portfile": PORTFILE.format(v="0.13.10"),
        f"{p.PORTS}/lang/nodejs22/Portfile": NODE_PORTFILE.format(v="22.23.4"),
        f"{p.FORMULAE}/u/uv.rb": FORMULA.format(v="0.13.11"),
        f"{p.FORMULAE}/x/xcodegen.rb": 'class Xcodegen < Formula\n  version "2.45.1"\nend\n',
    })
    assert p.mac_uv_version("macports") == "0.13.10"
    assert p.mac_uv_version("homebrew") == "0.13.11"
    assert p.mac_node_version("macports", "22") == "22.23.4"
    assert p.mac_xcodegen_version("homebrew") == "2.45.1"
    assert p.vtuple("0.13.10") > p.vtuple("0.13.9")


def test_pins_manifest_lists_what_is_missing(monkeypatch):
    p = check_pins_available
    manifest = [{"version": "22.23.4", "files": [{"platform": "linux", "arch": "x64"}]}]
    fake_web(monkeypatch, {"m": json.dumps(manifest)})
    assert p.manifest_has("m", "22.23.4", [("linux", "x64"), ("darwin", "arm64")]) == [("darwin", "arm64")]
    assert p.manifest_has("m", "22.23.9", [("linux", "x64")]) == [("linux", "x64")]


def pin_repo(tmp_path, monkeypatch, uv_pin="0.13.10"):
    p = check_pins_available
    write(tmp_path, {".uv-version": uv_pin, ".python-version": "3.15.2", ".nvmrc": "22.23.4", ".xcodegen-version": "2.45.1"})
    monkeypatch.setattr(p, "ROOT", tmp_path)
    uv = tmp_path / "uv"
    listing = "\\n".join(f"cpython-3.15.2-{plat}    <download available>" for plat in p.UV_PLATFORMS)
    uv.write_text(f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "uv {uv_pin}"; else printf "{listing}\\n"; fi\n')
    uv.chmod(0o755)
    py = [{"version": "3.15.2", "files": [{"platform": "linux", "arch": "x64"}]}]
    node = [{"version": "22.23.4", "files": [{"platform": "linux", "arch": "x64"}, {"platform": "darwin", "arch": "arm64"}]}]
    fake_web(monkeypatch, {
        f"{p.PORTS}/devel/uv/Portfile": PORTFILE.format(v="0.13.10"),
        f"{p.PORTS}/lang/nodejs22/Portfile": NODE_PORTFILE.format(v="22.23.4"),
        f"{p.PORTS}/devel/xcodegen/Portfile": "github.setup yonaskolb XcodeGen 2.45.1\n",
        "https://pypi.org/pypi/uv/0.13.10/json": "{}",
        "https://pypi.org/pypi/uv/0.13.11/json": "{}",
        p.PY_MANIFEST: json.dumps(py), p.NODE_MANIFEST: json.dumps(node),
    }, heads={"https://github.com/yonaskolb/XcodeGen/releases/download/2.45.1/xcodegen.zip"})
    monkeypatch.setattr("sys.argv", ["check_pins_available.py", "--uv", str(uv)])
    return p


def test_pins_pass_when_every_system_has_every_pin(tmp_path, monkeypatch, capsys):
    assert pin_repo(tmp_path, monkeypatch).main() == 0
    out = capsys.readouterr().out
    assert out.count("| ok |") == 4 and "MISSING" not in out


def test_pins_fail_when_the_mac_uv_is_older_than_the_pin(tmp_path, monkeypatch, capsys):
    assert pin_repo(tmp_path, monkeypatch, uv_pin="0.13.11").main() == 1
    assert "| uv | 0.13.11 | MISSING | MacPorts (Mac) 0.13.10; PyPI (GitHub, Pi) yes |" in capsys.readouterr().out
