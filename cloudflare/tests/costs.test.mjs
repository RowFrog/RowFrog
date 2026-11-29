// The Costs page (cloudflare/usage/src/costs.js): only with a valid Cloudflare Access token.
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import worker from "../usage/src/index.js";
import { resetAccessKeys } from "../usage/src/costs.js";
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
  env.DB.db.exec(`INSERT INTO calls VALUES ('${today()}', 'publish', 'open-meteo', 'club-48h', 'used', 4, 0, 0, 40, 56, 'cape');
                  INSERT INTO budget VALUES ('${today()}', 'open-meteo', 'publish', 56);
                  INSERT INTO reports VALUES ('${today()}', 'budget', '2026-11-29T06:10:25Z', '{"level":"ok","services":[]}', '# Usage limits');
                  INSERT INTO runs VALUES ('publish-1', '${today()}', 'publish', '2026-11-29T09:30:00Z', 76, 'ok', 'ok', '{"views":4}', '[]')`);
  const auth = { "cf-access-jwt-assertion": await token() };
  const page = await get("/costs", auth);
  assert.equal(page.status, 200);
  assert.match(page.headers.get("content-type"), /text\/html/);
  assert.match(await page.text(), /what the calls cost/);
  const data = await (await get("/costs/data?days=7", auth)).json();
  assert.equal(data.days, 7);
  assert.equal(data.calls.length, 1);
  assert.equal(data.calls[0].category, "club-48h");
  assert.deepEqual(data.budget, [{ day: today(), service: "open-meteo", job: "publish", calls: 56 }]);
  assert.deepEqual(data.reports, [{ day: today(), kind: "budget", time: "2026-11-29T06:10:25Z", summary: { level: "ok", services: [] }, markdown: "# Usage limits" }]);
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
