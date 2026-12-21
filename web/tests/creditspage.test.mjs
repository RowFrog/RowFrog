// The Data sources page (/credits/) names every source a club or lake page can credit:
// the backend's *_CREDIT texts (backend/rowfrog/club_forecast.py, decision 0133).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const root = new URL("../../", import.meta.url);
const api = readFileSync(new URL("backend/rowfrog/club_forecast.py", root), "utf8");
const page = readFileSync(new URL("web/public/credits/index.html", root), "utf8")
  .replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/\s+/g, " ");

/** Every credit text of the backend: plain strings and the values of the per-source tables. */
function backendCredits() {
  const blocks = [...api.matchAll(/^\w+_CREDIT = (\{[\s\S]*?^\}|"[^"\n]*")/gm)].map((m) => m[1]);
  return blocks.flatMap((b) => [...b.matchAll(/"([^"]+: [^"]+)"/g)].map((m) => m[1]));
}

/** The source a credit names: after "Kind: ", before the licence, without "via"/"with" and brackets. */
function source(credit) {
  return credit.split(": ").slice(1).join(": ").split(", ")[0]
    .replace(/^(via|with) /, "").replace(/ via .*$/, "").replace(/ \([^)]*\)/g, "").trim();
}

test("the backend has credit texts to compare", () => {
  assert.ok(backendCredits().length >= 15, backendCredits().join("\n"));
});

test("the Data sources page names every source the backend credits", () => {
  const missing = backendCredits().filter((c) => !page.includes(source(c)));
  assert.deepEqual(missing, [], "add these sources to web/public/credits/index.html");
});
