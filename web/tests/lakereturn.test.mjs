import { test } from "node:test";
import assert from "node:assert/strict";
import { hourIndexKeeping } from "../public/app/lake.js";

// A newer lake view on coming back to the tab: the website's lake map keeps the picked time as the app does (LakeViewTests).
const times = ["2026-12-13T10:00:00Z", "2026-12-13T11:00:00Z", "2026-12-13T12:00:00Z"];

test("a newer lake view keeps the picked time, though its place moved", () => {
  assert.equal(hourIndexKeeping("2026-12-13T11:00:00Z", times, 2), 1);
  assert.equal(hourIndexKeeping("2026-12-13T12:00:00Z", times.slice(1), 2), 1);
});

test("a time the newer view lacks becomes the hour running then, else the first", () => {
  assert.equal(hourIndexKeeping("2026-12-13T11:30:00Z", times, 0), 1);
  assert.equal(hourIndexKeeping("2026-12-13T14:00:00Z", times, 0), 2);
  assert.equal(hourIndexKeeping("2026-12-13T08:00:00Z", times, 2), 0);
});

test("with no time picked the old place stays inside the new hours", () => {
  assert.equal(hourIndexKeeping(null, times, 1), 1);
  assert.equal(hourIndexKeeping(null, times, 7), 2);
  assert.equal(hourIndexKeeping(null, times, -1), 0);
  assert.equal(hourIndexKeeping("2026-12-13T11:00:00Z", [], 1), 0);
});
