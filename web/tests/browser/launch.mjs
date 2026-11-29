// How the browser tests start Chromium. On GitHub and the Mac, Playwright starts the
// Chromium build that `npx playwright install chromium` put in place for the pinned
// Playwright version. RW_CHROMIUM=<path to a chrome binary> starts another one instead,
// for machines whose Chromium comes with the system and not from Playwright (the cloud
// sessions: RW_CHROMIUM=/opt/pw-browsers/chromium). Playwright drives a Chromium a few
// versions older or newer than its own; the tests still pin nothing to that version.
export function launchOptions() {
  return process.env.RW_CHROMIUM ? { executablePath: process.env.RW_CHROMIUM } : {};
}
