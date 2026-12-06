from datetime import date, timedelta

from rowfrog import limits
from rowfrog.usage import call_weight

TODAY = date(2026, 11, 20)


def _rows(per_day, service="open-meteo", days=14):
    return [{"day": (TODAY - timedelta(days=i)).isoformat(), "service": service, "job": "publish", "calls": per_day(i)} for i in range(days + 1)]


def test_call_weight_follows_open_meteo():
    assert call_weight(5) == 1.0
    assert call_weight(15) == 1.5
    assert call_weight(15, locations=50) == 75.0
    assert call_weight(5, models=10) == 5.0
    assert call_weight(1, days=99) == 1.0  # 1 variable: 0.1 x 7.07 is still under one call
    assert round(call_weight(15, days=28), 2) == 3.0


def test_quiet_use_is_ok():
    rows = _rows(lambda i: 5000) + _rows(lambda i: 100, service="copernicus")
    findings = limits.check(rows, TODAY)
    assert limits.worst(findings) == "ok"


def test_busy_day_warns_and_growth_gives_days_left():
    rows = _rows(lambda i: 7500 if i == 2 else 6000 - 50 * i) + _rows(lambda i: 100, service="copernicus")
    findings = limits.check(rows, TODAY)
    om = [f for f in findings if f.service == "open-meteo"]
    assert om[0].level == "warn" and "75%" in om[0].text
    assert any("days." in f.text for f in om)


def test_month_projection_alerts():
    rows = _rows(lambda i: 2000) + _rows(lambda i: 400, service="copernicus", days=25)
    cop = [f for f in limits.check(rows, TODAY) if f.service == "copernicus"]
    assert cop[-1].level == "alert"  # about 12,000 projected of 10,000


def test_missing_counts_warn():
    findings = limits.check(_rows(lambda i: 3000), TODAY)
    assert [f.level for f in findings if f.service == "copernicus"] == ["warn"]
    assert "no calls reported" in limits.report(findings, TODAY)


def test_cloudflare_figures_warn_near_the_free_plan():
    from rowfrog import cloudflare_usage

    answer = {"data": {"viewer": {"accounts": [{
        "workersInvocationsAdaptive": [
            {"dimensions": {"date": (TODAY - timedelta(days=i)).isoformat()}, "sum": {"requests": 80_000 if i == 1 else 1000}} for i in range(8)
        ],
        "d1AnalyticsAdaptiveGroups": [
            {"dimensions": {"date": (TODAY - timedelta(days=i)).isoformat()}, "sum": {"rowsWritten": 500, "rowsRead": 900}} for i in range(8)
        ],
    }]}}}
    cf = cloudflare_usage.parse(answer)
    rows = _rows(lambda i: 3000) + _rows(lambda i: 100, service="copernicus") + cf
    findings = limits.check(rows, TODAY)
    workers = [f for f in findings if f.service == "cloudflare-workers"]
    assert workers[0].level == "warn" and "80%" in workers[0].text
    assert [f.level for f in findings if f.service == "cloudflare-d1-writes"][0] == "ok"


def test_cloudflare_is_left_out_when_not_read():
    findings = limits.check(_rows(lambda i: 3000) + _rows(lambda i: 100, service="copernicus"), TODAY)
    assert not [f for f in findings if f.service.startswith("cloudflare")]
    assert limits.worst(findings) == "ok"


def test_cloudflare_errors_raise():
    import pytest

    from rowfrog import cloudflare_usage

    with pytest.raises(ValueError):
        cloudflare_usage.parse({"errors": [{"message": "not authorized"}], "data": None})


def test_r2_operations_count_against_the_monthly_free_plan():
    from rowfrog import cloudflare_usage

    def day(i):
        return (TODAY - timedelta(days=i)).isoformat()

    answer = {"data": {"viewer": {"accounts": [{"r2OperationsAdaptiveGroups": [
        *({"dimensions": {"date": day(i), "actionType": "PutObject"}, "sum": {"requests": 45_000}} for i in range(8)),
        *({"dimensions": {"date": day(i), "actionType": "ListObjects"}, "sum": {"requests": 100}} for i in range(8)),
        *({"dimensions": {"date": day(i), "actionType": "GetObject"}, "sum": {"requests": 2_000}} for i in range(8)),
        *({"dimensions": {"date": day(i), "actionType": "DeleteObject"}, "sum": {"requests": 9_999}} for i in range(8)),
    ]}]}}}
    r2 = cloudflare_usage.parse_r2(answer)
    writes = {r["day"]: r["calls"] for r in r2 if r["service"] == "cloudflare-r2-writes"}
    reads = {r["day"]: r["calls"] for r in r2 if r["service"] == "cloudflare-r2-reads"}
    assert writes[day(1)] == 45_100  # puts and listings are class A; deletes are free
    assert reads[day(1)] == 2_000
    findings = limits.check(_rows(lambda i: 3000) + _rows(lambda i: 100, service="copernicus") + r2, TODAY)
    month = [f for f in findings if f.service == "cloudflare-r2-writes"]
    assert month and month[0].level in ("warn", "alert") and "1,000,000 a month" in month[0].text
    assert [f.level for f in findings if f.service == "cloudflare-r2-reads"] == ["ok"]


def test_r2_errors_raise():
    import pytest

    from rowfrog import cloudflare_usage

    with pytest.raises(ValueError):
        cloudflare_usage.parse_r2({"errors": [{"message": "not authorized"}], "data": None})


def test_published_sizes(tmp_path):
    from rowfrog import published_sizes

    for club, n in (("a", 100), ("b", 300)):
        (tmp_path / "clubs" / club).mkdir(parents=True)
        (tmp_path / "clubs" / club / "forecast").write_text("{" + '"x":1,' * n + '"y":0}')
    (tmp_path / "lakes" / "l1").mkdir(parents=True)
    (tmp_path / "lakes" / "l1" / "view").write_text("{}")
    rows = {r["kind"]: r for r in published_sizes.measure(tmp_path)}
    assert rows["Club forecast"]["files"] == 2
    assert rows["Club forecast"]["median_gzip_kb"] < rows["Club forecast"]["median_kb"]
    assert rows["Lake view"]["files"] == 1 and "Lake list" not in rows
    text = published_sizes.report(list(rows.values()))
    assert "## Download sizes" in text and "| Club forecast | 2 |" in text
    assert published_sizes.report([]) == ""


def test_summary_gives_the_numbers_as_data():
    from datetime import datetime, timezone
    rows = _rows(lambda i: 7500 if i == 2 else 6000 - 50 * i)  # copernicus silent -> a note
    data = limits.summary(limits.check(rows, TODAY), datetime(2026, 11, 20, 6, 10, tzinfo=timezone.utc))
    assert data["version"] == 1 and data["time"] == "2026-11-20T06:10:00Z" and data["level"] == "warn"
    om = {s["period"]: s for s in data["services"] if s["key"] == "open-meteo"}
    assert om["day"]["used"] == 7500 and om["day"]["limit"] == 10_000 and om["day"]["share"] == 0.75
    assert om["day"]["level"] == "warn" and om["day"]["name"] == "Weather API (Open-Meteo)"
    assert om["month"]["limit"] == 300_000
    assert {n["key"] for n in data["notes"]} == {"open-meteo", "copernicus"}  # growth warning, silent service


def test_summary_without_the_usage_counter():
    from datetime import datetime, timezone
    data = limits.summary(None, datetime(2026, 11, 20, tzinfo=timezone.utc))
    assert data["level"] == "warn" and data["services"] == [] and data["notes"][0]["key"] == "usage-counter"


def test_r2_query_stays_inside_cloudflares_window(monkeypatch):
    from rowfrog import cloudflare_usage

    asked = {}

    class Client:
        def post(self, url, json, headers, timeout):
            asked.update(json["variables"])

            class Resp:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {"data": {"viewer": {"accounts": []}}}

            return Resp()

    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a")
    assert cloudflare_usage.r2_daily(TODAY, days=35, client=Client()) == []
    span = (date.fromisoformat(asked["e"]) - date.fromisoformat(asked["s"])).days + 1
    assert span <= 32  # Cloudflare: at most 4 weeks and 4 days


def test_published_folder_on_the_managed_pi(tmp_path, monkeypatch):
    from rowfrog import published_sizes

    monkeypatch.delenv("PUBLISHED_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert published_sizes.folder() is None
    (tmp_path / "site" / "v1").mkdir(parents=True)
    assert published_sizes.folder() == tmp_path / "site" / "v1"
    (tmp_path / "data" / "rowfrog" / "site" / "v1").mkdir(parents=True)
    assert published_sizes.folder() == tmp_path / "data" / "rowfrog" / "site" / "v1"


def test_copernicus_units_count_against_their_own_monthly_limit():
    base = _rows(lambda i: 3000) + _rows(lambda i: 100, service="copernicus")
    assert not [f for f in limits.check(base, TODAY) if f.service == "copernicus-units"]  # not reported yet
    findings = limits.check(base + _rows(lambda i: 400, service="copernicus-units"), TODAY)
    units = [f for f in findings if f.service == "copernicus-units"]
    assert units and units[0].level in ("warn", "alert") and "10,000 a month" in units[0].text
    assert [f.level for f in findings if f.service == "copernicus"] == ["ok"]


def test_daily_figures_per_limited_service():
    rows = [
        {"day": "2026-11-28", "service": "open-meteo", "job": "publish", "calls": 5000.5},
        {"day": "2026-11-28", "service": "open-meteo", "job": "model-check", "calls": 300},
        {"day": "2026-11-27", "service": "cloudflare-workers", "calls": 4380},
        {"day": "2026-11-28", "service": "dwd", "job": "publish", "calls": 9},
    ]
    assert limits.daily(rows) == {
        "open-meteo": {"2026-11-28": 5300.5},
        "cloudflare-workers": {"2026-11-27": 4380.0},
    }


def _run(start, end, calls, service="open-meteo"):
    return {"time": end, "day": end[:10], "info": {"start": start}, "lines": [{"service": service, "calls": calls}]}


def test_open_meteo_hour_and_day_are_also_checked_as_any_60_minutes_and_24_hours():
    from datetime import datetime, timezone

    from rowfrog import limits

    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    entries = [
        _run("2026-11-29T04:00:05Z", "2026-11-29T04:11:00Z", 1257),
        _run("2026-11-29T04:30:05Z", "2026-11-29T04:38:00Z", 1304),
        _run("2026-11-29T04:40:00Z", "2026-11-29T04:42:00Z", 110),
        _run("2026-11-29T05:05:00Z", "2026-11-29T05:06:00Z", 40),     # within 60 min of the first run's end
        _run("2026-11-29T06:30:00Z", "2026-11-29T06:31:00Z", 20),
        _run("2026-11-29T06:00:00Z", "2026-11-29T06:01:00Z", 9, service="dwd"),
        _run("2026-11-20T04:00:00Z", "2026-11-20T04:10:00Z", 4000),    # older than 7 days
        {"time": "2026-11-29T07:00:00Z", "day": "2026-11-29", "lines": [{"service": "open-meteo", "calls": 30}]},  # no info: start = end
    ]
    found = {f.period: f for f in limits.window_check(entries, now)}
    assert found["hour"].used == 1257 + 1304 + 110 + 40 and found["hour"].limit == 5000 and found["hour"].level == "ok"
    assert "2026-11-29 04:11 UTC" in found["hour"].text
    assert found["24h"].used == 1257 + 1304 + 110 + 40 + 20 + 30 and found["24h"].limit == 10000


def test_a_busy_hour_warns_from_70_percent():
    from datetime import datetime, timezone

    from rowfrog import limits

    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    entries = [_run("2026-11-29T04:00:00Z", "2026-11-29T04:20:00Z", 2000), _run("2026-11-29T04:50:00Z", "2026-11-29T05:10:00Z", 1600)]
    found = {f.period: f for f in limits.window_check(entries, now)}
    assert found["hour"].level == "warn"  # 3,600 of 5,000 = 72 %
    assert limits.window_check([], now) == []


def test_recent_entries_reads_day_files_and_last_months_pack(tmp_path):
    import gzip
    import json
    from datetime import date

    from rowfrog import call_log

    base = tmp_path / "state" / "call_log"   # the archive sits next to the state folder
    base.mkdir(parents=True)
    (base / "2026-12-01.jsonl").write_text(json.dumps({"day": "2026-12-01", "run": "a"}) + "\n{half", encoding="utf-8")
    pack = tmp_path / "archive" / "2026" / "call_log_2026-11.jsonl.gz"
    pack.parent.mkdir(parents=True)
    pack.write_bytes(gzip.compress((json.dumps({"day": "2026-11-30", "run": "b"}) + "\n" + json.dumps({"day": "2026-11-01", "run": "old"}) + "\n").encode()))
    runs = {e["run"] for e in call_log.recent_entries(base, date(2026, 12, 1))}
    assert runs == {"a", "b"}
    assert call_log.recent_entries(None, date(2026, 12, 1)) == []


def test_r2_is_projected_over_its_billing_period_from_the_10th():
    from datetime import date

    from rowfrog import limits

    assert limits.month_period(date(2026, 11, 29), 10) == (date(2026, 11, 10), date(2026, 12, 10))
    assert limits.month_period(date(2026, 12, 4), 10) == (date(2026, 11, 10), date(2026, 12, 10))
    assert limits.month_period(date(2026, 12, 31)) == (date(2026, 12, 1), date(2027, 1, 1))
    rows = [{"day": f"2026-11-{d:02d}", "service": "cloudflare-r2-writes", "job": "all", "calls": 9000} for d in range(1, 29)]
    f = next(f for f in limits.check(rows, date(2026, 11, 29)) if f.service == "cloudflare-r2-writes" and f.period == "month")
    assert f.used == 19 * 9000 + 11 * 9000  # 10-28 Nov so far, 29 Nov to 9 Dec at 9,000 a day
    assert "2026-11-10 to 2026-12-09" in f.text


def test_r2_storage_against_10_gb():
    from rowfrog import cloudflare_usage, limits

    answer = {"data": {"viewer": {"accounts": [{"r2StorageAdaptiveGroups": [
        {"max": {"payloadSize": 1, "metadataSize": 0, "objectCount": 1}, "dimensions": {"date": "2026-11-28", "bucketName": "rowfrog-api"}},
        {"max": {"payloadSize": 205_000_000, "metadataSize": 950_000, "objectCount": 1890}, "dimensions": {"date": "2026-11-29", "bucketName": "rowfrog-api"}},
        {"max": {"payloadSize": 0, "metadataSize": 0, "objectCount": 10}, "dimensions": {"date": "2026-11-29", "bucketName": "other"}}]}]}}}
    stored = cloudflare_usage.parse_r2_storage(answer)
    assert stored == {"day": "2026-11-29", "bytes": 205_950_000, "objects": 1900}
    f = limits.storage_finding(stored)
    assert f.level == "ok" and round(f.used, 2) == 205.95 and f.limit == 10_000 and "1,900 files" in f.text
    assert limits.storage_finding(None) is None
