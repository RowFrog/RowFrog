import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { statechart } from "../public/app/statechart.js";
import { firstStartGate, firstStartPage, FIRST_START_GUARDS, FIRST_START_ACTIONS } from "../public/app/firststart.js";

// The first-start chart (read by the app too) and testdata/states/first-start.json, the cases the app's tests run.
const read = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const chart = read("../../ios/RowFrog/Charts/first-start.json");
const table = read("../../testdata/states/first-start.json");

/** What the device has stored, and the table's guards and actions on it. */
function device(start) {
  const stored = { ...start };
  const ran = [];
  const guard = (name) => ({
    safetyNeeded: !stored.safetyAccepted,
    tourNeeded: !stored.tourSeen,
    whatsNewReady: stored.tourSeen && !stored.whatsNewSeen && stored.clubs > 0,
  })[name] ?? assert.fail(`no guard ${name}`);
  const perform = (name) => {
    ran.push(name);
    if (name === "acceptSafety") stored.safetyAccepted = true;
    else if (name === "markTourSeen") Object.assign(stored, { tourSeen: true, whatsNewSeen: true });
    else if (name === "markWhatsNewSeen") stored.whatsNewSeen = true;
    else assert.fail(`no action ${name}`);
  };
  return { stored, ran, guard, perform };
}

test("the chart names only guards and actions the website writes, and every target is a state", () => {
  const machine = statechart(chart);
  assert.deepEqual(machine.names().guards, FIRST_START_GUARDS);
  assert.deepEqual(machine.names().actions, FIRST_START_ACTIONS);
  assert.deepEqual(machine.initial(), ["checking"]);
  assert.equal(machine.targets().length, 8);
});

for (const c of table.cases) {
  test(`first start: ${c.name}`, () => {
    const d = device(c.start);
    const gate = firstStartGate(chart, d.guard, d.perform);
    c.steps.forEach((step, i) => {
      const at = `step ${i + 1} (${step.send})`;
      if ("clubs" in step) d.stored.clubs = step.clubs;
      d.ran.length = 0;
      const taken = gate.send(step.send);
      const want = step.expect ?? {};
      assert.equal(taken, want.taken ?? true, `${at}: taken`);
      if ("page" in want) assert.equal(gate.page, want.page, `${at}: page`);
      if ("actions" in want) assert.deepEqual(d.ran, want.actions, `${at}: actions`);
    });
  });
}

test("firstStartPage answers from what is stored, without running actions", () => {
  assert.equal(firstStartPage(chart, (g) => g === "tourNeeded"), "tour");
  assert.equal(firstStartPage(chart, () => false), "open");
});
