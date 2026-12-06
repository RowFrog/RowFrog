// Usage counter for the Row Frog backend.
//
// Sits in front of api.rowfrog.com (GitHub Pages today, a rented server
// later) and passes every request through unchanged. For a club forecast or
// a lake view it adds 1 to that club's or lake's count for the day, so the
// forecast job can refresh used places more often. Only the day, the club or
// lake id and the count are stored: no addresses, devices or other details.
//
// The forecast jobs also report how many calls they made to Open-Meteo and
// Copernicus, so a daily check can warn before the free limits are reached.
//
//   GET  /usage?days=7    clubs and lakes loaded in the last days    (key needed)
//   GET  /budget?days=35  calls per day and service                  (key needed)
//   POST /budget          {"service", "job", "calls"} adds calls     (key needed)
//   GET  /calls?days=35   calls by job, service, category and part   (key needed)
//   GET  /costs           the Costs page, behind Cloudflare Access (costs.js)
//   POST /calls           {"run", "job", "lines": [...], "info": {...}} one run's lines by category
//                         and the run itself (start, seconds, status, net, summary, failures),
//                         sent once per run (backend/rowfrog/call_log.py; key needed)
//   GET  /runs?days=7     the job runs, newest first                           (key needed)
//   GET  /reports?days=35 the daily budget check's reports              (key needed)
//   POST /reports         {"kind": "budget", "day", "time", "summary", "markdown"}, once a
//                         day from the budget check; sent again it replaces (key needed)
//   POST /places          {"day", "places": [{"kind", "id", "used", "fresh", "points", "calls"}]}
//                         what each club and lake cost that UTC day, once after the day from
//                         the forecast run (backend/rowfrog/place_log.py); sent again it
//                         replaces the day (key needed)
//
// The key is the Worker secret USAGE_KEY, sent as "Authorization: Bearer <key>".
//
// It also gives every file a tag made from its content (ETag). GitHub Pages
// tags a file anew on every publish, every 30 minutes, even when its bytes did
// not change, so the app downloaded satellite pictures, map tiles and lists
// again each time. Now an unchanged file answers "304 Not Modified" (owner, 6
// Nov 2026). Forecasts change on every run (warnings check time, radar).
//
// Forecasts from the Raspberry Pi (since Nov 2026): when the Worker has an R2
// bucket bound as FILES, the /v1/ files come from that bucket, which the Pi
// fills after every forecast run (scripts/local/pi/run-publish.sh). With no
// FILES binding everything passes through to GitHub Pages as before.
//
// Only real use counts (owner, 19 Nov 2026, decision 0051): the app and widget
// with a stamped build number (User-Agent "RowFrog/885 …", "RowFrogWidget/885
// …"), and the website (Origin or Referer rowfrog.com). Builds without a stamp
// (build 1: CI tap tests), curl and other scripts, and any request with the
// header "X-RowFrog-Test" still get the file but are not counted. On 17 Nov
// such requests made 37 clubs "used" instead of about 10.

import { costs, isCostsPath, runRow, withSummary } from "./costs.js";
import { DETAIL_DAYS, PLACE_DAYS, monthTotals } from "./retention.js";

const COUNTED = /^\/v1\/(clubs|lakes)\/([a-z0-9][a-z0-9-]{0,79})\/(forecast|view)$/;
const KEEP_DAYS = 120; // how far back a job may still send lines (the Pi's outbox) and runs are kept

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/usage" || url.pathname === "/budget" || url.pathname === "/calls" || url.pathname === "/reports" || url.pathname === "/runs" || url.pathname === "/places") {
      return api(request, env, url);
    }
    if (isCostsPath(url.pathname)) {
      return costs(request, env, url);
    }
    const response = await tagged(request, url, env);
    const match = url.pathname.match(COUNTED);
    if (match && request.method === "GET" && response.ok && realUse(request)) {
      const kind = match[1] === "clubs" ? "club" : "lake";
      ctx.waitUntil(count(env, kind, match[2]).catch(() => {}));
    }
    return response;
  },

  async scheduled(event, env) {
    const oldest = day(-KEEP_DAYS), detail = day(-DETAIL_DAYS);
    await env.DB.batch([
      ...monthTotals(env),
      env.DB.prepare("DELETE FROM hits WHERE day < ?").bind(detail),
      env.DB.prepare("DELETE FROM budget WHERE day < ?").bind(detail),
      env.DB.prepare("DELETE FROM calls WHERE day < ?").bind(detail),
      env.DB.prepare("DELETE FROM reports WHERE day < ?").bind(detail),
      env.DB.prepare("DELETE FROM places WHERE day < ?").bind(day(-PLACE_DAYS)),
      env.DB.prepare("DELETE FROM runs WHERE day < ?").bind(oldest),
      env.DB.prepare("DELETE FROM call_runs WHERE day < ?").bind(oldest),
    ]);
  },
};

// Files above this size pass through with GitHub's own tag (hashing them would take too long).
const TAG_MAX_BYTES = 2 * 1024 * 1024;

async function tagged(request, url, env) {
  if (env.FILES && url.pathname.startsWith("/v1/")) {
    return fromBucket(request, url, env.FILES);
  }
  if (request.method !== "GET" || !url.pathname.startsWith("/v1/")) {
    return fetch(request);
  }
  // Ask GitHub for the whole file: its own tag changes with every publish anyway.
  const headers = new Headers(request.headers);
  headers.delete("if-none-match");
  headers.delete("if-modified-since");
  const upstream = await fetch(new Request(request, { headers }));
  const size = Number(upstream.headers.get("content-length") || 0);
  if (upstream.status !== 200 || size > TAG_MAX_BYTES) {
    return upstream;
  }
  const body = await upstream.arrayBuffer();
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", body));
  const etag = `W/"rf-${[...digest.slice(0, 12)].map((b) => b.toString(16).padStart(2, "0")).join("")}"`;
  const out = new Headers(upstream.headers);
  out.set("etag", etag);
  out.delete("last-modified");
  out.delete("content-length");
  const asked = (request.headers.get("if-none-match") || "").split(",").map((t) => t.trim().replace(/^W\//, ""));
  if (asked.includes(etag.replace(/^W\//, ""))) {
    out.delete("content-type");
    out.delete("content-encoding");
    return new Response(null, { status: 304, headers: out });
  }
  return new Response(body, { status: 200, headers: out });
}

// The headers GitHub Pages gave the files, which the app and the website
// (another origin, rowfrog.com) rely on: open to every origin, 10 minutes.
const BUCKET_HEADERS = { "access-control-allow-origin": "*", "cache-control": "max-age=600" };

function contentType(path) {
  if (path.endsWith(".jpg")) return "image/jpeg";
  if (path.endsWith(".png")) return "image/png";
  // The weather map tiles (maps/<tile>/<value>) are raw deflate bytes.
  if (path.startsWith("/v1/maps/") && path !== "/v1/maps/index") return "application/octet-stream";
  return "application/json; charset=utf-8";
}

async function fromBucket(request, url, bucket) {
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: { ...BUCKET_HEADERS, "access-control-allow-methods": "GET, HEAD" } });
  }
  if (request.method !== "GET" && request.method !== "HEAD") {
    return new Response("method not allowed", { status: 405, headers: BUCKET_HEADERS });
  }
  const key = decodeURIComponent(url.pathname.slice(1));
  if (key.includes("..") || key.endsWith("/")) {
    return new Response("not found", { status: 404, headers: BUCKET_HEADERS });
  }
  // The tag is R2's own fingerprint of the file, made when the Pi uploads it (its MD5), so an
  // unchanged file answers "304" without being hashed here (review of 29 Nov 2026). The Worker
  // compares the tags itself rather than asking R2 with onlyIf: that is the same one class B read,
  // but R2's metrics logged every unchanged file as a "412 Precondition Failed" (30 Nov 2026).
  const asked = bucketTag(request.headers.get("if-none-match"));
  const object = await bucket.get(key);
  if (!object) {
    return new Response("not found", { status: 404, headers: { ...BUCKET_HEADERS, "content-type": "text/plain" } });
  }
  const headers = new Headers({ ...BUCKET_HEADERS, etag: `W/"rf2-${object.etag}"`, "content-type": contentType(url.pathname) });
  // The phone's copy is the file as it is now: drop the body unread.
  if (asked && asked === object.etag) {
    await object.body.cancel();
    headers.delete("content-type");
    return new Response(null, { status: 304, headers });
  }
  return new Response(request.method === "HEAD" ? null : object.body, { status: 200, headers });
}

/** R2's fingerprint from an If-None-Match this Worker gave out ("W/\"rf2-<etag>\""); null for any other. */
function bucketTag(header) {
  for (const tag of (header || "").split(",")) {
    const found = tag.trim().match(/^(?:W\/)?"rf2-([0-9a-f-]+)"$/);
    if (found) return found[1];
  }
  return null;
}

function day(offsetDays = 0) {
  return new Date(Date.now() + offsetDays * 86400000).toISOString().slice(0, 10);
}

const APP = /^RowFrog(?:Widget)?\/(\d+)\b/;
const WEBSITE = new Set(["rowfrog.com", "www.rowfrog.com"]);

function realUse(request) {
  if (request.headers.has("x-rowfrog-test")) return false;
  const app = (request.headers.get("user-agent") || "").match(APP);
  if (app) return Number(app[1]) > 1;
  for (const name of ["origin", "referer"]) {
    try {
      if (WEBSITE.has(new URL(request.headers.get(name)).hostname)) return true;
    } catch {
      // missing or not a URL
    }
  }
  return false;
}

async function count(env, kind, id) {
  await env.DB.prepare(
    "INSERT INTO hits (day, kind, id, n) VALUES (?, ?, ?, 1) ON CONFLICT (day, kind, id) DO UPDATE SET n = n + 1"
  )
    .bind(day(), kind, id)
    .run();
}

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}

function days(url, fallback) {
  const n = parseInt(url.searchParams.get("days") || "", 10);
  return Number.isFinite(n) ? Math.min(Math.max(n, 1), KEEP_DAYS) : fallback;
}

async function api(request, env, url) {
  const auth = request.headers.get("authorization") || "";
  if (!env.USAGE_KEY || auth !== `Bearer ${env.USAGE_KEY}`) {
    return json({ error: "key needed" }, 401);
  }

  if (url.pathname === "/usage" && request.method === "GET") {
    const n = days(url, 7);
    const { results } = await env.DB.prepare(
      "SELECT kind, id, SUM(n) AS n FROM hits WHERE day >= ? GROUP BY kind, id"
    )
      .bind(day(-(n - 1)))
      .all();
    const out = { days: n, clubs: {}, lakes: {} };
    for (const r of results) out[r.kind === "club" ? "clubs" : "lakes"][r.id] = r.n;
    return json(out);
  }

  if (url.pathname === "/budget" && request.method === "GET") {
    const n = days(url, 35);
    const { results } = await env.DB.prepare(
      "SELECT day, service, job, calls FROM budget WHERE day >= ? ORDER BY day"
    )
      .bind(day(-(n - 1)))
      .all();
    return json({ days: n, rows: results });
  }

  if (url.pathname === "/budget" && request.method === "POST") {
    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: "JSON body needed" }, 400);
    }
    const { service, job, calls } = body || {};
    const name = /^[a-z0-9-]{1,40}$/;
    if (!name.test(service || "") || !name.test(job || "") || !(typeof calls === "number" && calls >= 0 && calls < 1e7)) {
      return json({ error: "service, job and calls needed" }, 400);
    }
    await env.DB.prepare(
      "INSERT INTO budget (day, service, job, calls) VALUES (?, ?, ?, ?) ON CONFLICT (day, service, job) DO UPDATE SET calls = calls + excluded.calls"
    )
      .bind(day(), service, job, calls)
      .run();
    return json({ ok: true });
  }

  if (url.pathname === "/calls" && request.method === "GET") {
    const n = days(url, 35);
    const { results } = await env.DB.prepare(
      "SELECT day, job, service, category, part, requests, failed, offline, points, calls, variables, bytes_in, bytes_out FROM calls WHERE day >= ? ORDER BY day, job, service, category, part"
    )
      .bind(day(-(n - 1)))
      .all();
    return json({ days: n, rows: results });
  }

  if (url.pathname === "/calls" && request.method === "POST") {
    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: "JSON body needed" }, 400);
    }
    const checked = callLines(body);
    if (typeof checked === "string") return json({ error: checked }, 400);
    const seen = await env.DB.prepare("SELECT run FROM call_runs WHERE run = ?").bind(checked.run).first();
    if (seen) return json({ ok: true, again: true });
    // One transaction: the lines and the run's mark together, or nothing.
    const statements = checked.lines.map((l) =>
      env.DB.prepare(
        "INSERT INTO calls (day, job, service, category, part, requests, failed, offline, points, calls, variables, bytes_in, bytes_out) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) " +
          "ON CONFLICT (day, job, service, category, part) DO UPDATE SET requests = requests + excluded.requests, " +
          "failed = failed + excluded.failed, offline = offline + excluded.offline, points = points + excluded.points, " +
          "calls = calls + excluded.calls, variables = CASE WHEN excluded.variables = '' THEN variables ELSE excluded.variables END, " +
          "bytes_in = bytes_in + excluded.bytes_in, bytes_out = bytes_out + excluded.bytes_out"
      ).bind(checked.day, checked.job, l.service, l.category, l.part, l.requests, l.failed, l.offline, l.points, l.calls, l.variables, l.bytes_in, l.bytes_out)
    );
    statements.push(env.DB.prepare("INSERT INTO call_runs (run, day) VALUES (?, ?)").bind(checked.run, checked.day));
    const i = checked.info;
    if (i) {
      statements.push(env.DB.prepare(
        "INSERT OR IGNORE INTO runs (run, day, job, start, seconds, status, net, summary, failures) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
      ).bind(checked.run, checked.day, checked.job, i.start, i.seconds, i.status, i.net, i.summary, i.failures));
    }
    await env.DB.batch(statements);
    return json({ ok: true, lines: checked.lines.length });
  }

  if (url.pathname === "/runs" && request.method === "GET") {
    const n = days(url, 7);
    const { results } = await env.DB.prepare("SELECT * FROM runs WHERE day >= ? ORDER BY start DESC").bind(day(-(n - 1))).all();
    return json({ days: n, rows: results.map(runRow) });
  }

  if (url.pathname === "/reports" && request.method === "GET") {
    const n = days(url, 35);
    const { results } = await env.DB.prepare("SELECT day, kind, time, summary, markdown FROM reports WHERE day >= ? ORDER BY day, kind")
      .bind(day(-(n - 1)))
      .all();
    return json({ days: n, rows: results.map(withSummary) });
  }

  if (url.pathname === "/reports" && request.method === "POST") {
    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: "JSON body needed" }, 400);
    }
    const checked = report(body);
    if (typeof checked === "string") return json({ error: checked }, 400);
    await env.DB.prepare(
      "INSERT INTO reports (day, kind, time, summary, markdown) VALUES (?, ?, ?, ?, ?) " +
        "ON CONFLICT (day, kind) DO UPDATE SET time = excluded.time, summary = excluded.summary, markdown = excluded.markdown"
    )
      .bind(checked.day, checked.kind, checked.time, checked.summary, checked.markdown)
      .run();
    return json({ ok: true });
  }

  if (url.pathname === "/places" && request.method === "POST") {
    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: "JSON body needed" }, 400);
    }
    const checked = placeRows(body);
    if (typeof checked === "string") return json({ error: checked }, 400);
    // One transaction: the day's rows replace the day's old ones, or nothing changes.
    // D1 takes at most 100 values per statement: 14 rows of 7.
    const statements = [env.DB.prepare("DELETE FROM places WHERE day = ?").bind(checked.day)];
    for (let i = 0; i < checked.places.length; i += PLACE_CHUNK) {
      const chunk = checked.places.slice(i, i + PLACE_CHUNK);
      statements.push(env.DB.prepare(
        "INSERT OR REPLACE INTO places (day, kind, id, used, fresh, points, calls) VALUES " + chunk.map(() => "(?, ?, ?, ?, ?, ?, ?)").join(", ")
      ).bind(...chunk.flatMap((p) => [checked.day, p.kind, p.id, p.used ? 1 : 0, p.fresh, p.points, p.calls])));
    }
    await env.DB.batch(statements);
    return json({ ok: true, places: checked.places.length });
  }

  return json({ error: "not found" }, 404);
}

const PLACE_KINDS = new Set(["club", "lake"]);
const PLACE_ID = /^[a-z0-9][a-z0-9-]{0,79}$/;
const MAX_PLACES = 3000;
const PLACE_CHUNK = 14;

// The checked day of places, or what is wrong with it. Only finished days (before today, UTC).
function placeRows(body) {
  const when = body && body.day;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(when || "") || when < day(-KEEP_DAYS) || when > day()) return "day needed (within the kept days)";
  const places = body.places;
  if (!Array.isArray(places) || places.length > MAX_PLACES) return `at most ${MAX_PLACES} places needed`;
  const seen = new Set();
  for (const p of places) {
    if (!p || !PLACE_KINDS.has(p.kind) || !PLACE_ID.test(p.id || "")) return "places: kind club or lake, and id";
    if (typeof p.used !== "boolean" || !whole(p.fresh, 10000)) return "places: used and fresh needed";
    for (const v of [p.points, p.calls]) if (!(typeof v === "number" && Number.isFinite(v) && v >= 0 && v < 1e7)) return "places: points and calls needed";
    const key = `${p.kind}/${p.id}`;
    if (seen.has(key)) return `places: ${key} twice`;
    seen.add(key);
  }
  return { day: when, places };
}

const REPORT_KINDS = new Set(["budget"]);
const REPORT_MAX = 200000; // characters of Markdown, and of the summary as JSON

// The checked report, or what is wrong with it.
function report(body) {
  const { kind, time, summary, markdown } = body || {};
  const when = body && body.day;
  if (!REPORT_KINDS.has(kind)) return "kind needed";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(when || "") || when < day(-KEEP_DAYS) || when > day(1)) return "day needed (within the kept days)";
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(time || "")) return "time needed";
  if (!summary || typeof summary !== "object" || Array.isArray(summary)) return "summary needed";
  const text = JSON.stringify(summary);
  if (text.length > REPORT_MAX) return "summary too long";
  if (typeof markdown !== "string" || markdown.length > REPORT_MAX) return "markdown needed";
  return { kind, day: when, time, summary: text, markdown };
}

const NAME = /^[a-z0-9-]{1,40}$/;
const RUN = /^[A-Za-z0-9-]{1,80}$/;
const VARIABLES = /^[a-z0-9_,]{0,600}$/;
const PARTS = new Set(["used", "other", "all"]);
const MAX_LINES = 300;

function whole(value, most) {
  return Number.isInteger(value) && value >= 0 && value <= most;
}

// The checked run, or what is wrong with it. A line's day may be up to KEEP_DAYS back
// (lines the Pi could not send at once) and never after tomorrow (clocks differ a little).
function callLines(body) {
  const { run, job, lines } = body || {};
  const when = body && body.day;
  if (!RUN.test(run || "") || !NAME.test(job || "")) return "run and job needed";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(when || "") || when < day(-KEEP_DAYS) || when > day(1)) return "day needed (within the kept days)";
  // A run without outside requests sends no lines, only its info.
  if (!Array.isArray(lines) || lines.length > MAX_LINES || (lines.length === 0 && !body.info)) return `1 to ${MAX_LINES} lines needed`;
  const out = [];
  for (const l of lines) {
    if (!l || !NAME.test(l.service || "") || !NAME.test(l.category || "") || !PARTS.has(l.part)) return "service, category and part needed";
    if (!whole(l.requests, 1e6) || !whole(l.failed, 1e6) || !whole(l.offline ?? 0, 1e6) || !whole(l.points, 1e8)) return "counts needed";
    if (!(typeof l.calls === "number" && l.calls >= 0 && l.calls < 1e7)) return "calls needed";
    // Bytes (decision 0098): optional, lines from before them count 0; at most 1 TB a line.
    if (!whole(l.bytes_in ?? 0, 1e12) || !whole(l.bytes_out ?? 0, 1e12)) return "bytes: whole numbers";
    const variables = l.variables ?? "";
    if (typeof variables !== "string" || !VARIABLES.test(variables)) return "variables: names with commas";
    out.push({ ...l, offline: l.offline ?? 0, variables, bytes_in: l.bytes_in ?? 0, bytes_out: l.bytes_out ?? 0 });
  }
  let info = null;
  if (body.info !== undefined) {
    info = runInfo(body.info);
    if (typeof info === "string") return info;
  }
  return { run, job, day: when, lines: out, info };
}

const STATUS = /^[a-z0-9-]{1,20}$/;
const INFO_MAX = 4000; // characters of JSON for the summary and for the failures
const MAX_FAILURES = 50;

// The run's info (call_log.info_for), checked; summary and failures as JSON text.
function runInfo(i) {
  if (!i || typeof i !== "object" || Array.isArray(i)) return "info: an object";
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(i.start || "")) return "info.start needed";
  if (!whole(i.seconds, 86400)) return "info.seconds needed";
  if (!STATUS.test(i.status || "") || !/^[a-z]{1,12}$/.test(i.net || "")) return "info.status and info.net needed";
  const summary = i.summary ?? {};
  if (typeof summary !== "object" || Array.isArray(summary) || summary === null) return "info.summary: an object";
  const failures = i.failures ?? [];
  if (!Array.isArray(failures) || failures.length > MAX_FAILURES) return `info.failures: at most ${MAX_FAILURES}`;
  for (const f of failures) {
    if (!f || !NAME.test(f.service || "") || !NAME.test(f.category || "") || !whole(f.failed, 1e6)) return "info.failures: service, category, failed";
    const reasons = f.reasons ?? {};
    if (typeof reasons !== "object" || Array.isArray(reasons)) return "info.failures: reasons an object";
    for (const [k, v] of Object.entries(reasons)) if (!STATUS.test(k) || !whole(v, 1e6)) return "info.failures: reason names and counts";
  }
  const s = JSON.stringify(summary), f = JSON.stringify(failures);
  if (s.length > INFO_MAX || f.length > INFO_MAX) return "info too long";
  return { start: i.start, seconds: i.seconds, status: i.status, net: i.net, summary: s, failures: f };
}
