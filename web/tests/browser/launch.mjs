import { chromium } from "playwright";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// How the browser tests start Chromium. On GitHub and the Mac, Playwright starts the
// Chromium build that `npx playwright install chromium` put in place for the pinned
// Playwright version. RW_CHROMIUM=<path to a chrome binary> starts another one instead,
// for machines whose Chromium comes with the system and not from Playwright (the cloud
// sessions: RW_CHROMIUM=/opt/pw-browsers/chromium). Playwright drives a Chromium a few
// versions older or newer than its own; the tests still pin nothing to that version.
export function launchOptions() {
  return process.env.RW_CHROMIUM ? { executablePath: process.env.RW_CHROMIUM } : {};
}

// RW_BROWSER_COVERAGE=<folder>: each page's JavaScript coverage (Chromium's V8 block
// coverage) is written there as one JSON file when its context or the browser closes,
// so scripts/coverage_summary.py can count what the browser tests run (the website's
// CI job sets it). Without it, the browser starts as before.

export async function launchBrowser() {
  const folder = process.env.RW_BROWSER_COVERAGE;
  if (!folder) return chromium.launch(launchOptions());
  // --no-lazy: V8 compiles every function at once, so a function no test calls is
  // reported with a count of 0; otherwise it is left out and looks as if it ran.
  const browser = await chromium.launch({ ...launchOptions(), args: ["--js-flags=--no-lazy"] });
  mkdirSync(folder, { recursive: true });
  const open = new Set();
  let saved = 0;
  async function save(page) {
    if (!open.delete(page)) return;
    try {
      const entries = await page.coverage.stopJSCoverage();
      // Only the site's own scripts; their source stays out (the files are in the repository).
      const own = entries.filter((e) => /^http:\/\/127\.0\.0\.1:\d+\//.test(e.url)).map(({ url, functions }) => ({ url, functions }));
      writeFileSync(join(folder, `${process.pid}-${++saved}.json`), JSON.stringify(own));
    } catch {
      // A page that crashed or was already gone has nothing to give.
    }
  }
  const newContext = browser.newContext.bind(browser);
  browser.newContext = async (...args) => {
    const context = await newContext(...args);
    const newPage = context.newPage.bind(context);
    const mine = new Set();
    context.newPage = async (...a) => {
      const page = await newPage(...a);
      await page.coverage.startJSCoverage({ resetOnNavigation: false });
      open.add(page);
      mine.add(page);
      return page;
    };
    const closeContext = context.close.bind(context);
    context.close = async (...a) => {
      for (const page of mine) await save(page);
      return closeContext(...a);
    };
    return context;
  };
  const close = browser.close.bind(browser);
  browser.close = async (...a) => {
    for (const page of [...open]) await save(page);
    return close(...a);
  };
  return browser;
}
