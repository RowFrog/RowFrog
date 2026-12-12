// "Build 723 · 22a69ce" in the footer, as Settings > About in the app (BuildInfo.swift).
// scripts/build_web.py stamps the real numbers into the BUILD line; the source says 1 · dev.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { BUILD, footerLinks, newerBuild, serverHasNewerBuild, BUILD_CHECK_GAP } from "../public/app/shared.js";

test("the footer names the build and the commit", () => {
  assert.deepEqual(BUILD, { build: "1", commit: "dev" });
  assert.match(footerLinks(), /<span class="build">Build 1 · dev<\/span>/);
});

test("the line build_web.py stamps is still there", () => {
  const shared = readFileSync(new URL("../public/app/shared.js", import.meta.url), "utf-8");
  assert.ok(shared.includes('export const BUILD = { build: "1", commit: "dev" };'));
  const index = readFileSync(new URL("../public/index.html", import.meta.url), "utf-8");
  assert.ok(index.includes("Build 1 · dev"));
});

test("a newer build on the server loads the page again (stale copies audit #16)", async () => {
  const running = { build: "900", commit: "a51998f" };
  assert.equal(newerBuild({ build: "901", commit: "953ccaf" }, running), true);
  assert.equal(newerBuild({ build: "900", commit: "a51998f" }, running), false);
  assert.equal(newerBuild(null, running), false);
  assert.equal(newerBuild({ version: "0.1.0" }, running), false);
  // Built from the source: never.
  assert.equal(newerBuild({ build: "901", commit: "953ccaf" }), false);
  // Asked at most every 10 minutes; a failed check counts as nothing new.
  let asked = 0;
  const server = async () => (asked++, { build: "901", commit: "953ccaf" });
  const t0 = 1_800_000_000_000;
  assert.equal(await serverHasNewerBuild(t0, server), false);
  assert.equal(await serverHasNewerBuild(t0 + 60_000, server), false);
  assert.equal(asked, 1);
  assert.equal(await serverHasNewerBuild(t0 + BUILD_CHECK_GAP, async () => { throw new TypeError("offline"); }), false);
});
