// Look checks with a background picture and the on-screen keyboard (owner, 12 Nov 2026: "how could that slip
// through?"). The other browser tests run on the plain background with no keyboard, so three bugs passed them:
// a dark bar over a frosted tile, a sign off the middle of its frame, and the picture riding up over the keyboard.
// This walks the pages with a picture, in both tile looks and both colour schemes, in every layout, and checks:
//  - inside a frosted tile nothing has its own solid colour, except what is meant to (the pinned table header);
//  - signs in thumbnails and round buttons sit in the middle of their frame;
//  - with the keyboard open (simulated: Chromium has none) the picture still covers the visible screen.
// Run: python scripts/build_web.py && node --test web/tests/browser/
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { deflateRawSync } from "node:zlib";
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
const lakeView = JSON.parse(await readFile(join(API, `lakes/${club.lakeId}/view`), "utf8"));

let server, base, browser;

before(async () => {
  server = createServer(async (req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, "http://x").pathname));
    const api = path.startsWith("/v1/");
    let file = api ? join(API, path.slice(4)) : join(DIST, path);
    if (!api && path.endsWith("/")) file = join(file, "index.html");
    try {
      const body = await readFile(file);
      // The site's Content Security Policy, enforced here (the live site only reports it
      // for now), so a page that needs a source it doesn't list fails this test.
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

/** Every layout the website has (as layout.test.mjs). */
const LAYOUTS = [
  { name: "phone portrait", viewport: { width: 390, height: 844 }, touch: true },
  { name: "phone landscape", viewport: { width: 844, height: 390 }, touch: true },
  { name: "tablet portrait", viewport: { width: 820, height: 1180 }, touch: true },
  { name: "tablet landscape", viewport: { width: 1180, height: 820 }, touch: true },
  { name: "computer wide", viewport: { width: 1400, height: 1000 } },
];

const visitor = (extra = {}) => ({
  "rf.safety": { version: 1, at: forecast.generatedAt }, "rf.tourSeen": true, "rf.tipsClosed": true, "rf.language": "en",
  "rf.clubs": [club], "rf.background": "sample:lake-waves", ...extra,
});

async function openIn(layout, storage, scheme = "light", init = null) {
  const context = await browser.newContext({ viewport: layout.viewport, isMobile: Boolean(layout.touch), hasTouch: Boolean(layout.touch),
    locale: "en-GB", timezoneId: "Europe/Berlin", colorScheme: scheme });
  await context.route((url) => !url.href.startsWith(base), (route) => route.abort());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.install({ time: new Date(forecast.generatedAt) });
  if (init) await page.addInitScript(init);
  await page.addInitScript(([api, entries]) => {
    globalThis.RF_API = api;
    if (!sessionStorage.getItem("rf.test")) {
      sessionStorage.setItem("rf.test", "1");
      for (const [k, v] of Object.entries(entries)) localStorage.setItem(k, JSON.stringify(v));
    }
  }, [`${base}/v1`, storage]);
  return { page, errors, context };
}

/** Elements inside frosted tiles that paint their own (nearly) solid colour and so show as a block on the glass. */
const solidInFrosted = (page) => page.evaluate(() => {
  if (!document.body.matches('.has-picture[data-tiles="frosted"]')) return ["the page has no frosted picture"];
  const alpha = (c) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return c.includes("color(") ? Number((c.match(/\/\s*([\d.]+)/) ?? [0, 1])[1]) : 0;
    const p = m[1].split(/[\s,/]+/).filter(Boolean);
    return p.length > 3 ? Number(p[3]) : 1;
  };
  // Meant to be solid: the pinned table header (its layer), coloured dots, chips and pills with their own fill.
  // Tips are tinted glass since the owner's pick C (12 Nov 2026), so they are checked too.
  const meant = ".hhead.stuck, .dot, .light, .pill, .chip, button, a, input, select, .switch, svg, img, canvas, .leaflet-container, .map, [class*='map'], .nightline, .bar, .fill, .swatch, .badge, mark";
  const out = [];
  for (const card of document.querySelectorAll(".card")) {
    for (const el of card.querySelectorAll("*")) {
      const box = el.getBoundingClientRect();
      if (box.width < 120 || box.height < 16 || el.closest(meant)) continue;
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") continue;
      if (alpha(style.backgroundColor) >= 0.85) out.push(`${el.tagName.toLowerCase()}.${[...el.classList].join(".")} (${style.backgroundColor})`);
    }
  }
  return out;
});

for (const layout of LAYOUTS) for (const tiles of ["frosted", "solid"]) for (const scheme of ["light", "dark"]) {
  test(`looks: ${layout.name}, ${tiles} tiles, ${scheme}: club page and settings with a picture`, async () => {
    const { page, errors, context } = await openIn(layout, visitor({ "rf.tileStyle": tiles }), scheme);
    await page.goto(`${base}/app/#/club/mrc-1880`);
    await page.locator(".hhead").first().waitFor({ timeout: 20000 });
    await page.waitForTimeout(500);
    assert.equal(await page.evaluate(() => document.body.classList.contains("has-picture")), true, "the picture shows");
    if (tiles === "frosted") {
      assert.deepEqual(await solidInFrosted(page), [], "nothing in a frosted tile paints a solid block (loaded)");
      // The table header pinned at the top: its layer must hide the rows under it.
      await page.evaluate(() => { const h = document.querySelector(".hhead"); scrollBy(0, h.getBoundingClientRect().top + 300); });
      await page.waitForTimeout(300);
      const pinned = await page.evaluate(() => {
        const h = document.querySelector(".hhead");
        return h.classList.contains("stuck") ? getComputedStyle(h, "::before").backgroundColor : null;
      });
      // It is the tile's own glass, as in the app: no layer of its own (a grey bar on the glass, 12 Nov 2026).
      if (pinned) assert.ok(/rgba\(0, 0, 0, 0\)|transparent/.test(pinned), `the pinned header has no layer of its own (${pinned})`);
      // The rows end at its bottom, so none reads through it where the browser does not blur
      // behind it (Safari inside a frosted tile; owner's iPhone shot, 12 Nov 2026).
      const hidden = await page.evaluate(() => {
        const h = document.querySelector(".hhead");
        if (!h.classList.contains("stuck")) return null;
        const rows = h.nextElementSibling;
        const shown = rows.getBoundingClientRect().top + (parseFloat((getComputedStyle(rows).clipPath.match(/inset\(([\d.]+)px/) ?? [0, 0])[1]));
        return shown - h.getBoundingClientRect().bottom;
      });
      if (hidden !== null) assert.ok(Math.abs(hidden) <= 1, `the rows start at the pinned header's bottom (off by ${hidden} px)`);
      assert.deepEqual(await solidInFrosted(page), [], "nothing in a frosted tile paints a solid block (scrolled)");
    }
    // Settings: the background pictures row's sign sits in the middle of its frame.
    await page.goto(`${base}/app/#/settings/appearance`);
    await page.locator("#bg-thumb").waitFor();
    await page.evaluate(() => localStorage.setItem("rf.background", JSON.stringify("none")));
    await page.reload();
    await page.locator("#bg-thumb svg").waitFor();
    const off = await page.evaluate(() => {
      const f = document.querySelector("#bg-thumb").getBoundingClientRect(), s = document.querySelector("#bg-thumb svg").getBoundingClientRect();
      return [Math.abs((f.left + f.right) / 2 - (s.left + s.right) / 2), Math.abs((f.top + f.bottom) / 2 - (s.top + s.bottom) / 2)];
    });
    assert.ok(off[0] <= 1 && off[1] <= 1, `the "no picture" sign is ${off.map(Math.round)} px off the middle of its frame`);
    assert.deepEqual(errors, []);
    await context.close();
  });
}

test("looks: signs sit in the middle of the picture choices and round buttons", async () => {
  const { page, errors, context } = await openIn(LAYOUTS[0], visitor());
  await page.goto(`${base}/app/#/settings/backgrounds`);
  await page.locator("[data-target=all]").click();
  await page.locator(".bg-option .thumb svg").first().waitFor();
  const off = await page.evaluate(() => [...document.querySelectorAll(".bg-option .thumb, .round, .g")].flatMap((frame) => {
    const svgs = [...frame.children].filter((c) => c.matches("svg.i"));
    if (svgs.length !== 1 || frame.children.length !== 1) return [];
    const f = frame.getBoundingClientRect(), s = svgs[0].getBoundingClientRect();
    if (!f.width || !s.width) return [];
    const dx = (f.left + f.right) / 2 - (s.left + s.right) / 2, dy = (f.top + f.bottom) / 2 - (s.top + s.bottom) / 2;
    return Math.abs(dx) > 1.5 || Math.abs(dy) > 1.5 ? [`${frame.className}: ${Math.round(dx)},${Math.round(dy)}`] : [];
  }));
  assert.deepEqual(off, [], "signs off the middle of their frame");
  assert.deepEqual(errors, []);
  await context.close();
});

for (const layout of LAYOUTS.filter((l) => l.touch)) {
  test(`looks: ${layout.name}: the picture stays on the screen while the keyboard is open`, async () => {
    // Safari slides the visible part down to the search; Chromium has no on-screen keyboard, so visualViewport is faked.
    const fakeKeyboard = () => {
      const fake = new EventTarget();
      Object.assign(fake, { height: innerHeight, width: innerWidth, offsetTop: 0, offsetLeft: 0, scale: 1 });
      Object.defineProperty(window, "visualViewport", { get: () => fake });
      window.__keyboard = (height, top) => { fake.height = height; fake.offsetTop = top; fake.dispatchEvent(new Event("resize")); };
    };
    const { page, errors, context } = await openIn(layout, visitor({ "rf.clubs": [] }), "dark", fakeKeyboard);
    await page.goto(`${base}/app/#/`);
    await page.locator("#page-picture").waitFor({ state: "attached" });
    await page.waitForTimeout(300);
    const h = layout.viewport.height, keyboard = Math.round(h * 0.4), slid = Math.round(h * 0.3);
    await page.evaluate(([v, top]) => window.__keyboard(v, top), [h - keyboard, slid]);
    await page.waitForTimeout(200);
    const top = await page.evaluate(() => document.querySelector("#page-picture").getBoundingClientRect().top);
    assert.ok(Math.abs(top - slid) <= 1, `the picture's top is ${Math.round(top)} px down the page; it must follow the visible part (${slid} px)`);
    await page.evaluate(([v]) => window.__keyboard(v, 0), [h]);
    await page.waitForTimeout(200);
    assert.ok(Math.abs(await page.evaluate(() => document.querySelector("#page-picture").getBoundingClientRect().top)) <= 1, "back in place once the keyboard closes");
    assert.deepEqual(errors, []);
    await context.close();
  });
}

// Decision 0054 (app #546): no bar over the club page; while scrolled the cards blur away under the buttons, over
// the area beside the list only, and the Home Screen's clock strip (theme-color) takes the page's or picture's colour.
for (const layout of [LAYOUTS[0], LAYOUTS[3]]) for (const background of ["sample:lake-waves", "none"]) {
  test(`looks: ${layout.name}, ${background === "none" ? "no picture" : "picture"}: the soft top edge`, async () => {
    const { page, errors, context } = await openIn(layout, visitor({ "rf.background": background }));
    await page.goto(`${base}/app/#/club/mrc-1880`);
    await page.locator(".hhead").first().waitFor({ timeout: 20000 });
    await page.waitForTimeout(500);
    const edge = () => page.evaluate(() => {
      const box = document.querySelector(".soft-edge").getBoundingClientRect();
      const side = document.querySelector("aside.side")?.getBoundingClientRect();
      const bar = document.querySelector(".top-title").getBoundingClientRect();
      const shown = [...document.querySelectorAll(".soft-edge > *")].map((el) => Number(getComputedStyle(el).opacity));
      const blurs = [...document.querySelectorAll(".soft-edge > i")].map((el) => getComputedStyle(el).backdropFilter);
      return { left: box.left, bottom: box.bottom, sideRight: side?.width ? side.right : 0, barBottom: bar.bottom, shown, blurs,
        strip: document.querySelector('meta[name="theme-color"]').content, before: getComputedStyle(document.body, "::before").display,
        nameShown: document.body.classList.contains("title-gone") || document.body.classList.contains("wide-bar") };
    });
    const rest = await edge();
    assert.ok(rest.shown.every((o) => o === 0), `nothing drawn at the top while the page is at its top (${rest.shown})`);
    assert.equal(rest.before, "none", "no thin strip behind the clock on club pages");
    if (background === "none") assert.equal(rest.strip, "#f2f2f7", "the clock strip has the page's colour");
    else assert.notEqual(rest.strip, "#f2f2f7", "the clock strip takes the picture's colour");
    await page.evaluate(() => scrollTo(0, 400));
    await page.waitForTimeout(500);
    const now = await edge();
    assert.ok(now.shown.every((o) => o === 1), `the edge shows while scrolled (${now.shown})`);
    assert.deepEqual(now.blurs, ["blur(1px)", "blur(3px)", "blur(6px)", "blur(12px)"], "the blur grows towards the top");
    assert.ok(now.left >= now.sideRight - 0.5, `the edge stays off the list (${now.left} < ${now.sideRight})`);
    // As the app's TopEdgeBlur (runOut 34): below the small name and the buttons once they show, else below the clock.
    const line = now.nameShown ? now.barBottom : 0;
    assert.ok(Math.abs(now.bottom - (line + 34)) <= 1, `the edge ends 34 px below ${now.nameShown ? "the line of buttons" : "the clock"} (${now.bottom} vs ${line})`);
    assert.deepEqual(errors, []);
    await context.close();
  });
}

// Owner's shot, 22 Dec 2026: with a picture and frosted tiles the All values bubble under the top tile lay behind the
// lake view tile; only its edge and point showed between the two. Each frosted tile is a layer of its own, painted in
// page order. The tips that would show first on the club page are closed, so the bubble is the page's one tip.
const BEFORE_ALL_VALUES = ["topTile", "nearbyWater", "waterLevel", "riverCurrent", "coldWater", "boatsElsewhere"];
for (const scheme of ["light", "dark"]) {
  test(`looks: phone portrait, frosted tiles, ${scheme}: the All values bubble lies over the next tile`, async () => {
    const { page, errors, context } = await openIn(LAYOUTS[0], visitor({ "rf.tileStyle": "frosted", "rf.tipsClosed": BEFORE_ALL_VALUES }), scheme);
    await page.goto(`${base}/app/#/club/mrc-1880`);
    const bubble = page.locator('.card.now > .tip.pop[data-tip="allValues"]');
    await bubble.waitFor({ timeout: 20000 });
    await page.waitForTimeout(500);
    const hit = await bubble.evaluate((tip) => {
      const box = tip.getBoundingClientRect();
      const below = tip.closest(".card").getBoundingClientRect().bottom;
      // The bubble's middle and its part below the top tile, where the next tile lies.
      const points = [[box.left + box.width / 2, box.top + box.height / 2], [box.left + 24, Math.max(below + 8, box.top + 8)]];
      return points.map(([x, y]) => tip.contains(document.elementFromPoint(x, y)));
    });
    assert.deepEqual(hit, [true, true], "the bubble is on top where it hangs over the next tile");
    const blur = await bubble.evaluate((tip) => getComputedStyle(tip).backdropFilter);
    assert.equal(blur, "none", "out of its tile the bubble has nothing of the tile behind it to blur, so it is solid");
    assert.deepEqual(errors, []);
    await context.close();
  });
}

/** A weather map index and wind files for one tile around the lake, at the lake view's hours, for the arrows on land. */
function landWindFiles() {
  const columns = 8;
  const rows = 8;
  const hours = lakeView.hours.map((x) => x.time);
  const index = { run: hours[0], folder: "test-run", hours, columns, rows, arrowStep: 2,
    values: { wind: { offset: 0, scale: 0.1 }, windDirection: { offset: 0, scale: 2 } },
    tiles: [{ id: "e9n46", west: 10, east: 12.5, south: 47, north: 48.8 }] };
  return {
    index: JSON.stringify(index),
    // 3 m/s from the east everywhere.
    wind: deflateRawSync(Buffer.alloc(hours.length * columns * rows, 30)),
    windDirection: deflateRawSync(Buffer.alloc(hours.length * (columns / 2) * (rows / 2), 45)),
  };
}

// Owner, 22 Dec 2026: in dark mode the lake view tile's arrows were sometimes dark everywhere, on land too, over the
// dark street map. The arrows' colours follow the street map, and when the land's wind came in while the map's tiles
// were still loading, the tile was not drawn again once they had come. Here the tiles wait until the wind is in.
test("looks: dark mode: the lake view tile's arrows on land are light once the dark street map is in", async () => {
  const { page, errors, context } = await openIn(LAYOUTS[0], visitor({ "rf.background": "none" }), "dark");
  const files = landWindFiles();
  let tilesAsked;
  const asked = new Promise((done) => { tilesAsked = done; });
  let windIn;
  const wind = new Promise((done) => { windIn = done; });
  let served = 0;
  await context.route((url) => url.pathname.endsWith("/app/config.json"), (route) => route.fulfill({ contentType: "application/json", body: '{"maptilerKey":"k"}' }));
  await context.route((url) => url.pathname.endsWith("/v1/maps/index"), async (route) => {
    await asked;
    await route.fulfill({ contentType: "application/json", body: files.index });
  });
  await context.route((url) => url.pathname.includes("/v1/maps/test-run/"), async (route) => {
    await route.fulfill({ body: route.request().url().endsWith("windDirection") ? files.windDirection : files.wind });
    if (++served === 2) windIn();
  });
  await context.route((url) => url.hostname === "api.maptiler.com", async (route) => {
    tilesAsked();
    await wind;
    // Time for the page to draw the tile again with the land's wind before the map comes.
    await new Promise((done) => setTimeout(done, 500));
    await route.fulfill({ contentType: "image/png", body: DARK_PNG, headers: { "Access-Control-Allow-Origin": "*" } });
  });
  await page.goto(`${base}/app/#/club/mrc-1880`);
  const canvas = page.locator(".lake-card canvas.mini");
  await canvas.waitFor({ timeout: 20000 });
  await page.waitForFunction(() => document.querySelector(".lake-card canvas.mini")?.style.backgroundImage, null, { timeout: 20000 });
  await page.waitForTimeout(500);
  const lightArrows = await canvas.evaluate((c) => {
    // The arrows lie on a grid 40 px apart, every other row shifted by half (windArrows, MINI_ARROW_SPACING). A light
    // arrow's middle is solid white; a dark one's is dark, with a see-through white edge.
    const ratio = c.width / c.clientWidth;
    const data = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const solidWhite = (px, py) => {
      const i = (py * c.width + px) * 4;
      return data[i] > 230 && data[i + 1] > 230 && data[i + 2] > 230 && data[i + 3] > 240;
    };
    let light = 0;
    for (let y = 20, row = 0; y < c.clientHeight; y += 40, row++) {
      for (let x = row % 2 ? 0 : 20; x < c.clientWidth; x += 40) {
        const [px, py] = [Math.round(x * ratio), Math.round(y * ratio)];
        const near = [-1, 0, 1].flatMap((dy) => [-1, 0, 1].map((dx) => [px + dx, py + dy]));
        if (near.some(([nx, ny]) => nx >= 0 && ny >= 0 && nx < c.width && ny < c.height && solidWhite(nx, ny))) light++;
      }
    }
    return light;
  });
  assert.ok(served >= 2, "the land's wind was loaded");
  assert.ok(lightArrows >= 3, `the arrows on land are light over the dark street map (${lightArrows} light)`);
  assert.deepEqual(errors, []);
  await context.close();
});

/** A dark grey street map tile (1 px, stretched). */
const DARK_PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGPQ0TP+DwACpAGNbrFQoAAAAABJRU5ErkJggg==", "base64");
