// Stale copies audit #6 (12 Dec 2026): each run's map files are in the run's own folder
// (the index's "folder"), so a page holding the last index never reads the next run's files.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.localStorage ??= { getItem: () => null, setItem: () => {}, removeItem: () => {} };
const { gridPath } = await import("../public/app/weathermap.js");

test("a map value file is read from its run's folder", () => {
  assert.equal(gridPath({ run: "2026-12-12T09:00:00Z", folder: "2026121209" }, "e9n46", "wind"), "maps/2026121209/e9n46/wind");
  // An index from before the folders.
  assert.equal(gridPath({ run: "2026-12-12T09:00:00Z" }, "e9n46", "wind"), "maps/e9n46/wind");
});
