import { test } from "node:test";
import assert from "node:assert/strict";
import { parseReading, ahead, rainOutlook, rainLines, skyNow, radarSummary, radarFrames, radarRegion, radarUrl, nearestFrame, radarCovers, radarTitleMark, radarStatus } from "../public/app/radar.js";
import { conditionData, conditionDetail } from "../public/app/values.js";
import { time } from "../public/app/shared.js";

const MIN = 60000;
const now = Math.floor(Date.now() / (5 * MIN)) * 5 * MIN;
const radar = (values) => ({ reference: now, steps: values.map((mm, i) => ({ time: now + i * 15 * MIN, mm })) });
const hour = (offset, mm = 0, code = 0) => ({ time: new Date(Math.floor(now / 3600000) * 3600000 + offset * 3600000).toISOString(), precipitationMm: mm, weatherCode: code });

test("a radar reading is DWD's rain of 5 minutes, given per hour", () => {
  // 0.487 mm in 5 minutes: DWD's map draws it yellow (5-7.5 mm/h), checked 6 Dec 2026.
  const body = (v) => ({ features: [{ properties: { RV_ANALYSIS: v, TIME: "2026-12-06T18:50:00Z", REFERENCE_TIME: "2026-12-06T18:50:00Z" } }] });
  assert.ok(Math.abs(parseReading(body(0.487)).mm - 5.844) < 1e-9);
  assert.equal(parseReading(body(-0.0003)).mm, 0);
  assert.equal(parseReading(body(null)).time, Date.parse("2026-12-06T18:50:00Z"));
  assert.throws(() => parseReading({ features: [] }));
});

test("the radar ahead of a moment keeps at least half an hour", () => {
  const r = radar([0, 0, 0, 0, 0, 0, 0, 0, 0]);
  assert.equal(ahead(r, now).steps.length, 9);
  assert.equal(ahead(r, now + 90 * MIN).steps.length, 3);
  assert.equal(ahead(r, now + 105 * MIN), null);
  assert.equal(ahead(null, now), null);
});

test("dry radar: rain from the radar, else nothing coming", () => {
  const hours = [hour(0), hour(1), hour(2), hour(3)];
  const wet = rainOutlook(radar([0, 0, 0.6, 1.8, 0, 0, 0, 0, 0]), hours);
  assert.equal(wet.now, null);
  assert.equal(wet.next.fromRadar, true);
  assert.match(wet.next.text, /^Rain from /);
  assert.equal(rainOutlook(radar([0, 0, 0, 0, 0, 0, 0, 0, 0]), hours).summary, "No rain in the next 2 hours");
});

test("raining: dry again or heavier, whichever comes first; snow named from the forecast", () => {
  const hours = [hour(-1), hour(0), hour(1), hour(2), hour(3)];
  const ends = rainOutlook(radar([1, 1, 0, 0, 0, 0, 0, 0, 0]), hours);
  assert.equal(ends.now, "Light rain");
  assert.match(ends.next.text, /^Dry from /);
  const heavier = rainOutlook(radar([1, 3, 3, 0, 0, 0, 0, 0, 0]), hours);
  assert.match(heavier.next.text, /^Heavier from /);
  const snow = rainOutlook(radar([1, 1, 1, 1, 1, 1, 1, 1, 1]), hours.map((x) => ({ ...x, precipitationMm: 1, weatherCode: 73 })));
  assert.equal(snow.now, "Snow");
  assert.equal(snow.next.text, "No end in sight");
  assert.equal(snow.next.fromRadar, false);
});

test("the tile's lines: the radar for two hours, the forecast after them", () => {
  const forecast = { hours: [hour(0), hour(1), hour(2), hour(3, 1.2, 61), hour(4)] };
  const dry = rainLines(conditionData(forecast, forecast.hours[0], radar([0, 0, 0, 0, 0, 0, 0, 0, 0])));
  assert.equal(dry.value, "Dry");
  assert.equal(dry.fromRadar, false);
  assert.match(dry.detail, /^Rain from /);
  const wet = rainLines(conditionData(forecast, forecast.hours[0], radar([2, 2, 0, 0, 0, 0, 0, 0, 0])));
  assert.equal(wet.value, "Light rain");
  assert.equal(wet.fromRadar, true);
  // Without the radar, the forecast as before.
  assert.equal(rainLines(conditionData(forecast, forecast.hours[0])).value, "Dry");
});

test("a forecast row is the hour from its time stamp, and its rain never starts before the radar's end", () => {
  // The backend puts each hour's rain under the hour it fell, so the 15:00 row is 15:00 to 16:00 (decision 0043).
  const H = Math.floor(now / 3600000) * 3600000;
  const forecast = { hours: [hour(0), hour(1), hour(2), hour(3, 0, 61), hour(4, 0.5, 61), hour(5), hour(6)] };
  assert.equal(rainLines(conditionData(forecast, forecast.hours[0])).detail, `Rain from ${time(H + 3 * 3600000)}`);
  // Without radar the running hour's own row says what falls now.
  const falling = { hours: [hour(0, 0.4, 61), hour(1), hour(2), hour(3)] };
  assert.equal(rainLines(conditionData(falling, falling.hours[0])).detail, "Rain");
  // A dry radar to now + 2 h and rain in the hour it ends in: the rain starts where the radar stops looking.
  const soon = { hours: [hour(0), hour(1), hour(2, 0.5, 61), hour(3), hour(4)] };
  assert.equal(rainLines(conditionData(soon, soon.hours[0], radar([0, 0, 0, 0, 0, 0, 0, 0, 0]))).detail, `Rain from ${time(now + 120 * MIN)}`);
  // Raining to the radar's end: the first dry row starts at its own time.
  const wet = { hours: [hour(0, 1, 61), hour(1, 1, 61), hour(2, 1, 61), hour(3, 1, 61), hour(4), hour(5)] };
  const until = rainOutlook(radar([1, 1, 1, 1, 1, 1, 1, 1, 1]), wet.hours);
  assert.equal(until.next.text, `Until about ${time(H + 4 * 3600000)}`);
});

test("drizzle under 0.1 mm is named, never called dry beside its symbol", () => {
  const forecast = { hours: [hour(0, 0.04, 51), hour(1), hour(2), hour(3), hour(4)] };
  const lines = rainLines(conditionData(forecast, forecast.hours[0]));
  assert.equal(lines.value, "Drizzle");
  assert.match(lines.detail, /^Under 0\.1 mm$/);
  // The radar sees no drizzle, so its dry does not hide the forecast's.
  assert.equal(rainLines(conditionData(forecast, forecast.hours[0], radar([0, 0, 0, 0, 0, 0, 0, 0, 0]))).value, "Drizzle");
  // The headline keeps the drizzle symbol beside it; the radar's dry still hides the model's rain.
  assert.equal(skyNow(conditionData(forecast, forecast.hours[0], radar([0, 0, 0, 0, 0, 0, 0, 0, 0]))), "drizzle");
  const rainy = { hours: [hour(0, 0.8, 61), hour(1), hour(2), hour(3), hour(4)] };
  assert.notEqual(skyNow(conditionData(rainy, rainy.hours[0], radar([0, 0, 0, 0, 0, 0, 0, 0, 0]))), "rain");
  // Drizzle later on counts as something coming, not "Dry next 24 h".
  const later = { hours: [hour(0), hour(1), hour(2), hour(3, 0.02, 53), hour(4)] };
  assert.match(rainLines(conditionData(later, later.hours[0])).detail, /^Drizzle from /);
});

test("the radar card's line names the heaviest rain", () => {
  assert.match(radarSummary(radar([0, 0, 12, 1, 0, 0, 0, 0, 0])), /^Heavy rain from /);
  assert.equal(radarSummary(radar([0, 0, 0, 0, 0, 0, 0, 0, 0])), "No rain in the next 2 hours");
});

test("a forecast radar picture is kept with the radar picture it starts from (stale copies audit #7)", () => {
  const region = radarRegion({ lat: 47.95, lon: 11.35 });
  const made = (url) => new URL(url).searchParams.get("made");
  // Measured: by time alone, the same picture whatever the latest radar picture is.
  assert.equal(made(radarUrl(region, now - 15 * MIN, now)), null);
  assert.equal(radarUrl(region, now, now), radarUrl(region, now, now + 5 * MIN));
  // Forecast: a newer nowcast for the same time is a new picture.
  const later = now + 30 * MIN;
  assert.equal(made(radarUrl(region, later, now)), new Date(now).toISOString().replace(".000", ""));
  assert.notEqual(radarUrl(region, later, now), radarUrl(region, later, now + 5 * MIN));
  // Once measured, the time's picture is no longer the forecast's.
  assert.notEqual(radarUrl(region, later, now), radarUrl(region, later, later));
  assert.equal(new URL(radarUrl(region, later, now)).searchParams.get("TIME"), new Date(later).toISOString().replace(".000", ""));
});

test("the radar map: frames from an hour ago to two ahead, and its square around the club", () => {
  const frames = radarFrames(now, 15);
  assert.equal(frames.length, 13);
  assert.equal(frames[4], now);
  assert.equal(radarFrames(now, 30).length, 7);
  assert.equal(nearestFrame(now + 8 * MIN, frames), now + 15 * MIN);
  assert.equal(nearestFrame(now + 3 * 3600000, frames), null);
  assert.ok(radarCovers(now - 50 * MIN) && !radarCovers(now - 70 * MIN, Date.now()));
  const region = radarRegion({ lat: 47.95, lon: 11.35 });
  const [[south, west], [north, east]] = region.bounds;
  assert.ok(south < 47.95 && north > 47.95 && west < 11.35 && east > 11.35);
  // 600 km of web-mercator map: about 400 km of real ground at 48° N.
  assert.ok(Math.abs((east - west) * 111.32 * Math.cos((47.95 * Math.PI) / 180) - 402) < 10);
});

test("the sky follows the radar while it covers the moment (ConditionData.sky)", () => {
  const at = (h, r) => skyNow(conditionData({ hours: [h] }, h, r));
  const rainy = { ...hour(0, 1.2, 61), cloudCoverPct: 90, temperatureC: 8 };
  // The model says rain, the radar is dry: the sky from the cloud cover alone.
  assert.equal(at(rainy, radar([0, 0, 0, 0, 0, 0, 0, 0, 0])), "cloudy");
  assert.equal(at({ ...rainy, cloudCoverPct: 50 }, radar([0, 0, 0, 0, 0, 0, 0, 0, 0])), "partlyCloudy");
  // The model is dry, the radar wet: rain, heavy rain from 10 mm/h, snow at 0 °C or below.
  const dry = { ...hour(0, 0, 2), cloudCoverPct: 50, temperatureC: 8 };
  assert.equal(at(dry, radar([2, 2, 0, 0, 0, 0, 0, 0, 0])), "rain");
  assert.equal(at(dry, radar([12, 2, 0, 0, 0, 0, 0, 0, 0])), "heavyRain");
  assert.equal(at({ ...dry, temperatureC: -1 }, radar([2, 2, 0, 0, 0, 0, 0, 0, 0])), "snow");
  // Both agree, or no radar: the model's sky.
  assert.equal(at(rainy, radar([2, 2, 0, 0, 0, 0, 0, 0, 0])), "rain");
  assert.equal(at(rainy), "rain");
  assert.equal(at(dry), "partlyCloudy");
});

test("the rain tile's radar symbol: plain, faint while read, struck through when missing (RadarMark)", () => {
  assert.match(radarTitleMark(), /class="radar-mark head"/);
  assert.match(radarTitleMark("loading"), /class="radar-mark head loading"/);
  assert.match(radarTitleMark("missing"), /class="radar-mark head missing"/);
  assert.equal(radarStatus(null), null);
  assert.equal(radarStatus({ lat: 47.95, lon: 11.35 }), null, "never asked");
});

test("the rain chart marks where the radar ends and pales the forecast after it, as the rain tile does", () => {
  const forecast = { hours: [hour(0), hour(1, 0.4, 61), hour(2), hour(3, 0.8, 61), hour(4)] };
  const d = conditionData(forecast, forecast.hours[0], radar([0.2, 0.4, 0, 0, 0, 0, 0, 0, 0]));
  const detail = conditionDetail("precipitation", d);
  assert.ok(Math.abs(detail.handover - d.x(now + 127.5 * MIN)) < 1e-9);
  assert.equal(detail.lines.find((l) => l.name === "Forecast").fade, 0.6);
  assert.equal(detail.lines.find((l) => l.name === "Radar").fade, undefined);
  // Without radar: no line, bars as usual.
  const plain = conditionDetail("precipitation", conditionData(forecast, forecast.hours[0]));
  assert.equal(plain.handover, null);
  assert.equal(plain.lines[0].fade, undefined);
});
