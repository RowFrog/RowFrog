// The river at a river club (river.js): the Current tile and its page, from the
// forecast's "river" block as backend/rowfrog/river.py writes it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { currentBody, currentTile, currentValue, levelBar, paceOnCurrent, riverLevel, riverSpeed, stateTitle, trendTitle } from "../public/app/river.js";

const gauge = { name: "München", water: "Isar", riverKm: 147.2, lat: 48.1, lon: 11.6, distanceKm: 2.4,
  meanCm: 120, meanHighCm: 250, highCm: 300, shippingStopsCm: 400, meanDischarge: 64 };
const limits = { currentAmberMs: 1.0, currentRedMs: 1.5 };
const now = (o) => ({ time: "2026-11-30T09:00:00+00:00", levelCm: 180, trend: "rising", state: "raised", discharge: 90,
  speedMs: 1.2, speedMeasured: true, groynesCovered: false, light: "amber",
  history: [{ time: "2026-11-28T09:00:00+00:00", levelCm: 150 }, { time: "2026-11-30T09:00:00+00:00", levelCm: 180 }], ...o });
const river = (o, g = gauge) => ({ gauge: g, limits, attribution: "WSV PEGELONLINE, DL-DE Zero 2.0", now: now(o) });

test("speeds, levels, states and trends in words", () => {
  assert.equal(riverSpeed(1.25), "1.3 m/s");
  assert.equal(riverSpeed(null), "–");
  assert.equal(riverLevel(320), "3.20 m");
  assert.equal(riverLevel(undefined), "–");
  assert.equal(stateTitle("shipping_stopped"), "Shipping stopped");
  assert.equal(stateTitle("something new"), "Water level");
  assert.equal(trendTitle("falling"), "falling");
  assert.equal(trendTitle(null), null);
});

test("the pace over ground with the current, and no headway against a strong one", () => {
  // 150 s/500 m is 3.33 m/s through the water.
  assert.equal(Math.round(paceOnCurrent(150, 1, true)), 115);
  assert.equal(Math.round(paceOnCurrent(150, 1, false)), 214);
  assert.equal(paceOnCurrent(150, 3.2, false), null);
});

test("the tile's value: the speed (≈ when worked out), the state, or why there is none", () => {
  assert.deepEqual(currentValue(river({})), ["1.2 m/s", "1.80 m · rising"]);
  assert.deepEqual(currentValue(river({ speedMeasured: false, trend: null })), ["≈ 1.2 m/s", "1.80 m"]);
  assert.deepEqual(currentValue(river({ speedMs: null, state: "high" })), ["High water", "1.80 m · rising"]);
  assert.deepEqual(currentValue(river({ state: "shipping_stopped" })), ["Shipping stopped", "1.80 m · rising"]);
  assert.deepEqual(currentValue({ gauge, now: null }), ["No reading", "Gauge München"]);
  assert.deepEqual(currentValue({ gauge: null, now: null }), ["No gauge", "Check the river yourself"]);
});

test("the level bar fills between mean water less 1 m and the shipping mark, coloured by the marks", () => {
  const fill = (html) => [Number(html.match(/height:([\d.]+)%/)[1]), html.match(/background:([^"]+)"/)[1]];
  // From 20 cm (mean less 1 m) to 400 cm: 210 cm is half way.
  assert.deepEqual(fill(levelBar(210, gauge)), [50, "#30b0c7"]);
  assert.deepEqual(fill(levelBar(300, gauge))[1], "var(--orange)");
  assert.deepEqual(fill(levelBar(420, gauge)), [100, "var(--red)"]);
  // Never quite empty, so the bar still shows.
  assert.ok(fill(levelBar(0, gauge))[0] > 20);
  // Without the shipping mark: mean high water plus 1 m is the top, and it turns orange from mean high water.
  assert.deepEqual(fill(levelBar(260, { ...gauge, shippingStopsCm: null, highCm: null }))[1], "var(--orange)");
  // Without any marks the level sits in the middle of its own ±1 m.
  assert.deepEqual(fill(levelBar(500, null)), [50, "#30b0c7"]);
});

test("the tile opens the river page and shows a dot unless green", () => {
  const tile = currentTile(river({}));
  assert.match(tile, /data-current/);
  assert.match(tile, /<strong>1\.2 m\/s<\/strong><small>1\.80 m · rising<\/small>/);
  assert.match(tile, /level-bar/);
  assert.doesNotMatch(currentTile(river({ light: "green" })), /class="dot/);
  assert.doesNotMatch(currentTile({ gauge, now: null }), /level-bar/);
});

test("the river page: warnings by state, the level chart and the pace table", () => {
  const body = currentBody(river({}));
  assert.match(body, /Flow speed measured at the gauge/);
  assert.match(body, /Raised water · 1\.80 m · rising/);
  assert.match(body, /<svg class="level-chart"/);
  assert.match(body, /Mean water/);
  assert.match(body, /Shipping stops/);
  assert.match(body, /Upstream<\/dt><dd>3:54 \/500 m/);
  assert.match(body, /Downstream<\/dt><dd>1:50 \/500 m/);
  assert.match(body, /Gauge München \(Isar\) · river km 147\.2 · 2\.4 km from the club/);
  assert.match(body, /Current amber from 1\.0 m\/s, red above 1\.5 m\/s/);
  assert.match(body, /Data: WSV PEGELONLINE, DL-DE Zero 2\.0/);
  assert.match(currentBody(river({ state: "shipping_stopped", speedMs: null })), /Above the shipping mark/);
  assert.match(currentBody(river({ state: "high" })), /High water: strong current/);
  assert.match(currentBody(river({ groynesCovered: true })), /Groynes may be under water/);
  assert.match(currentBody(river({ speedMeasured: false })), /Estimated mid-river/);
  assert.match(currentBody(river({ speedMs: 4 })), /Upstream<\/dt><dd>No headway/);
  // No speed: no pace table; one reading: no chart.
  const still = currentBody(river({ speedMs: null, history: [{ time: "2026-11-30T09:00:00+00:00", levelCm: 180 }] }));
  assert.doesNotMatch(still, /pace-table|level-chart/);
  // A flat level still gets a chart 20 cm high; a gauge without marks draws no rules.
  assert.match(currentBody(river({ history: [{ time: "2026-11-30T08:00:00+00:00", levelCm: 180 }, { time: "2026-11-30T09:00:00+00:00", levelCm: 181 }] },
    { ...gauge, meanCm: null, shippingStopsCm: null, riverKm: null })), /level-chart/);
});

test("the river page without a reading or without a gauge", () => {
  assert.match(currentBody({ gauge, limits, now: null }), /sent no recent reading/);
  const none = currentBody({ gauge: null, now: null });
  assert.match(none, /No federal gauge measures this river/);
  assert.match(none, /Data: WSV PEGELONLINE/);
  assert.doesNotMatch(none, /Reading /);
});
