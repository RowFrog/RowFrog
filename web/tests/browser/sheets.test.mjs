// The website's sheets that change what is saved in this browser, walked through in
// Chromium against the sample API files: Arrange this page (arrange.js), Suggest the
// launch point (suggest.js) and Add a place (addplace.js). Fails on any JavaScript
// error. No internet: every request that does not go to the local server is cut off,
// and the suggestions the sheets send are caught by the local server.
// Run: python scripts/build_web.py && node --test web/tests/browser/sheets.test.mjs
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "./launch.mjs";
import { CSP } from "../../functions/_middleware.js";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
const DIST = join(ROOT, "web/dist");
const API = join(ROOT, "testdata/api/v1");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json" };

const lakes = JSON.parse(await readFile(join(API, "lakes/index"), "utf8"));
const forecast = JSON.parse(await readFile(join(API, "clubs/mrc-1880/forecast"), "utf8"));
const club = lakes.flatMap((l) => l.clubs.map((c) => ({ ...c, lakeId: l.id }))).find((c) => c.id === "mrc-1880");

let server, base, browser;
/** What the sheets sent to /v1/suggestions, as parsed JSON. */
const suggestions = [];

before(async () => {
  server = createServer(async (req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, "http://x").pathname));
    if (path === "/v1/suggestions" && req.method === "POST") {
      let body = "";
      for await (const part of req) body += part;
      suggestions.push(JSON.parse(body));
      return res.writeHead(204).end();
    }
    const api = path.startsWith("/v1/");
    let file = api ? join(API, path.slice(4)) : join(DIST, path);
    if (!api && path.endsWith("/")) file = join(file, "index.html");
    try {
      const body = await readFile(file);
      res.writeHead(200, { "Content-Type": api ? "application/json" : TYPES[extname(file)] ?? "application/octet-stream",
        ...(api ? {} : { "Content-Security-Policy": CSP }) });
      res.end(body);
    } catch {
      res.writeHead(404).end();
    }
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  base = `http://127.0.0.1:${server.address().port}`;
  browser = await launchBrowser();
});

after(async () => {
  await browser?.close();
  server?.close();
});

/** A page with the sample API, the clock at the sample's time and JavaScript errors collected. */
async function open(storage = {}, touch = false) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: touch, hasTouch: touch, locale: "en-GB", timezoneId: "Europe/Berlin" });
  await context.route((url) => !url.href.startsWith(base), (route) => route.abort());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => /Content Security Policy/i.test(m.text()) && errors.push(m.text()));
  await page.clock.install({ time: new Date(forecast.generatedAt) });
  await page.addInitScript(([api, entries]) => {
    globalThis.RF_API = api;
    if (!sessionStorage.getItem("rf.test")) {
      sessionStorage.setItem("rf.test", "1");
      for (const [k, v] of Object.entries(entries)) localStorage.setItem(k, JSON.stringify(v));
    }
  }, [`${base}/v1`, storage]);
  return { page, errors, context };
}

const visitor = (clubs = [club]) => ({
  "rf.safety": { version: 1, at: forecast.generatedAt },
  "rf.tourSeen": true,
  "rf.tipsClosed": true,
  "rf.language": "en",
  "rf.clubs": clubs,
});

/** The sample club as one whose club has not confirmed its launch point, in every list the page reads. */
async function unconfirm(page) {
  await page.route(/\/v1\/(lakes\/index|countries\/[a-z]+\/lakes)$/, async (route) => {
    const list = JSON.parse(await readFile(join(API, new URL(route.request().url()).pathname.slice(4)), "utf8"));
    for (const l of list) for (const c of l.clubs ?? []) if (c.id === club.id) c.launchPointVerified = false;
    await route.fulfill({ json: list });
  });
}

const stored = (page, key) => page.evaluate((k) => JSON.parse(localStorage.getItem(k)), key);
const rows = (page) => page.locator("dialog.arrange li[data-card]").evaluateAll((list) => list.map((li) => li.dataset.card));

test("Arrange this page: move and switch off cards for one club, then follow all clubs again", async () => {
  const { page, errors, context } = await open(visitor());
  await page.goto(`${base}/app/#/club/mrc-1880`);
  await page.locator("#arrange").click({ timeout: 20000 });
  const first = (await rows(page))[0];
  assert.deepEqual(await rows(page), ["radar", "lakeView", "hourly", "satellite"], "the launch point and conditions sit elsewhere");
  assert.match(await page.locator("dialog.arrange").innerText(), /Every club page uses this order\./);
  // Only this club: the first card one step down, the satellite picture off.
  await page.locator('#apply button[data-only="true"]').click();
  assert.match(await page.locator("dialog.arrange").innerText(), /Only this club's page changes/);
  await page.locator(`li[data-card="${first}"] .step[data-step="1"]`).click();
  assert.deepEqual((await rows(page)).slice(0, 2), ["lakeView", first]);
  await page.locator('li[data-card="satellite"] .switch').uncheck();
  await page.locator("#arrange-save").click();
  const own = (await stored(page, "rf.clubPageLayouts"))["mrc-1880"];
  assert.deepEqual(own.order.slice(0, 3), ["conditions", "lakeView", "radar"]);
  assert.ok(own.hidden.includes("satellite"));
  assert.equal(await stored(page, "rf.pageLayout"), null, "the order for all clubs stays as it was");
  // Opened again it starts on this club's own order; "Use the order for all clubs" drops it.
  await page.locator("#arrange").click({ timeout: 20000 });
  assert.equal(await page.locator('#apply button[data-only="true"]').getAttribute("class"), "on");
  await page.locator("#arrange-follow").click();
  assert.deepEqual(await rows(page), ["radar", "lakeView", "hourly", "satellite"]);
  await page.locator("#arrange-save").click();
  assert.deepEqual(await stored(page, "rf.clubPageLayouts"), {});
  assert.deepEqual(errors, []);
  await context.close();
});

test("Arrange this page from Settings: the order for all clubs, by dragging, reset and cancel", async () => {
  // On a touch screen, where the rows have handles to drag.
  const { page, errors, context } = await open(visitor(), true);
  await page.goto(`${base}/app/#/settings/clubpages`);
  const order = page.locator("#arrange");
  await order.click({ timeout: 20000 });
  assert.equal(await page.locator("#apply").count(), 0, "from Settings it is always for all clubs");
  assert.match(await page.locator("dialog.arrange h3").innerText(), /Drag the handles/);
  // The last card dragged by its handle above the first. The pointer events are sent to the
  // handle as a finger's would be (Chromium's emulated touch gives up after two moves here).
  await page.evaluate(() => {
    const handle = document.querySelector('li[data-card="satellite"] .handle');
    const top = document.querySelector('li[data-card="radar"]').getBoundingClientRect().top;
    handle.setPointerCapture = () => {};
    const send = (type, y) => handle.dispatchEvent(new PointerEvent(type, { pointerId: 7, pointerType: "touch", clientY: y, bubbles: true }));
    const start = handle.getBoundingClientRect().top;
    send("pointerdown", start);
    for (let y = start; y > top - 30; y -= 12) send("pointermove", y);
    send("pointerup", top - 30);
  });
  assert.equal((await rows(page))[0], "satellite");
  // The top card's up arrow and the bottom card's down arrow are off.
  assert.ok(await page.locator('li[data-card="satellite"] .step[data-step="-1"]').isDisabled());
  assert.ok(await page.locator("dialog.arrange li[data-card]").last().locator('.step[data-step="1"]').isDisabled());
  await page.locator("#arrange-save").click();
  const saved = (await stored(page, "rf.pageLayout")).order;
  assert.ok(saved.indexOf("satellite") < saved.indexOf("radar"));
  // Reset brings the standard order back; Cancel keeps what was saved.
  await order.click();
  await page.locator("#arrange-reset").click();
  assert.deepEqual(await rows(page), ["radar", "lakeView", "hourly", "satellite"]);
  await page.locator("#arrange-cancel").click();
  await page.locator("dialog.arrange").waitFor({ state: "detached" });
  const kept = (await stored(page, "rf.pageLayout")).order;
  assert.ok(kept.indexOf("satellite") < kept.indexOf("radar"), "Cancel kept the dragged order");
  assert.deepEqual(errors, []);
  await context.close();
});

test("Suggest the launch point: the map moves under the oars, the point is sent and the sheet thanks", async () => {
  suggestions.length = 0;
  const unconfirmed = { ...club, launchPointVerified: false };
  const { page, errors, context } = await open(visitor([unconfirmed]));
  await unconfirm(page);
  await page.goto(`${base}/app/#/club/mrc-1880`);
  await page.locator(".club-head .launch-open").first().click({ timeout: 20000 });
  await page.locator("dialog.sheet [data-suggest-lp]").click({ timeout: 20000 });
  const sheet = page.locator("dialog.suggest-sheet");
  await sheet.locator(".leaflet-container").waitFor({ timeout: 20000 });
  assert.match(await sheet.locator("#sg-moved").innerText(), /The white dot is where the forecast is worked out today/);
  // The map dragged 60 px to the left: the point moves east.
  const map = await sheet.locator("#sg-map").boundingBox();
  await page.mouse.move(map.x + map.width / 2, map.y + map.height / 2);
  await page.mouse.down();
  await page.mouse.move(map.x + map.width / 2 - 60, map.y + map.height / 2, { steps: 6 });
  await page.mouse.up();
  await page.waitForFunction(() => /from where the forecast is worked out today/.test(document.querySelector("#sg-moved")?.textContent));
  await sheet.locator("#sg-send").click();
  await page.waitForFunction(() => !document.querySelector("dialog.suggest-sheet"));
  assert.equal(suggestions.length, 1);
  const sent = suggestions[0];
  assert.deepEqual([sent.kind, sent.club, sent.name], ["launchPoint", "mrc-1880", club.name]);
  assert.ok(sent.lon > club.launchPoint.lon, "the map moved east");
  assert.deepEqual(Object.keys(sent).sort(), ["club", "kind", "lat", "lon", "name"], "nothing about the visitor");
  // The Location sheet comes back with the thanks, and keeps it.
  await page.locator("dialog.sheet .suggest-done").waitFor({ timeout: 20000 });
  assert.deepEqual(await stored(page, "rf.suggestedLaunchPoints"), ["mrc-1880"]);
  assert.deepEqual(errors, []);
  await context.close();
});

test("Suggest the launch point offline: the sheet offers GitHub instead", async () => {
  suggestions.length = 0;
  const { page, errors, context } = await open(visitor([{ ...club, launchPointVerified: false }]));
  await unconfirm(page);
  await page.route("**/v1/suggestions", (route) => route.abort());
  await page.goto(`${base}/app/#/club/mrc-1880`);
  await page.locator(".club-head .launch-open").first().click({ timeout: 20000 });
  await page.locator("dialog.sheet [data-suggest-lp]").click({ timeout: 20000 });
  const sheet = page.locator("dialog.suggest-sheet");
  await sheet.locator("#sg-send").click();
  await sheet.locator("#sg-failed").waitFor({ state: "visible" });
  assert.equal(await sheet.locator("#sg-send").innerText(), "Open GitHub");
  await page.evaluate(() => (window.open = (url) => (window.rfOpened = url)));
  await sheet.locator("#sg-send").click();
  const issue = new URL(await page.evaluate(() => window.rfOpened));
  assert.equal(issue.pathname, "/RowFrog/RowFrog/issues/new");
  assert.equal(issue.searchParams.get("title"), `Launch point suggestion: ${club.name}`);
  assert.match(issue.searchParams.get("body"), /Club id: `mrc-1880`/);
  assert.deepEqual(await stored(page, "rf.suggestedLaunchPoints"), ["mrc-1880"]);
  assert.equal(suggestions.length, 0);
  assert.deepEqual(errors, []);
  await context.close();
});

test("Add a place: a name lets it save, sharing sends it, and its page opens", async () => {
  suggestions.length = 0;
  const { page, errors, context } = await open(visitor());
  await page.goto(`${base}/app/#/add-place?name=`);
  const save = page.locator("#save");
  await page.locator("#place-map.leaflet-container").waitFor({ timeout: 20000 });
  assert.ok(await save.isDisabled(), "no saving without a name");
  // It starts at the home base; the Starnberger See's middle is more than 2 km away, so no water is named.
  assert.equal(await page.locator("#near").innerText(), "");
  await page.locator("#name").fill("  Our jetty  ");
  assert.ok(!(await save.isDisabled()));
  assert.match(await page.locator("#share-note").innerText(), /stays in this browser/);
  await page.locator("#share").check();
  assert.match(await page.locator("#share-note").innerText(), /sent to us/);
  await page.locator("#kind").selectOption({ index: 1 });
  await page.locator("#website").fill("example.org");
  await save.click();
  await page.waitForFunction(() => location.hash.startsWith("#/club/"));
  const saved = (await stored(page, "rf.clubs")).at(-1);
  assert.equal(saved.name, "Our jetty");
  assert.equal(saved.own.shared, true);
  await page.waitForFunction(() => document.body.innerText.includes("Our jetty"));
  assert.equal(suggestions.length, 1);
  assert.equal(suggestions[0].name, "Our jetty");
  assert.deepEqual(errors, []);
  await context.close();
});
