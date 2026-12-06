// The Costs page (cloudflare/usage/src/costs.js): only with a valid Cloudflare Access token.
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import worker from "../usage/src/index.js";
import { period, resetAccessKeys } from "../usage/src/costs.js";
import { FakeD1, fakeCtx, fakeFetch } from "./fakes.mjs";

const SCHEMA = fileURLToPath(new URL("../usage/schema.sql", import.meta.url));
const TEAM = "rowfrog.cloudflareaccess.com";
const AUD = "aud-tag-123";
const today = () => new Date().toISOString().slice(0, 10);
let env, upstream, pair, publicJwk;

const b64 = (bytes) => Buffer.from(bytes).toString("base64url");

async function token({ kid = "k1", aud = AUD, iss = `https://${TEAM}`, exp = Date.now() / 1000 + 600, key } = {}) {
  const head = b64(JSON.stringify({ alg: "RS256", kid }));
  const body = b64(JSON.stringify({ aud: [aud], iss, exp, email: "someone@example.com" }));
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", (key || pair).privateKey, new TextEncoder().encode(`${head}.${body}`));
  return `${head}.${body}.${b64(new Uint8Array(sig))}`;
}

beforeEach(async () => {
  resetAccessKeys();
  pair = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
  publicJwk = { ...(await crypto.subtle.exportKey("jwk", pair.publicKey)), kid: "k1" };
  env = { DB: new FakeD1(SCHEMA), USAGE_KEY: "k", ACCESS_TEAM: TEAM, ACCESS_AUD: AUD };
  upstream = fakeFetch((request) =>
    request.url === `https://${TEAM}/cdn-cgi/access/certs` ? Response.json({ keys: [publicJwk] }) : new Response("no", { status: 500 })
  );
});
afterEach(() => upstream.restore());

async function get(path, headers = {}) {
  const ctx = fakeCtx();
  const response = await worker.fetch(new Request(`https://api.rowfrog.com${path}`, { headers }), env, ctx);
  await ctx.done();
  return response;
}

test("with a valid Access token the page and its data are served", async () => {
  env.DB.db.exec(`INSERT INTO calls (day, job, service, category, part, requests, failed, offline, points, calls, variables) VALUES ('${today()}', 'publish', 'open-meteo', 'club-48h', 'used', 4, 0, 0, 40, 56, 'cape');
                  INSERT INTO budget VALUES ('${today()}', 'open-meteo', 'publish', 56);
                  INSERT INTO reports VALUES ('${today()}', 'budget', '2026-11-29T06:10:25Z', '{"level":"ok","services":[]}', '# Usage limits');
                  INSERT INTO runs VALUES ('publish-1', '${today()}', 'publish', '2026-11-29T09:30:00Z', 76, 'ok', 'ok', '{"views":4}', '[]')`);
  const auth = { "cf-access-jwt-assertion": await token() };
  const page = await get("/costs", auth);
  assert.equal(page.status, 200);
  assert.match(page.headers.get("content-type"), /text\/html/);
  assert.match(await page.text(), /what the calls cost/);
  const data = await (await get("/costs/data?days=7", auth)).json();
  assert.equal(data.to, today());
  assert.equal(data.grain, "day");
  assert.equal(data.lines.length, 1);
  assert.equal(data.lines[0].category, "club-48h");
  assert.deepEqual(data.budget, [{ day: today(), service: "open-meteo", job: "publish", calls: 56 }]);
  assert.deepEqual(data.reports, [{ day: today(), kind: "budget", time: "2026-11-29T06:10:25Z", summary: { level: "ok", services: [] } }]);
  assert.deepEqual(data.report_latest, { day: today(), kind: "budget", time: "2026-11-29T06:10:25Z", summary: { level: "ok", services: [] }, markdown: "# Usage limits" });
  assert.deepEqual(data.runs, [{ run: "publish-1", day: today(), job: "publish", start: "2026-11-29T09:30:00Z", seconds: 76, status: "ok", net: "ok", summary: { views: 4 }, failures: [] }]);
  assert.equal(data.run_days, 7);
  assert.deepEqual(env.DB.rows("SELECT * FROM hits"), []); // never counted as use
});

test("without, or with a wrong, Access token nothing is served", async () => {
  const other = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
  const bad = [
    {},
    { "cf-access-jwt-assertion": "not.a.token" },
    { "cf-access-jwt-assertion": await token({ aud: "other-app" }) },
    { "cf-access-jwt-assertion": await token({ iss: "https://evil.cloudflareaccess.com" }) },
    { "cf-access-jwt-assertion": await token({ exp: Date.now() / 1000 - 5 }) },
    { "cf-access-jwt-assertion": await token({ key: other }) },
    { "cf-access-jwt-assertion": await token({ kid: "unknown" }) },
  ];
  for (const headers of bad) {
    for (const path of ["/costs", "/costs/data"]) {
      assert.equal((await get(path, headers)).status, 403, `${path} ${JSON.stringify(headers).slice(0, 60)}`);
    }
  }
});

test("until Access is set up the page does not exist", async () => {
  delete env.ACCESS_AUD;
  assert.equal((await get("/costs", { "cf-access-jwt-assertion": await token() })).status, 404);
});

test("a period over 93 days gets its lines per month; months without day lines come from the monthly totals", async () => {
  const day = (n) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
  env.DB.db.exec(`INSERT INTO calls (day, job, service, category, part, requests, failed, offline, points, calls, variables) VALUES ('${day(1)}', 'publish', 'open-meteo', 'club-48h', 'used', 4, 0, 0, 40, 56, 'cape'),
                    ('${day(2)}', 'publish', 'open-meteo', 'club-48h', 'used', 2, 1, 0, 60, 30, 'cape');
                  INSERT INTO call_months (month, job, service, category, part, requests, failed, offline, points, calls, days) VALUES ('2020-01', 'publish', 'dwd', 'radar', 'all', 9, 0, 0, 0, 0, 31)`);
  const auth = { "cf-access-jwt-assertion": await token() };
  const data = await (await get(`/costs/data?from=2020-01-01&to=${today()}`, auth)).json();
  assert.equal(data.grain, "month");
  const om = data.lines.filter((r) => r.service === "open-meteo");
  const months = [...new Set([day(1), day(2)].map((d) => d.slice(0, 7)))];
  assert.equal(om.reduce((s, r) => s + r.calls, 0), 86);
  assert.deepEqual(om.map((r) => r.day).sort(), months.sort());
  assert.deepEqual(data.lines.filter((r) => r.service === "dwd").map((r) => [r.day, r.requests]), [["2020-01", 9]]);
});

test("the period: from/to, or the last days, never reversed", () => {
  const u = (q) => new URL("https://api.rowfrog.com/costs/data?" + q);
  assert.deepEqual(period(u("from=2026-11-01&to=2026-11-29"), "2026-11-29"), { from: "2026-11-01", to: "2026-11-29" });
  assert.deepEqual(period(u("from=2026-11-29&to=2026-11-01"), "2026-11-29"), { from: "2026-11-01", to: "2026-11-29" });
  assert.deepEqual(period(u("days=7"), "2026-11-29"), { from: "2026-11-23", to: "2026-11-29" });
  assert.deepEqual(period(u("from=junk"), "2026-11-29"), { from: "2026-10-26", to: "2026-11-29" });
});

test("/costs/places gives each place's share over the period, with app loads, and one place's days", async () => {
  const day = (n) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
  env.DB.db.exec(`INSERT INTO places VALUES ('${day(1)}', 'club', 'mrc-1880', 1, 48, 48, 30.5), ('${day(2)}', 'club', 'mrc-1880', 1, 47, 47, 29.5),
                    ('${day(1)}', 'lake', 'starnberger-see', 0, 4, 120, 80);
                  INSERT INTO hits VALUES ('${day(1)}', 'club', 'mrc-1880', 5), ('${day(3)}', 'club', 'mrc-1880', 2), ('${day(1)}', 'club', 'only-loaded', 1)`);
  const auth = { "cf-access-jwt-assertion": await token() };
  assert.equal((await get(`/costs/places?days=7`)).status, 403);
  const data = await (await get(`/costs/places?days=7`, auth)).json();
  assert.equal(data.grain, "day");
  assert.deepEqual(data.places.map((p) => [p.kind, p.id, p.calls, p.used, p.days, p.loads]), [
    ["lake", "starnberger-see", 80, 0, 1, 0],
    ["club", "mrc-1880", 60, 2, 2, 7],
    ["club", "only-loaded", 0, 0, 0, 1],
  ]);
  const one = await (await get(`/costs/places?days=7&kind=club&id=mrc-1880`, auth)).json();
  assert.deepEqual(one.place, { kind: "club", id: "mrc-1880" });
  assert.deepEqual(one.series.map((r) => [r.day, r.calls, r.loads]), [[day(3), 0, 2], [day(2), 29.5, 0], [day(1), 30.5, 5]]);
  const long = await (await get(`/costs/places?from=2020-01-01&to=${today()}&kind=club&id=mrc-1880`, auth)).json();
  assert.equal(long.grain, "month");
  assert.equal(long.series.reduce((s, r) => s + r.calls, 0), 60);
});
