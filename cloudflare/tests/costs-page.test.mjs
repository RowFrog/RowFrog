// The Costs page's helpers (cloudflare/usage/src/costs-page.js), which also run in the page.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  PAGE, appKind, busiestHour, compareRange, dailyValues, filterLines, groups, kindOf, limitBlock, mdTable, measuredAs, monthPace, periodRange, placeRows, placeTotals, mb, sumLines,
} from "../usage/src/costs-page.js";

test("the page's script parses", () => {
  const script = PAGE.match(/<script>([\s\S]*)<\/script>/)[1];
  assert.doesNotThrow(() => new Function(script));
  // wrangler bundles with keep_names: esbuild then adds __name(...) calls inside the page's functions.
  assert.match(script, /const __name = \(f\) => f;/);
});

test("periods by UTC day", () => {
  const t = "2026-11-29";
  assert.deepEqual(periodRange("today", t), { from: t, to: t });
  assert.deepEqual(periodRange("yesterday", t), { from: "2026-11-28", to: "2026-11-28" });
  assert.deepEqual(periodRange("7d", t), { from: "2026-11-23", to: t });
  assert.deepEqual(periodRange("month", t), { from: "2026-11-01", to: t });
  assert.deepEqual(periodRange("lastmonth", t), { from: "2026-10-01", to: "2026-10-31" });
  assert.deepEqual(periodRange("lastmonth", "2026-01-15"), { from: "2025-12-01", to: "2025-12-31" });
  assert.deepEqual(periodRange("3m", t), { from: "2026-09-01", to: t });
  assert.deepEqual(periodRange("12m", t), { from: "2025-11-30", to: t });
  assert.deepEqual(periodRange("winter", t), { from: "2026-11-01", to: t });
  assert.deepEqual(periodRange("winter", "2027-02-10"), { from: "2026-11-01", to: "2027-02-10" });
  assert.deepEqual(periodRange("winter", "2027-06-10"), { from: "2026-11-01", to: "2027-03-31" });
  assert.deepEqual(periodRange("summer", t), { from: "2026-04-01", to: "2026-10-31" });
  assert.deepEqual(periodRange("summer", "2027-05-02"), { from: "2027-04-01", to: "2027-05-02" });
});

test("compare with the period before or the same days a year before", () => {
  assert.deepEqual(compareRange("2026-11-01", "2026-11-29", "previous"), { from: "2026-10-03", to: "2026-10-31" });
  assert.deepEqual(compareRange("2026-11-01", "2026-11-29", "year"), { from: "2025-11-01", to: "2025-11-29" });
  assert.deepEqual(compareRange("2028-02-29", "2028-02-29", "year"), { from: "2027-02-28", to: "2027-02-28" });
  assert.equal(compareRange("2026-11-01", "2026-11-29", ""), null);
});

const L = (o) => ({ day: "2026-11-28", job: "publish", service: "open-meteo", category: "club-48h", part: "used", calls: 0, requests: 1, failed: 0, offline: 0, points: 0, variables: "", ...o });

test("filters and kinds", () => {
  const lines = [L({ calls: 10 }), L({ category: "lake-views", part: "other", calls: 20 }), L({ service: "dwd", category: "radar", part: "all" }), L({ category: "model-run-check", part: "all", job: "model-check" })];
  assert.deepEqual(lines.map(kindOf), ["clubs", "lakes", "other", "other"]);
  assert.equal(filterLines(lines, { kind: "lakes" }).length, 1);
  assert.equal(filterLines(lines, { service: "open-meteo", part: "used" }).length, 1);
  assert.equal(filterLines(lines, { job: "model-check" }).length, 1);
  assert.equal(filterLines(lines, {}).length, 4);
});

test("lines over days are added up; points the most on one day", () => {
  const rows = sumLines([L({ calls: 10, points: 5, variables: "a" }), L({ day: "2026-11-29", calls: 15, points: 8, failed: 1, variables: "b" })]);
  assert.deepEqual(rows, [{ service: "open-meteo", category: "club-48h", part: "used", job: "publish", calls: 25, requests: 2, failed: 1, offline: 0, points: 8, bytes_in: 0, bytes_out: 0, variables: "a,b" }]);
});

test("Open-Meteo calls by group", () => {
  const g = groups([L({ calls: 30 }), L({ part: "other", calls: 50 }), L({ category: "lake-views", part: "other", calls: 20 }), L({ category: "model-run-check", part: "all", calls: 0 }), L({ service: "dwd", calls: 9 })]);
  assert.deepEqual(g.map((x) => [x.key, x.calls, x.share]), [["used-clubs", 30, 0.3], ["unused-clubs", 50, 0.5], ["unused-lakes", 20, 0.2]]);
});

test("limit blocks per day and per month, Cloudflare from the reports", () => {
  const budget = [{ day: "2026-11-27", service: "open-meteo", job: "publish", calls: 5000 }, { day: "2026-11-28", service: "open-meteo", job: "publish", calls: 4000 },
    { day: "2026-11-28", service: "open-meteo", job: "model-check", calls: 1000 }];
  const v = dailyValues(budget, [], "open-meteo");
  assert.deepEqual(v, { "2026-11-27": 5000, "2026-11-28": 5000 });
  const day = limitBlock(v, "open-meteo", "2026-11-27", "2026-11-29", "day");
  assert.deepEqual(day.bars.map((b) => [b.key, b.used, b.share]), [["2026-11-27", 5000, 0.5], ["2026-11-28", 5000, 0.5], ["2026-11-29", undefined, null]]);
  assert.equal(day.busiest, "2026-11-27");
  const month = limitBlock(v, "open-meteo", "2026-11-27", "2026-11-29", "month");
  assert.deepEqual(month.bars.map((b) => [b.key, b.used, b.limit]), [["2026-11", 10000, 300000]]);
  const reports = [{ day: "2026-11-28", summary: { daily: { "cloudflare-workers": { "2026-11-27": 4000, "2026-11-26": 10 } } } },
    { day: "2026-11-29", summary: { daily: { "cloudflare-workers": { "2026-11-27": 4380, "2026-11-28": 4500 } } } }];
  assert.deepEqual(dailyValues([], reports, "cloudflare-workers"), { "2026-11-26": 10, "2026-11-27": 4380, "2026-11-28": 4500 });
});

test("the month so far and at the last week's pace", () => {
  const v = {};
  for (let d = 1; d <= 28; d++) v["2026-11-" + String(d).padStart(2, "0")] = 1000;
  const p = monthPace(v, "2026-11-29");
  assert.equal(p.soFar, 28000);
  assert.equal(p.projected, 30000); // 29 and 30 Nov at 1,000 a day
  // R2's billing period from the 10th: 10 to 28 Nov so far, 29 Nov to 9 Dec to come.
  const r2 = monthPace(v, "2026-11-29", 10);
  assert.equal(r2.month, "2026-11-10 to 2026-12-09");
  assert.equal(r2.soFar, 19000);
  assert.equal(r2.projected, 30000);
  assert.equal(monthPace({ "2026-12-03": 5 }, "2026-12-04", 10).month, "2026-11-10 to 2026-12-09");
});

test("how the budget check measured a limit", () => {
  assert.equal(measuredAs("hour"), "busiest 60 minutes, last 7 days");
  assert.equal(measuredAs("month"), "month, projected");
});

test("the busiest hour from the runs' calls", () => {
  const runs = [{ start: "2026-11-29T04:00:00Z", summary: { calls: { "open-meteo": 1200 } } }, { start: "2026-11-29T04:30:00Z", summary: { calls: { "open-meteo": 300 } } },
    { start: "2026-11-29T09:30:00Z", summary: { calls: { "open-meteo": 70 } } }, { start: "2026-11-29T10:00:00Z", summary: {} }];
  assert.deepEqual(busiestHour(runs, "open-meteo"), { hour: "2026-11-29T04:00:00Z", calls: 1500, hours: 2 });
  assert.equal(busiestHour([], "open-meteo"), null);
});

test("Markdown tables keep their columns", () => {
  assert.equal(mdTable(["a", "b"], [["x|y", "1\n2"]]), "| a | b |\n|---|---|\n| x/y | 1 2 |");
});

test("clubs and lakes: search, kind and use, most calls first with their share", () => {
  const places = [
    { kind: "club", id: "mrc-1880", used: 3, calls: 30 },
    { kind: "club", id: "frankfurter-rg-germania", used: 0, calls: 10 },
    { kind: "lake", id: "starnberger-see", used: 0, calls: 60 },
  ];
  assert.deepEqual(placeRows(places).map((p) => [p.id, p.share]), [["starnberger-see", 60], ["mrc-1880", 30], ["frankfurter-rg-germania", 10]]);
  assert.deepEqual(placeRows(places, { kind: "club" }).map((p) => [p.id, p.share]), [["mrc-1880", 75], ["frankfurter-rg-germania", 25]]);
  assert.deepEqual(placeRows(places, { use: "unused" }).map((p) => p.id), ["starnberger-see", "frankfurter-rg-germania"]);
  assert.deepEqual(placeRows(places, { q: "RG germ" }).map((p) => p.id), ["frankfurter-rg-germania"]);
  assert.deepEqual(placeTotals(placeRows(places)), { calls: 100, used: 30, unused: 70, nUsed: 1, nUnused: 2 });
});

test("bytes are added up per line and shown in MB; each Pi page by its address", () => {
  const rows = sumLines([L({ bytes_in: 1500000, bytes_out: 200 }), L({ day: "2026-11-29", bytes_in: 2500000 })]);
  assert.equal(rows[0].bytes_in, 4000000);
  assert.equal(rows[0].bytes_out, 200);
  assert.equal(mb(rows[0].bytes_in), "4.0");
  assert.equal(mb(0), "–");
  assert.equal(appKind({ service: "monitor", category: "monitors" }), "monitors.rowfrog.com");
  assert.equal(appKind({ service: "monitor", category: "monitors-raspiwoid" }), "monitors-raspiwoid.rowfrog.com");
  assert.equal(appKind({ service: "rowfrog-api", category: "maps" }), "maps");
});
