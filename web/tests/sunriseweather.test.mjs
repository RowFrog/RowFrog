// 1 Dec 2026, MRC 1880 (owner's screenshots 07:22 and 07:44 CET): the top tile said
// `Sunrise at ${sunrise}: good to row from then.` and "Rowing again from 07:43" while fog kept
// 08:00 to 11:00 red in the 48-hour table; on 14 Dec gusts kept the day amber. The sunrise
// sentence now reads the light as the table's dots do (decision 0121). The app's twin is SunriseWeatherTests.
import { test } from "node:test";
import assert from "node:assert/strict";
import { hourExplanation, time } from "../public/app/shared.js";

const daylight = [{ date: "2026-12-01", sunrise: "2026-12-01T06:43:00Z", sunset: "2026-12-01T15:24:00Z" }];
const sunrise = time(new Date("2026-12-01T06:43:00Z")); // 07:43 in Munich, in the page's clock format
const fog = (light) => ({ condition: "fog", light });
const hour = (utc, light, reasons) => ({ time: `2026-12-01T${utc}:00:00Z`, light, reasons });

/** The morning of 1 Dec: the sunrise hour amber from fog, then `next` until 11:00 CET, then green. */
function morning(next) {
  const reasons = next === "green" ? [] : [fog(next)];
  return {
    daylight,
    hours: [
      hour("05", "red", [{ condition: "daylight", light: "red" }, fog("amber")]),
      hour("06", "red", [{ condition: "daylight", light: "red" }, fog("amber")]),
      ...["07", "08", "09", "10"].map((h) => hour(h, next, reasons)),
      hour("11", "green", []),
    ],
  };
}

const sunriseLine = (forecast) =>
  hourExplanation(forecast, { condition: "daylight", light: "red" }, forecast.hours[1], new Date("2026-12-01T06:22:00Z"));

test("the sunrise sentence never says good to row above a red table", () => {
  assert.equal(sunriseLine(morning("red")), `Sunrise at ${sunrise}, but stay ashore after it too.`);
});

test("the sunrise sentence takes the weather's amber", () => {
  assert.equal(sunriseLine(morning("amber")), `Sunrise at ${sunrise}: row with care from then.`);
});

test("a sunrise in good weather still says good to row", () => {
  const forecast = morning("green");
  forecast.hours[1] = hour("06", "red", [{ condition: "daylight", light: "red" }]);
  assert.equal(sunriseLine(forecast), `Sunrise at ${sunrise}: good to row from then.`);
});
