"""Daily Cloudflare figures for the free-plan limits: Worker requests, D1 rows, R2 operations.

Every request to api.rowfrog.com passes the usage counter Worker, and each
club or lake load writes a row to its D1 database. On the free plan both
stop at a daily limit (see limits.LIMITS), so the daily Usage limits check
reads them from Cloudflare's GraphQL analytics with the deploy token
(CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID) and warns before they run out.

Since Nov 2026 the published files live in the R2 bucket the Pi fills and the
Worker reads, so R2's free monthly operations count too: writes and listings
(class A, the Pi's uploads) and reads (class B, one per /v1 file served).
R2 has its own query, so a token without R2 analytics still gets the rest.

Rows come back in the same shape as usage.budget(): day, service, calls.
"""

from __future__ import annotations

import os
from datetime import date, timedelta

import httpx

GRAPHQL_URL = "https://api.cloudflare.com/client/v4/graphql"

QUERY = """query($a: String!, $s: Date!, $e: Date!) { viewer { accounts(filter: {accountTag: $a}) {
  workersInvocationsAdaptive(limit: 1000, filter: {date_geq: $s, date_leq: $e}) { sum { requests } dimensions { date } }
  d1AnalyticsAdaptiveGroups(limit: 1000, filter: {date_geq: $s, date_leq: $e}) { sum { rowsWritten rowsRead } dimensions { date } }
} } }"""

R2_QUERY = """query($a: String!, $s: Date!, $e: Date!) { viewer { accounts(filter: {accountTag: $a}) {
  r2OperationsAdaptiveGroups(limit: 10000, filter: {date_geq: $s, date_leq: $e}) { sum { requests } dimensions { date actionType } }
} } }"""

# The buckets' stored bytes and objects per day and bucket, for R2's free 10 GB (query tried
# on the Pi with its token on 29 Nov 2026: 1,898 files, 0.21 GB).
R2_STORAGE_QUERY = """query($a: String!, $s: Date!, $e: Date!) { viewer { accounts(filter: {accountTag: $a}) {
  r2StorageAdaptiveGroups(limit: 1000, filter: {date_geq: $s, date_leq: $e}) {
    max { payloadSize metadataSize objectCount } dimensions { date bucketName } }
} } }"""

# Cloudflare's R2 price list: class A changes or lists, class B reads; deletes are free.
R2_CLASS_A = {
    "ListBuckets", "PutBucket", "ListObjects", "PutObject", "CopyObject", "CompleteMultipartUpload",
    "CreateMultipartUpload", "UploadPart", "UploadPartCopy", "ListMultipartUploads", "ListParts",
    "PutBucketEncryption", "PutBucketCors", "PutBucketLifecycleConfiguration", "PutBucketStorageClass",
    "LifecycleStorageTierTransition",
}
R2_CLASS_B = {
    "HeadBucket", "HeadObject", "GetObject", "UsageSummary", "GetBucketEncryption", "GetBucketLocation",
    "GetBucketCors", "GetBucketLifecycleConfiguration",
}


def parse(answer: dict) -> list[dict]:
    """Budget-shaped rows from the GraphQL answer; all Workers of the account count together."""
    if answer.get("errors"):
        raise ValueError(answer["errors"][0].get("message", "GraphQL error"))
    rows = []
    for account in answer["data"]["viewer"]["accounts"]:
        for r in account.get("workersInvocationsAdaptive") or []:
            rows.append({"day": r["dimensions"]["date"], "service": "cloudflare-workers", "job": "all", "calls": r["sum"]["requests"]})
        for r in account.get("d1AnalyticsAdaptiveGroups") or []:
            day = r["dimensions"]["date"]
            rows.append({"day": day, "service": "cloudflare-d1-writes", "job": "all", "calls": r["sum"]["rowsWritten"]})
            rows.append({"day": day, "service": "cloudflare-d1-reads", "job": "all", "calls": r["sum"]["rowsRead"]})
    return rows


def parse_r2(answer: dict) -> list[dict]:
    """Class A and class B rows per day from the R2 answer (unknown kinds count as class A, to be safe)."""
    if answer.get("errors"):
        raise ValueError(answer["errors"][0].get("message", "GraphQL error"))
    totals: dict[tuple[str, str], int] = {}
    for account in answer["data"]["viewer"]["accounts"]:
        for r in account.get("r2OperationsAdaptiveGroups") or []:
            action = r["dimensions"]["actionType"]
            if action.startswith("Delete") or action == "AbortMultipartUpload":
                continue
            service = "cloudflare-r2-reads" if action in R2_CLASS_B else "cloudflare-r2-writes"
            key = (r["dimensions"]["date"], service)
            totals[key] = totals.get(key, 0) + r["sum"]["requests"]
    return [{"day": day, "service": service, "job": "all", "calls": n} for (day, service), n in sorted(totals.items())]


def _ask(query: str, variables: dict, token: str, client: httpx.Client | None) -> dict:
    c = client or httpx.Client()
    resp = c.post(GRAPHQL_URL, json={"query": query, "variables": variables}, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    resp.raise_for_status()
    return resp.json()


# Cloudflare answers R2 queries over at most 4 weeks and 4 days (32 days, end day included).
R2_MAX_DAYS = 30


def r2_daily(today: date, days: int = R2_MAX_DAYS, client: httpx.Client | None = None) -> list[dict] | None:
    """R2 operations for the last `days` days (enough for the month so far); None when they cannot be read."""
    token, account = os.environ.get("CLOUDFLARE_API_TOKEN"), os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    if not token or not account:
        return None
    days = min(days, R2_MAX_DAYS)
    variables = {"a": account, "s": (today - timedelta(days=days)).isoformat(), "e": today.isoformat()}
    try:
        return parse_r2(_ask(R2_QUERY, variables, token, client))
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        print(f"Cloudflare R2 analytics: {e!r}")
        return None


def parse_r2_storage(answer: dict) -> dict | None:
    """{"day", "bytes", "objects"} of all buckets together on the newest day; None when there is no row."""
    if answer.get("errors"):
        raise ValueError(answer["errors"][0].get("message", "GraphQL error"))
    days: dict[str, dict] = {}
    for account in answer["data"]["viewer"]["accounts"]:
        for r in account.get("r2StorageAdaptiveGroups") or []:
            m = r["max"]
            d = days.setdefault(r["dimensions"]["date"], {"day": r["dimensions"]["date"], "bytes": 0, "objects": 0})
            d["bytes"] += int(m.get("payloadSize") or 0) + int(m.get("metadataSize") or 0)
            d["objects"] += int(m.get("objectCount") or 0)
    return days[max(days)] if days else None


def r2_storage(today: date, client: httpx.Client | None = None) -> dict | None:
    """What R2 holds now (the newest day of the last 3); None when it cannot be read."""
    token, account = os.environ.get("CLOUDFLARE_API_TOKEN"), os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    if not token or not account:
        return None
    variables = {"a": account, "s": (today - timedelta(days=3)).isoformat(), "e": today.isoformat()}
    try:
        return parse_r2_storage(_ask(R2_STORAGE_QUERY, variables, token, client))
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        print(f"Cloudflare R2 storage: {e!r}")
        return None


def daily(today: date, days: int = 14, client: httpx.Client | None = None) -> list[dict] | None:
    """The last `days` days; None without the token or when Cloudflare does not answer."""
    token, account = os.environ.get("CLOUDFLARE_API_TOKEN"), os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    if not token or not account:
        return None
    variables = {"a": account, "s": (today - timedelta(days=days)).isoformat(), "e": today.isoformat()}
    try:
        return parse(_ask(QUERY, variables, token, client))
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        print(f"Cloudflare analytics: {e!r}")
        return None


# The app side (decision 0069, option D): what phones, widgets and the website ask
# api.rowfrog.com for, by kind, from Cloudflare's own request analytics. Nothing is
# counted in the Worker for it, so it costs no D1 writes. Some paths match two
# patterns ("%" spans folders): app_kinds() takes those apart.
APP_HOST = "api.rowfrog.com"
APP_PATHS = {
    "v1": "/v1/%",
    "club-forecast": "/v1/clubs/%/forecast",   # includes club-models' .../models/<m>/forecast
    "club-models": "/v1/clubs/%/models/%",
    "lake-view": "/v1/lakes/%/view",
    "maps": "/v1/maps/%",
    "pictures": "/v1/%.jpg",
    "status": "/v1/status/%",
}
# The Pi pages (Cloudflare Tunnel + Access, owner OK 6 Dec 2026; addresses owner 25 Dec 2026): all
# requests to each address, one kind per address, named by its first label. They run through no
# Worker, so this is the only place their visits are counted.
MONITOR_HOSTS = ("monitors.rowfrog.com", "monitors-rowfrog.rowfrog.com",
                 "monitors-raspiminga.rowfrog.com", "monitors-raspiwoid.rowfrog.com")
MONITOR_KINDS = {host.split(".")[0]: host for host in MONITOR_HOSTS}


def app_query() -> str:
    parts = [f'all: httpRequestsAdaptiveGroups(limit: 1, filter: {{datetime_geq: $s, datetime_lt: $e, clientRequestHTTPHost: "{APP_HOST}"}}) {{ count }}']
    for kind, pattern in APP_PATHS.items():
        alias = kind.replace("-", "_")
        parts.append(
            f'{alias}: httpRequestsAdaptiveGroups(limit: 1, filter: {{datetime_geq: $s, datetime_lt: $e, '
            f'clientRequestHTTPHost: "{APP_HOST}", clientRequestPath_like: "{pattern}"}}) {{ count }}'
        )
    for kind, host in MONITOR_KINDS.items():
        parts.append(f'{kind.replace("-", "_")}: httpRequestsAdaptiveGroups(limit: 1, filter: {{datetime_geq: $s, datetime_lt: $e, '
                     f'clientRequestHTTPHost: "{host}"}}) {{ count }}')
    return "query($z: String!, $s: Time!, $e: Time!) { viewer { zones(filter: {zoneTag: $z}) {\n  " + "\n  ".join(parts) + "\n} } }"


def app_kinds(answer: dict) -> dict[str, int]:
    """Requests by kind for one day: club-forecast, club-models, lake-view, maps, pictures,
    status, other-files (the rest of /v1), backend (the jobs' /usage, /budget, /calls) and one
    kind per Pi page address (MONITOR_KINDS: every request to it, e.g. monitors for monitors.rowfrog.com)."""
    if answer.get("errors"):
        raise ValueError(answer["errors"][0].get("message", "GraphQL error"))
    zones = answer["data"]["viewer"]["zones"]
    if not zones:
        raise ValueError("zone not found")
    zone = zones[0]

    def n(alias: str) -> int:
        groups = zone.get(alias) or []
        return int(sum(g.get("count") or 0 for g in groups))

    got = {kind: n(kind.replace("-", "_")) for kind in APP_PATHS}
    total, v1 = n("all"), got.pop("v1")
    got["club-forecast"] = max(got["club-forecast"] - got["club-models"], 0)
    got["other-files"] = max(v1 - sum(got.values()), 0)
    got["backend"] = max(total - v1, 0)
    for kind in MONITOR_KINDS:  # other hosts: not part of "all", which is api.rowfrog.com
        got[kind] = n(kind.replace("-", "_"))
    return got


def zone_id(token: str, client: httpx.Client | None = None) -> str | None:
    """CLOUDFLARE_ZONE_ID, else looked up by name (needs the token's Zone read right)."""
    configured = os.environ.get("CLOUDFLARE_ZONE_ID", "").strip()
    if configured:
        return configured
    c = client or httpx.Client()
    resp = c.get("https://api.cloudflare.com/client/v4/zones", params={"name": "rowfrog.com"},
                 headers={"Authorization": f"Bearer {token}"}, timeout=30)
    resp.raise_for_status()
    found = resp.json().get("result") or []
    return found[0]["id"] if found else None


def app_requests(day: date, client: httpx.Client | None = None) -> dict[str, int] | None:
    """The app side's requests on `day` (UTC) by kind; None when they cannot be read."""
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not token:
        return None
    try:
        zone = zone_id(token, client)
        if not zone:
            raise ValueError("zone rowfrog.com not found")
        start = f"{day.isoformat()}T00:00:00Z"
        end = f"{(day + timedelta(days=1)).isoformat()}T00:00:00Z"
        return app_kinds(_ask(app_query(), {"z": zone, "s": start, "e": end}, token, client))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as e:
        print(f"Cloudflare request analytics (app side): {e!r}")
        return None
