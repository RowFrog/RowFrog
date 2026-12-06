// The usage counter (cloudflare/usage): passes every request through, counts
// club and lake loads per day, and keeps the jobs' call totals behind a key.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { afterEach, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import worker from "../usage/src/index.js";
import { FakeD1, fakeCtx, fakeFetch } from "./fakes.mjs";
import { DETAIL_DAYS, PLACE_DAYS } from "../usage/src/retention.js";

const SCHEMA = fileURLToPath(new URL("../usage/schema.sql", import.meta.url));
const KEY = "test-key";
const today = () => new Date().toISOString().slice(0, 10);
let env, upstream;

beforeEach(() => {
  env = { DB: new FakeD1(SCHEMA), USAGE_KEY: KEY };
  upstream = fakeFetch((request) =>
    new URL(request.url).pathname.includes("missing") ? new Response("no", { status: 404 }) : new Response("{}")
  );
});
afterEach(() => upstream.restore());

const APP_UA = "RowFrog/885 CFNetwork/3826.500.111 Darwin/25.1.0";

async function get(path, { method = "GET", key, body, headers: extra = { "user-agent": APP_UA } } = {}) {
  const ctx = fakeCtx();
  const headers = { ...extra, ...(key ? { authorization: `Bearer ${key}` } : {}) };
  const response = await worker.fetch(new Request(`https://api.rowfrog.com${path}`, { method, headers, body }), env, ctx);
  await ctx.done();
  return response;
}

test("a club forecast or lake view passes through and is counted per day", async () => {
  const response = await get("/v1/clubs/mrc-1880/forecast");
  assert.equal(response.status, 200);
  assert.equal(await response.text(), "{}");
  assert.equal(upstream.length, 1);
  await get("/v1/clubs/mrc-1880/forecast");
  await get("/v1/lakes/starnberger-see/view");
  assert.deepEqual(env.DB.rows("SELECT day, kind, id, n FROM hits ORDER BY kind"), [
    { day: today(), kind: "club", id: "mrc-1880", n: 2 },
    { day: today(), kind: "lake", id: "starnberger-see", n: 1 },
  ]);
});

test("other requests pass through without a count", async () => {
  for (const path of ["/v1/lakes.json", "/v1/clubs/missing/forecast", "/v1/clubs/MRC/forecast", "/v1/clubs/a/b/forecast", "/v1/clubs/mrc-1880/history"]) {
    const response = await get(path);
    assert.ok(response.status === 200 || response.status === 404, path);
  }
  await get("/v1/clubs/mrc-1880/forecast", { method: "POST", body: "x" });
  assert.equal(upstream.length, 6);
  assert.deepEqual(env.DB.rows("SELECT * FROM hits"), []);
});

test("only the real app, widget and website count; tests and scripts get the file uncounted", async () => {
  const counted = [
    { "user-agent": APP_UA },
    { "user-agent": "RowFrogWidget/885 CFNetwork/3826.500.111 Darwin/25.1.0" },
    { "user-agent": "Mozilla/5.0 (iPhone) Safari/604.1", origin: "https://rowfrog.com" },
    { "user-agent": "Mozilla/5.0 Safari/605.1.15", referer: "https://www.rowfrog.com/app/" },
  ];
  const ignored = [
    { "user-agent": "RowFrog/1 CFNetwork/3826.500.111 Darwin/25.1.0" },
    { "user-agent": "curl/8.5.0" },
    { "user-agent": "python-httpx/0.28.1" },
    {},
    { "user-agent": APP_UA, "x-rowfrog-test": "1" },
    { "user-agent": "Mozilla/5.0 Safari/605.1.15", origin: "https://rowfrog.com.example.net" },
    { "user-agent": "Mozilla/5.0 Safari/605.1.15", referer: "not a url" },
  ];
  for (const headers of [...counted, ...ignored]) {
    const response = await get("/v1/clubs/mrc-1880/forecast", { headers });
    assert.equal(response.status, 200);
  }
  assert.equal(upstream.length, counted.length + ignored.length);
  assert.deepEqual(env.DB.rows("SELECT id, n FROM hits"), [{ id: "mrc-1880", n: counted.length }]);
});

test("a counting error never breaks the response", async () => {
  env.DB = { prepare: () => ({ bind: () => ({ run: async () => { throw new Error("D1 down"); } }) }) };
  const response = await get("/v1/clubs/mrc-1880/forecast");
  assert.equal(response.status, 200);
});

test("/usage and /budget need the key and never reach the backend", async () => {
  for (const [path, method] of [["/usage", "GET"], ["/budget", "GET"], ["/budget", "POST"]]) {
    assert.equal((await get(path, { method })).status, 401);
    assert.equal((await get(path, { method, key: "wrong" })).status, 401);
  }
  env.USAGE_KEY = "";
  assert.equal((await get("/usage", { key: "" })).status, 401);
  assert.equal(upstream.length, 0);
});

test("/usage sums the counts of the last days", async () => {
  env.DB.db.exec(`INSERT INTO hits VALUES ('${today()}', 'club', 'mrc-1880', 3), ('2000-01-01', 'club', 'mrc-1880', 50),
                  ('${today()}', 'lake', 'starnberger-see', 2)`);
  const response = await get("/usage", { key: KEY });
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), { days: 7, clubs: { "mrc-1880": 3 }, lakes: { "starnberger-see": 2 } });
  assert.equal((await (await get("/usage?days=1000", { key: KEY })).json()).days, 120);
  assert.equal((await (await get("/usage?days=0", { key: KEY })).json()).days, 1);
  assert.equal((await (await get("/usage?days=abc", { key: KEY })).json()).days, 7);
});

test("/budget adds the jobs' calls per day, service and job", async () => {
  const post = (body) => get("/budget", { method: "POST", key: KEY, body: JSON.stringify(body) });
  assert.equal((await post({ service: "open-meteo", job: "publish", calls: 120 })).status, 200);
  assert.equal((await post({ service: "open-meteo", job: "publish", calls: 30.5 })).status, 200);
  assert.equal((await post({ service: "copernicus", job: "ice", calls: 4 })).status, 200);
  const { days, rows } = await (await get("/budget", { key: KEY })).json();
  assert.equal(days, 35);
  assert.deepEqual(rows.sort((a, b) => a.service.localeCompare(b.service)), [
    { day: today(), service: "copernicus", job: "ice", calls: 4 },
    { day: today(), service: "open-meteo", job: "publish", calls: 150.5 },
  ]);
});

test("/budget turns away bad reports", async () => {
  const bad = [
    "not json",
    JSON.stringify({ service: "Open Meteo", job: "publish", calls: 1 }),
    JSON.stringify({ service: "open-meteo", job: "", calls: 1 }),
    JSON.stringify({ service: "open-meteo", job: "publish", calls: -1 }),
    JSON.stringify({ service: "open-meteo", job: "publish", calls: "5" }),
    JSON.stringify({ service: "open-meteo", job: "publish", calls: 1e8 }),
    "null",
  ];
  for (const body of bad) {
    assert.equal((await get("/budget", { method: "POST", key: KEY, body })).status, 400, body);
  }
  assert.deepEqual(env.DB.rows("SELECT * FROM budget"), []);
  assert.equal((await get("/usage", { method: "POST", key: KEY })).status, 404);
});

const LINE = { service: "open-meteo", category: "club-48h", part: "used", requests: 2, failed: 0, points: 60, calls: 84, variables: "cape,temperature_2m" };

test("/calls adds one run's lines by category, and a run sent twice only once", async () => {
  const post = (body) => get("/calls", { method: "POST", key: KEY, body: JSON.stringify(body) });
  const run = { run: "publish-20261128T120000Z-1", job: "publish", day: today(), lines: [LINE, { ...LINE, category: "sleet", requests: 0, calls: 1.2, variables: "rain,snowfall" }] };
  assert.equal((await post(run)).status, 200);
  assert.deepEqual(await (await post(run)).json(), { ok: true, again: true });
  const next = { ...run, run: "publish-20261128T123000Z-1", lines: [{ ...LINE, failed: 1, offline: 1, variables: "" }, { service: "dwd", category: "radar", part: "all", requests: 10, failed: 0, points: 0, calls: 0, bytes_in: 5000, bytes_out: 300 }] };
  assert.equal((await post(next)).status, 200);
  const { days, rows } = await (await get("/calls", { key: KEY })).json();
  assert.equal(days, 35);
  assert.deepEqual(rows, [
    { day: today(), job: "publish", service: "dwd", category: "radar", part: "all", requests: 10, failed: 0, offline: 0, points: 0, calls: 0, variables: "", bytes_in: 5000, bytes_out: 300 },
    { day: today(), job: "publish", service: "open-meteo", category: "club-48h", part: "used", requests: 4, failed: 1, offline: 1, points: 120, calls: 168, variables: "cape,temperature_2m", bytes_in: 0, bytes_out: 0 },
    { day: today(), job: "publish", service: "open-meteo", category: "sleet", part: "used", requests: 0, failed: 0, offline: 0, points: 60, calls: 1.2, variables: "rain,snowfall", bytes_in: 0, bytes_out: 0 },
  ]);
  assert.equal((await get("/calls", { key: "wrong" })).status, 401);
});

test("/calls turns away bad runs and keeps nothing of them", async () => {
  const old = new Date(Date.now() - 121 * 86400000).toISOString().slice(0, 10);
  const base = { run: "r-1", job: "publish", day: today(), lines: [LINE] };
  const bad = [
    "not json",
    { ...base, run: "" },
    { ...base, run: "a b" },
    { ...base, job: "Publish" },
    { ...base, day: old },
    { ...base, day: "2026-1-1" },
    { ...base, lines: [] },
    { ...base, lines: Array(301).fill(LINE) },
    { ...base, lines: [{ ...LINE, part: "some" }] },
    { ...base, lines: [{ ...LINE, category: "Club 48h" }] },
    { ...base, lines: [{ ...LINE, requests: 1.5 }] },
    { ...base, lines: [{ ...LINE, calls: "5" }] },
    { ...base, lines: [{ ...LINE, variables: "a;b" }] },
    { ...base, lines: [null] },
  ];
  for (const body of bad) {
    const text = typeof body === "string" ? body : JSON.stringify(body);
    assert.equal((await get("/calls", { method: "POST", key: KEY, body: text })).status, 400, text);
  }
  assert.deepEqual(env.DB.rows("SELECT * FROM calls"), []);
  assert.deepEqual(env.DB.rows("SELECT * FROM call_runs"), []);
});

const ago = (n) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);

test("the daily clean-up keeps loads, totals, lines and reports 25 months, runs 120 days", async () => {
  const old = ago(DETAIL_DAYS + 1), kept = ago(DETAIL_DAYS - 1);
  env.DB.db.exec(`INSERT INTO hits VALUES ('${old}', 'club', 'a', 1), ('${kept}', 'club', 'b', 1);
                  INSERT INTO budget VALUES ('${old}', 'open-meteo', 'publish', 1), ('${kept}', 'open-meteo', 'publish', 2);
                  INSERT INTO calls (day, job, service, category, part, requests, failed, offline, points, calls, variables) VALUES ('${old}', 'publish', 'dwd', 'radar', 'all', 1, 0, 0, 0, 0, ''), ('${kept}', 'publish', 'dwd', 'radar', 'all', 2, 0, 0, 0, 0, '');
                  INSERT INTO reports VALUES ('${old}', 'budget', 't', '{}', ''), ('${kept}', 'budget', 't', '{}', '');
                  INSERT INTO call_runs VALUES ('a', '${ago(121)}'), ('b', '${ago(119)}');
                  INSERT INTO runs VALUES ('a', '${ago(121)}', 'publish', 't', 1, 'ok', 'ok', '{}', '[]'), ('b', '${ago(119)}', 'publish', 't', 1, 'ok', 'ok', '{}', '[]')`);
  await worker.scheduled({}, env);
  assert.deepEqual(env.DB.rows("SELECT id FROM hits"), [{ id: "b" }]);
  assert.deepEqual(env.DB.rows("SELECT calls FROM budget"), [{ calls: 2 }]);
  assert.deepEqual(env.DB.rows("SELECT requests FROM calls"), [{ requests: 2 }]);
  assert.deepEqual(env.DB.rows("SELECT day FROM reports"), [{ day: kept }]);
  assert.deepEqual(env.DB.rows("SELECT run FROM call_runs"), [{ run: "b" }]);
  assert.deepEqual(env.DB.rows("SELECT run FROM runs"), [{ run: "b" }]);
});

test("the daily clean-up adds up this and last month's lines into monthly totals, kept for good", async () => {
  const now = new Date();
  const month = now.toISOString().slice(0, 7);
  const lastMonth = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 15)).toISOString().slice(0, 10);
  env.DB.db.exec(`INSERT INTO calls (day, job, service, category, part, requests, failed, offline, points, calls, variables, bytes_in) VALUES ('${month}-01', 'publish', 'open-meteo', 'club-48h', 'used', 2, 1, 0, 40, 56, '', 1000),
                    ('${month}-02', 'publish', 'open-meteo', 'club-48h', 'used', 3, 0, 0, 60, 84, '', 2000),
                    ('${lastMonth}', 'publish', 'open-meteo', 'club-48h', 'used', 1, 0, 0, 10, 14, '', 0);
                  INSERT INTO call_months (month, job, service, category, part, requests, failed, offline, points, calls, days) VALUES ('2020-01', 'publish', 'dwd', 'radar', 'all', 9, 0, 0, 0, 0, 31)`);
  await worker.scheduled({}, env);
  const rows = env.DB.rows("SELECT month, requests, failed, points, calls, days, bytes_in FROM call_months ORDER BY month");
  assert.deepEqual(rows, [
    { month: "2020-01", requests: 9, failed: 0, points: 0, calls: 0, days: 31, bytes_in: 0 },
    { month: lastMonth.slice(0, 7), requests: 1, failed: 0, points: 10, calls: 14, days: 1, bytes_in: 0 },
    { month, requests: 5, failed: 1, points: 60, calls: 140, days: 2, bytes_in: 3000 },
  ]);
});

test("a file is tagged by its content, and an unchanged one answers 304", async () => {
  upstream.restore();
  let body = "same bytes";
  const seen = [];
  upstream = fakeFetch((request) => {
    seen.push(request.headers.get("if-none-match"));
    return new Response(body, { headers: { etag: `W/"${Math.random()}"`, "last-modified": "Fri, 06 Nov 2026 13:00:00 GMT" } });
  });
  const first = await get("/v1/lakes/starnberger-see/satellite-latest.jpg");
  const tag = first.headers.get("etag");
  assert.match(tag, /^W\/"rf-[0-9a-f]{24}"$/);
  assert.equal(first.headers.get("last-modified"), null);
  assert.equal(await first.text(), "same bytes");

  const ctx = fakeCtx();
  const again = await worker.fetch(
    new Request("https://api.rowfrog.com/v1/lakes/starnberger-see/satellite-latest.jpg", { headers: { "if-none-match": tag } }),
    env,
    ctx
  );
  await ctx.done();
  assert.equal(again.status, 304);
  assert.equal(await again.text(), "");
  assert.equal(seen[1], null, "GitHub is asked for the whole file, not with the app's tag");

  body = "new bytes";
  const ctx2 = fakeCtx();
  const changed = await worker.fetch(
    new Request("https://api.rowfrog.com/v1/lakes/starnberger-see/satellite-latest.jpg", { headers: { "if-none-match": tag } }),
    env,
    ctx2
  );
  await ctx2.done();
  assert.equal(changed.status, 200);
  assert.notEqual(changed.headers.get("etag"), tag);
  assert.equal(await changed.text(), "new bytes");
});

test("missing files and the key-protected pages are not tagged", async () => {
  const missing = await get("/v1/clubs/missing/forecast");
  assert.equal(missing.status, 404);
  assert.equal(missing.headers.get("etag"), null);
});

// Forecasts from the Pi (scripts/local/pi/run-publish.sh): with an R2 bucket bound as FILES the files come from the bucket.
// Like R2: every object has an etag (the MD5 of its bytes) and a body stream. The Worker compares
// tags itself and never asks with onlyIf, which R2's metrics log as "412 Precondition Failed".
class FakeBucket {
  constructor(files) {
    this.files = files;
    this.bodiesRead = 0;
    this.bodiesDropped = 0;
    this.conditional = 0;
  }
  async get(key, options) {
    if (options?.onlyIf) this.conditional++;
    const text = this.files[key];
    if (text === undefined) return null;
    const etag = createHash("md5").update(text).digest("hex");
    const bucket = this;
    const body = new ReadableStream({
      pull(controller) {
        bucket.bodiesRead++;
        controller.enqueue(new TextEncoder().encode(text));
        controller.close();
      },
      cancel() {
        bucket.bodiesDropped++;
      },
    }, { highWaterMark: 0 });
    return { key, etag, body };
  }
}

test("with a FILES bucket the files come from it, open to the website, and are still counted", async () => {
  env.FILES = new FakeBucket({ "v1/clubs/mrc-1880/forecast": '{"club":"mrc-1880"}', "v1/lakes/starnberger-see/ice.png": "png" });
  const response = await get("/v1/clubs/mrc-1880/forecast");
  assert.equal(response.status, 200);
  assert.equal(await response.text(), '{"club":"mrc-1880"}');
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
  assert.match(response.headers.get("content-type"), /^application\/json/);
  assert.match(response.headers.get("etag"), /^W\/"rf2-[0-9a-f]{32}"$/);
  assert.equal(upstream.length, 0, "GitHub is never asked");
  assert.deepEqual(env.DB.rows("SELECT kind, id, n FROM hits"), [{ kind: "club", id: "mrc-1880", n: 1 }]);

  const ctx = fakeCtx();
  const again = await worker.fetch(
    new Request("https://api.rowfrog.com/v1/clubs/mrc-1880/forecast", { headers: { "if-none-match": response.headers.get("etag") } }),
    env,
    ctx
  );
  await ctx.done();
  assert.equal(again.status, 304);
  assert.equal(env.FILES.bodiesRead, 1, "an unchanged file is not read again");
  assert.equal(env.FILES.bodiesDropped, 1, "its body is dropped unread");
  assert.equal(env.FILES.conditional, 0, "R2 is never asked with onlyIf, so it logs no 412");
  assert.equal(again.headers.get("etag"), response.headers.get("etag"));

  // A changed file, or a tag from before R2's tags (rf-), gets the whole file again.
  env.FILES.files["v1/clubs/mrc-1880/forecast"] = '{"club":"mrc-1880","new":1}';
  const changed = await worker.fetch(
    new Request("https://api.rowfrog.com/v1/clubs/mrc-1880/forecast", { headers: { "if-none-match": response.headers.get("etag") } }),
    env,
    fakeCtx()
  );
  assert.equal(changed.status, 200);
  assert.equal(await changed.text(), '{"club":"mrc-1880","new":1}');
  assert.notEqual(changed.headers.get("etag"), response.headers.get("etag"));
  const oldTag = await worker.fetch(
    new Request("https://api.rowfrog.com/v1/clubs/mrc-1880/forecast", { headers: { "if-none-match": 'W/"rf-0123456789abcdef01234567"' } }),
    env,
    fakeCtx()
  );
  assert.equal(oldTag.status, 200);

  assert.equal((await get("/v1/lakes/starnberger-see/ice.png")).headers.get("content-type"), "image/png");
  const missing = await get("/v1/clubs/missing/forecast");
  assert.equal(missing.status, 404);
  assert.equal(missing.headers.get("access-control-allow-origin"), "*");
  assert.equal(env.DB.rows("SELECT n FROM hits WHERE id = 'missing'").length, 0);
  assert.equal((await get("/v1/clubs/")).status, 404);
});

const REPORT = { kind: "budget", day: today(), time: "2026-11-29T06:10:25Z", summary: { version: 1, level: "ok", services: [{ key: "open-meteo", period: "day", used: 5327, limit: 10000 }] }, markdown: "# Usage limits" };

test("/reports keeps one budget check report a day, the latest re-run wins", async () => {
  const post = (body) => get("/reports", { method: "POST", key: KEY, body: JSON.stringify(body) });
  assert.equal((await post(REPORT)).status, 200);
  assert.equal((await post({ ...REPORT, time: "2026-11-29T07:00:00Z", markdown: "# again" })).status, 200);
  const { days, rows } = await (await get("/reports", { key: KEY })).json();
  assert.equal(days, 35);
  assert.deepEqual(rows, [{ ...REPORT, time: "2026-11-29T07:00:00Z", markdown: "# again" }]);
  assert.equal((await get("/reports", { key: "wrong" })).status, 401);
  assert.equal((await get("/reports", { method: "POST", key: "wrong", body: JSON.stringify(REPORT) })).status, 401);
});

test("/reports turns away bad reports", async () => {
  const old = new Date(Date.now() - 121 * 86400000).toISOString().slice(0, 10);
  const bad = [
    "not json",
    { ...REPORT, kind: "other" },
    { ...REPORT, day: old },
    { ...REPORT, day: "2026-1-1" },
    { ...REPORT, time: "06:10" },
    { ...REPORT, summary: "text" },
    { ...REPORT, summary: [] },
    { ...REPORT, markdown: 5 },
    { ...REPORT, markdown: "x".repeat(200001) },
  ];
  for (const body of bad) {
    const text = typeof body === "string" ? body : JSON.stringify(body);
    assert.equal((await get("/reports", { method: "POST", key: KEY, body: text })).status, 400, text.slice(0, 80));
  }
  assert.deepEqual(env.DB.rows("SELECT * FROM reports"), []);
});

const INFO = { start: "2026-11-29T09:30:00Z", seconds: 76, status: "ok", net: "ok",
  summary: { clubs: { fresh: 0, kept: 5, none: 0 }, views: 4 },
  failures: [{ service: "dwd", category: "radar", failed: 53, reasons: { timeout: 49, "http-404": 4 } }] };

test("/calls keeps the run's info once, also from a run without lines, and /runs lists them", async () => {
  const post = (body) => get("/calls", { method: "POST", key: KEY, body: JSON.stringify(body) });
  const run = { run: "publish-20261129T093116Z-1", job: "publish", day: today(), lines: [LINE], info: INFO };
  assert.equal((await post(run)).status, 200);
  assert.deepEqual(await (await post(run)).json(), { ok: true, again: true });
  const quiet = { run: "publish-20261129T100116Z-1", job: "publish", day: today(), lines: [], info: { ...INFO, start: "2026-11-29T10:00:00Z", failures: [] } };
  assert.equal((await post(quiet)).status, 200);
  const { days, rows } = await (await get("/runs", { key: KEY })).json();
  assert.equal(days, 7);
  assert.deepEqual(rows.map((r) => [r.run, r.start, r.status, r.net, r.seconds]), [
    [quiet.run, "2026-11-29T10:00:00Z", "ok", "ok", 76],
    [run.run, "2026-11-29T09:30:00Z", "ok", "ok", 76],
  ]);
  assert.deepEqual(rows[1].summary, INFO.summary);
  assert.deepEqual(rows[1].failures, INFO.failures);
  assert.equal(env.DB.rows("SELECT * FROM calls").length, 1);
  assert.equal((await get("/runs", { key: "wrong" })).status, 401);
});

test("/calls turns away a bad run info and keeps nothing of that run", async () => {
  const base = { run: "r-2", job: "publish", day: today(), lines: [LINE] };
  const bad = [
    { ...base, lines: [] },
    { ...base, info: "x" },
    { ...base, info: { ...INFO, start: "09:30" } },
    { ...base, info: { ...INFO, seconds: -1 } },
    { ...base, info: { ...INFO, status: "Not OK" } },
    { ...base, info: { ...INFO, net: "" } },
    { ...base, info: { ...INFO, summary: [] } },
    { ...base, info: { ...INFO, summary: { text: "x".repeat(4001) } } },
    { ...base, info: { ...INFO, failures: Array(51).fill(INFO.failures[0]) } },
    { ...base, info: { ...INFO, failures: [{ ...INFO.failures[0], reasons: { "Time Out": 1 } }] } },
    { ...base, info: { ...INFO, failures: [{ ...INFO.failures[0], failed: 1.5 }] } },
  ];
  for (const body of bad) {
    assert.equal((await get("/calls", { method: "POST", key: KEY, body: JSON.stringify(body) })).status, 400, JSON.stringify(body).slice(0, 120));
  }
  assert.deepEqual(env.DB.rows("SELECT * FROM runs"), []);
  assert.deepEqual(env.DB.rows("SELECT * FROM calls"), []);
});

const place = (id, extra = {}) => ({ kind: "club", id, used: true, fresh: 3, points: 2.5, calls: 12.25, ...extra });

test("/places keeps a finished day's clubs and lakes; sent again the day is replaced", async () => {
  const yesterday = ago(1);
  const many = Array.from({ length: 40 }, (_, i) => place(`club-${i}`, { used: i % 2 === 0 }));
  const send = (places) => get("/places", { method: "POST", key: KEY, body: JSON.stringify({ day: yesterday, places }) });
  let response = await send([...many, place("starnberger-see", { kind: "lake", used: false })]);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { ok: true, places: 41 });
  assert.equal(env.DB.rows("SELECT COUNT(*) AS n FROM places")[0].n, 41);
  assert.deepEqual(env.DB.rows("SELECT * FROM places WHERE kind = 'lake'"), [
    { day: yesterday, kind: "lake", id: "starnberger-see", used: 0, fresh: 3, points: 2.5, calls: 12.25 },
  ]);
  response = await send([place("club-1", { calls: 1 })]);
  assert.equal(response.status, 200);
  assert.deepEqual(env.DB.rows("SELECT id, calls FROM places"), [{ id: "club-1", calls: 1 }]);
});

test("/places needs the key and turns away bad days, keeping nothing of them", async () => {
  const body = (b) => JSON.stringify(b);
  assert.equal((await get("/places", { method: "POST", body: body({ day: ago(1), places: [] }) })).status, 401);
  const bad = [
    { day: ago(-1), places: [place("a")] },          // tomorrow: not finished
    { day: ago(121), places: [place("a")] },          // older than kept
    { day: ago(1), places: "x" },
    { day: ago(1), places: [place("A")] },
    { day: ago(1), places: [place("a", { kind: "spot" })] },
    { day: ago(1), places: [place("a", { used: 1 })] },
    { day: ago(1), places: [place("a", { calls: -1 })] },
    { day: ago(1), places: [place("a", { points: "2" })] },
    { day: ago(1), places: [place("a"), place("a")] },
    { day: ago(1), places: Array.from({ length: 3001 }, (_, i) => place(`c${i}`)) },
  ];
  for (const b of bad) {
    const response = await get("/places", { method: "POST", key: KEY, body: body(b) });
    assert.equal(response.status, 400, JSON.stringify(b).slice(0, 80));
  }
  assert.equal((await get("/places", { method: "POST", key: KEY, body: "not json" })).status, 400);
  assert.deepEqual(env.DB.rows("SELECT * FROM places"), []);
});

test("the daily clean-up keeps places 13 months and adds them up per month, kept for good", async () => {
  const month = new Date().toISOString().slice(0, 7);
  env.DB.db.exec(`INSERT INTO places VALUES ('${ago(PLACE_DAYS + 1)}', 'club', 'old', 1, 1, 1, 1),
                    ('${month}-01', 'club', 'a', 1, 2, 1.5, 10), ('${month}-02', 'club', 'a', 0, 1, 0.5, 4);
                  INSERT INTO place_months VALUES ('2020-01', 'lake', 'x', 0, 9, 9, 90, 31)`);
  await worker.scheduled({}, env);
  assert.deepEqual(env.DB.rows("SELECT id FROM places WHERE id = 'old'"), []);
  assert.deepEqual(env.DB.rows("SELECT * FROM place_months WHERE id IN ('a', 'x') ORDER BY month"), [
    { month: "2020-01", kind: "lake", id: "x", used: 0, fresh: 9, points: 9, calls: 90, days: 31 },
    { month, kind: "club", id: "a", used: 1, fresh: 3, points: 2, calls: 14, days: 2 },
  ]);
});
