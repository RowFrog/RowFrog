// The Costs page (cloudflare/usage/src/costs-page.js, behind Cloudflare Access at
// api.rowfrog.com/costs) in Chromium. A local server hands every request to the usage
// Worker itself (cloudflare/usage/src/index.js) with a fake D1 database and a valid
// Access token, so the page reads the Worker's real answers. Fails on any JavaScript
// error. Run: node --test web/tests/browser/costs.test.mjs
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "./launch.mjs";
import worker from "../../../cloudflare/usage/src/index.js";
import { resetAccessKeys } from "../../../cloudflare/usage/src/costs.js";
import { FakeD1, fakeCtx, fakeFetch } from "../../../cloudflare/tests/fakes.mjs";

const SCHEMA = fileURLToPath(new URL("../../../cloudflare/usage/schema.sql", import.meta.url));
const TEAM = "rowfrog.cloudflareaccess.com";
const AUD = "aud-tag-123";
const day = (n) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
const b64 = (bytes) => Buffer.from(bytes).toString("base64url");

let server, base, browser, env, upstream, pair;

async function token() {
  const head = b64(JSON.stringify({ alg: "RS256", kid: "k1" }));
  const body = b64(JSON.stringify({ aud: [AUD], iss: `https://${TEAM}`, exp: Date.now() / 1000 + 3600, email: "someone@example.com" }));
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", pair.privateKey, new TextEncoder().encode(`${head}.${body}`));
  return `${head}.${body}.${b64(new Uint8Array(sig))}`;
}

before(async () => {
  resetAccessKeys();
  pair = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
  const jwk = { ...(await crypto.subtle.exportKey("jwk", pair.publicKey)), kid: "k1" };
  upstream = fakeFetch((request) =>
    request.url === `https://${TEAM}/cdn-cgi/access/certs` ? Response.json({ keys: [jwk] }) : new Response("no", { status: 500 }));
  env = { DB: new FakeD1(SCHEMA), USAGE_KEY: "k", ACCESS_TEAM: TEAM, ACCESS_AUD: AUD };
  const summary = JSON.stringify({ level: "warn", services: [
    { key: "open-meteo", name: "Open-Meteo", period: "day", used: 7600, limit: 10000, share: 0.76, level: "warn" },
    { key: "copernicus", name: "Copernicus", period: "month", used: 20, limit: 1000, share: 0.02, level: "ok" },
  ], notes: [{ level: "warn", text: "Open-Meteo at 76 % of its daily limit" }] });
  env.DB.db.exec(`
    INSERT INTO calls (day, job, service, category, part, requests, failed, offline, points, calls, variables) VALUES ('${day(0)}', 'publish', 'open-meteo', 'club-48h', 'used', 40, 1, 0, 400, 5600, 'wind_speed_10m'),
                             ('${day(0)}', 'publish', 'open-meteo', 'lake-48h', 'other', 10, 0, 0, 100, 2000, 'wind_speed_10m'),
                             ('${day(1)}', 'publish', 'open-meteo', 'club-48h', 'used', 38, 0, 0, 380, 5300, 'wind_speed_10m'),
                             ('${day(1)}', 'warnings', 'dwd', 'warnings', 'all', 48, 2, 1, 0, 0, ''),
                             ('${day(1)}', 'app', 'rowfrog-api', 'club-forecast', 'all', 900, 0, 0, 0, 0, '');
    INSERT INTO budget VALUES ('${day(0)}', 'open-meteo', 'publish', 7600), ('${day(1)}', 'open-meteo', 'publish', 5300);
    INSERT INTO reports VALUES ('${day(0)}', 'budget', '${day(0)}T06:10:25Z', '${summary}', '# Usage limits\n\nOpen-Meteo 76 %');
    INSERT INTO runs VALUES ('publish-1', '${day(0)}', 'publish', '${day(0)}T09:30:00Z', 76, 'ok', 'ok', '{"clubs":{"fresh":3,"kept":1,"none":0}}', '[]'),
                            ('publish-2', '${day(0)}', 'publish', '${day(0)}T10:00:00Z', 90, 'failed', 'down',
                             '{}', '[{"service":"open-meteo","category":"club-48h","failed":1,"reasons":{"timeout":1}}]');
    INSERT INTO places VALUES ('${day(1)}', 'club', 'mrc-1880', 1, 48, 48, 30.5), ('${day(0)}', 'club', 'mrc-1880', 1, 47, 47, 29.5),
                              ('${day(0)}', 'lake', 'starnberger-see', 0, 4, 120, 80);
    INSERT INTO hits VALUES ('${day(0)}', 'club', 'mrc-1880', 5)`);
  const auth = await token();
  server = createServer(async (req, res) => {
    const ctx = fakeCtx();
    const answer = await worker.fetch(new Request(`https://api.rowfrog.com${req.url}`, { headers: { "cf-access-jwt-assertion": auth } }), env, ctx);
    await ctx.done();
    res.writeHead(answer.status, Object.fromEntries(answer.headers));
    res.end(Buffer.from(await answer.arrayBuffer()));
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  base = `http://127.0.0.1:${server.address().port}`;
  browser = await launchBrowser();
});

after(async () => {
  await browser?.close();
  server?.close();
  upstream?.restore();
});

async function open(path = "/costs") {
  const context = await browser.newContext({ viewport: { width: 1200, height: 900 }, locale: "en-GB", timezoneId: "Europe/Berlin", acceptDownloads: true });
  await context.route((url) => !url.href.startsWith(base), (route) => route.abort());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base + path);
  await page.waitForFunction(() => document.querySelectorAll("#tiles .tile").length > 0, null, { timeout: 20000 });
  return { page, errors, context };
}

const text = (page, sel) => page.locator(sel).innerText();

test("the Costs page shows today's calls, limits, the budget check and the job runs", async () => {
  const { page, errors, context } = await open();
  assert.match(await text(page, "#period-title"), new RegExp(`${day(0)} \\(UTC days\\)`));
  const tiles = await text(page, "#tiles");
  assert.match(tiles, /Open-Meteo calls\s+7,600/);
  assert.match(tiles, /Failed\s+1/);
  assert.match(await text(page, "#blocks"), /Open-Meteo/);
  assert.match(await text(page, "#latest-title"), /Latest budget check \(.*, warn\)/);
  assert.match(await text(page, "#latest"), /Open-Meteo[\s\S]*76\.0 %/);
  assert.match(await text(page, "#notes"), /76 % of its daily limit/);
  assert.match(await text(page, "#runs-note"), /2 runs, 1 not ok/);
  assert.match(await text(page, "#fails"), /open-meteo\s+club-48h\s+1/);
  assert.deepEqual(errors, []);
  await context.close();
});

test("periods, comparing, filters and per month, kept in the address", async () => {
  const { page, errors, context } = await open();
  await page.locator('#presets button[data-p="7d"]').click();
  await page.waitForFunction(() => location.search.includes("p=7d"));
  await page.waitForFunction(() => /Open-Meteo calls\s+12,900/.test(document.querySelector("#tiles").innerText));
  // The app side's requests have their own table.
  assert.match(await text(page, "#app"), /club-forecast\s+900/);
  await page.locator('#cmp button[data-c="previous"]').click();
  await page.waitForFunction(() => /compared with/.test(document.querySelector("#period-title").textContent));
  assert.match(await text(page, "#tiles"), /before 0/);
  await page.locator("#f-service").selectOption("dwd");
  await page.waitForFunction(() => location.search.includes("service=dwd"));
  assert.match(await text(page, "#active"), /service: dwd/);
  assert.match(await text(page, "#tiles"), /Requests \(all services\)\s+48/);
  await page.locator("#active .chip.clear").click();
  await page.waitForFunction(() => !location.search.includes("service="));
  await page.locator('#per button[data-v="month"]').click();
  await page.waitForFunction(() => location.search.includes("per=month"));
  assert.match(await text(page, "#latest"), /Copernicus/);
  // Opened again from the address, the page comes back the same.
  await page.reload();
  await page.waitForFunction(() => /compared with/.test(document.querySelector("#period-title").textContent));
  assert.deepEqual(errors, []);
  await context.close();
});

test("clubs and lakes load when opened, and one place shows its days", async () => {
  const { page, errors, context } = await open("/costs?p=7d");
  await page.locator("#places-box summary").click();
  await page.waitForFunction(() => document.querySelectorAll("#places tr[data-place]").length === 2, null, { timeout: 20000 });
  assert.match(await text(page, "#places-sum"), /2 places/);
  await page.locator("#p-kind").selectOption("lake");
  assert.match(await text(page, "#places"), /starnberger-see/);
  assert.doesNotMatch(await text(page, "#places"), /mrc-1880/);
  await page.locator("#p-kind").selectOption("");
  await page.locator("#p-q").fill("nothing like this");
  assert.match(await text(page, "#places-sum"), /No place matches/);
  await page.locator("#p-q").fill("");
  await page.locator('#places tr[data-place="club/mrc-1880"]').click();
  await page.waitForFunction(() => /club\/mrc-1880/.test(document.querySelector("#place-one")?.innerText));
  assert.match(await text(page, "#place-one"), /used on 2 days; 5 app loads/);
  await page.waitForFunction(() => location.search.includes("place=club%2Fmrc-1880"));
  await page.locator("#place-close").click();
  await page.waitForFunction(() => !location.search.includes("place="));
  assert.deepEqual(errors, []);
  await context.close();
});

test("the downloads hold what the page shows", async () => {
  const { page, errors, context } = await open();
  const saved = async (button) => {
    const [download] = await Promise.all([page.waitForEvent("download"), page.locator(button).click()]);
    return readFile(await download.path(), "utf8");
  };
  assert.match(await saved("#md"), /^# Row Frog costs, [\s\S]*## Latest budget check/);
  assert.match(await saved("#csv"), /open-meteo/);
  const json = JSON.parse(await saved("#json"));
  assert.equal(json.data.from, day(0));
  assert.deepEqual(errors, []);
  await context.close();
});

test("without data the page says what is missing instead of failing", async () => {
  const { page, errors, context } = await open("/costs?from=2020-01-01&to=2020-01-02");
  assert.match(await text(page, "#latest"), /No budget check report up to this period yet/);
  assert.match(await text(page, "#runs-note"), /No job runs in this period/);
  assert.deepEqual(errors, []);
  await context.close();
});
