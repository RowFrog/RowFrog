"""The weekly watch for unannounced changes at Open-Meteo and DWD (scripts/source_watch.py)."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import source_watch as sw  # noqa: E402

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def meta(hours_ago: float, interval_h: int = 3) -> httpx.Response:
    body = {"last_run_availability_time": int(NOW.timestamp() - hours_ago * 3600),
            "update_interval_seconds": interval_h * 3600}
    return httpx.Response(200, json=body)


def test_meta_models_cover_the_forecast_and_the_model_check():
    models = sw.meta_models()
    assert {"dwd_icon_d2", "dwd_icon_eu", "dwd_icon", "meteoswiss_icon_ch1"} <= set(models)
    assert "best_match" not in models and "icon_d2" not in models


def test_state_round_trip(tmp_path):
    report = sw.Report()
    sw.write(report, {"releases": ["a"]}, NOW, True, tmp_path / "r.md", tmp_path / "i.md")
    assert sw.read_state((tmp_path / "i.md").read_text()) == {"releases": ["a"]}
    assert "First run" in (tmp_path / "r.md").read_text()
    assert "Nothing changed" in (tmp_path / "r.md").read_text()
    assert sw.read_state("no state here") == {}
    assert sw.read_state(f"{sw.STATE_START} not json {sw.STATE_END}") == {}


def test_report_lists_new_and_still(tmp_path):
    report = sw.Report(new=["x moved"], still=["y late"])
    sw.write(report, {}, NOW, False, tmp_path / "r.md", tmp_path / "i.md")
    text = (tmp_path / "r.md").read_text()
    assert "**New since last week:**" in text and "- x moved" in text and "- y late" in text


def test_page_text_and_section():
    body = "<html><script>var x=1</script><h2>Data Sources</h2><p>On 30 November&nbsp;2026,\n<b>dwd</b></p></html>"
    lines = sw.page_text(body)
    assert lines == ["Data Sources", "On 30 November 2026,", "dwd"]
    assert sw.section(lines, "Data Sources", 2) == ["Data Sources", "On 30 November 2026,"]
    assert sw.section(lines, "Other", 2) == [] and sw.section(lines, None) == []


def test_meta_on_time_late_moved_and_broken():
    report = sw.Report()
    assert sw.check_meta("a", meta(2), None, NOW, {}, report) == {"arrived_hours": 2.0, "interval_hours": 3.0}
    assert not report.new
    late = sw.check_meta("b", meta(9), None, NOW, {}, report)
    assert "problem" in late and "meta.json of `b`" in report.new[-1]
    sw.check_meta("b", meta(9), None, NOW, {"b": late}, report)
    assert "meta.json of `b`" in report.still[-1]
    moved = sw.check_meta("c", meta(1), None, NOW, {}, report, moved_to="/data/c_native/static/meta.json")
    assert moved["moved"].endswith("c_native/static/meta.json") and "redirects" in report.new[-1]
    report.new.clear()
    sw.check_meta("c", meta(1), None, NOW, {"c": moved}, report, moved_to=moved["moved"])
    assert not report.new
    assert sw.check_meta("d", None, "ConnectTimeout", NOW, {}, report)["problem"] == "no answer (ConnectTimeout)"
    assert sw.check_meta("e", httpx.Response(404), None, NOW, {}, report)["problem"] == "HTTP 404"
    assert "unreadable" in sw.check_meta("f", httpx.Response(200, json={}), None, NOW, {}, report)["problem"]
    sw.check_meta("b", meta(1), None, NOW, {"b": late}, report)
    assert "back to normal" in report.new[-1]


def test_first_run_is_the_baseline():
    report = sw.Report(first=True)
    sw.check_meta("b", meta(9), None, NOW, {}, report)
    assert not report.new and report.still


def test_variables_empty_and_back():
    report = sw.Report()
    data = {"hourly": {"time": ["t"] * 4, "visibility": [None] * 4, "cape": [1, 2, None, 3], "x": []}}
    shares = sw.check_variables("icon_d2", data, None, {}, report)
    assert shares == {"visibility": 1.0, "cape": 0.25}
    assert report.new == ["`visibility` is empty from `icon_d2`"]
    sw.check_variables("icon_d2", data, None, {"icon_d2": shares}, report)
    assert report.still == ["`visibility` is empty from `icon_d2`"]
    back = {"hourly": {"visibility": [1] * 4, "cape": [1] * 4}}
    sw.check_variables("icon_d2", back, None, {"icon_d2": shares}, report)
    assert report.new[-1] == "`visibility` from `icon_d2` has values again"
    assert sw.check_variables("icon_d2", None, "HTTP 500", {"icon_d2": shares}, report) == shares


def test_page_first_unchanged_changed_and_down():
    name = "Open-Meteo DWD docs"
    report = sw.Report()
    body = '<h2>Data Sources</h2><p>Grids.</p><a href="/DE/leistungen/opendata/neuigkeiten/a.html">a</a>'
    first = sw.check_page(name, body, None, "Data Sources", {}, report)
    assert first["links"] == ["/opendata/neuigkeiten/a.html"] and not report.new
    assert sw.check_page(name, body, None, "Data Sources", {name: first}, report)["hash"] == first["hash"]
    assert not report.new
    changed = body.replace("Grids.", "Native grids.") + '<a href="/DE/leistungen/opendata/neuigkeiten/b.html">b</a>'
    sw.check_page(name, changed, None, "Data Sources", {name: first}, report)
    assert report.new[0].startswith("Open-Meteo DWD docs changed")
    assert report.new[1].endswith("/opendata/neuigkeiten/b.html")
    assert "  > Native grids." in report.lines
    assert sw.check_page(name, None, "ProxyError", None, {name: first}, report) == first


FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>r2</id><title>1.9.0</title><updated>2026-12-01T00:00:00Z</updated>
<content type="html">Native &lt;b&gt;ICON&lt;/b&gt; grids, visibility</content></entry>
<entry><id>r1</id><title>1.8.0</title><updated>2026-11-03T00:00:00Z</updated><content>x</content></entry>
</feed>"""


def test_releases():
    report = sw.Report()
    assert sw.check_releases(FEED, None, [], report) == ["r2", "r1"] and not report.new
    assert sw.check_releases(FEED, None, ["r1"], report) == ["r2", "r1"]
    assert report.new == ["Open-Meteo release 1.9.0 (2026-12-01), mentions icon, native, visibility"]
    assert sw.check_releases(None, "HTTP 403", ["r1"], report) == ["r1"]
    empty = '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
    assert sw.check_releases(empty, None, ["r1"], report) == ["r1"]


def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "/data/dwd_icon_d2/" in url:
        return httpx.Response(307, headers={"location": "/data/dwd_icon_d2_native/static/meta.json"})
    if "/static/meta.json" in url:
        return meta(1)
    if "/v1/forecast" in url:
        if request.url.params["models"] == "icon_global":
            return httpx.Response(500)
        return httpx.Response(200, json={"hourly": {"visibility": [None, None], "cape": [1, 2]}})
    if "releases.atom" in url:
        return httpx.Response(200, text=FEED)
    if "dwd.de" in url:
        raise httpx.ConnectError("down")
    return httpx.Response(200, text="<h2>Data Sources</h2><p>x</p>")


def test_run_and_main(tmp_path, monkeypatch):
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.open-meteo.com")
    report, state = sw.run(client, {}, NOW)
    assert state["meta"]["dwd_icon_d2"]["moved"] == "/data/dwd_icon_d2_native/static/meta.json"
    assert state["variables"]["icon_global"] == {}
    assert state["releases"] == ["r2", "r1"]
    assert not report.new and "`visibility` is empty from `icon_d2`" in report.still

    # No usage counter and no status file in a test.
    monkeypatch.setattr(sw.source_status, "start", lambda job: None)
    monkeypatch.setattr(sw.call_log, "start", lambda job: None)
    monkeypatch.setattr(sw.call_log, "run_info", lambda *a, **kw: None)
    monkeypatch.setattr(sw.atexit, "register", lambda f: None)
    real_client = httpx.Client
    monkeypatch.setattr(sw.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    issue = tmp_path / "issue.md"
    issue.write_text("old text\n" + sw.STATE_START + json.dumps(state) + sw.STATE_END)
    code = sw.main(["x", str(issue), str(tmp_path / "r.md"), str(tmp_path / "i.md")])
    assert code == 0
    assert "Still open" in (tmp_path / "r.md").read_text()
    assert sw.read_state((tmp_path / "i.md").read_text())["releases"] == ["r2", "r1"]
    (tmp_path / "missing").unlink(missing_ok=True)
    assert sw.main(["x", str(tmp_path / "missing"), str(tmp_path / "r.md"), str(tmp_path / "i.md")]) == 0
