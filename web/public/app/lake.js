// The lake view and route planning, worked out from /lakes/{id}/view as in the
// app (LakeView.swift, Route.swift). Kept free of the page so Node can test it.

import { key, limitsFor, coldWaterKit, daylightAt, DAYLIGHT_REASONS, COLD, orderReasons } from "./logic.js";
import { lakeInterpolation, blendWind } from "./interpolate.js";

const RANK = { green: 0, amber: 1, red: 2 };
const LIGHTS = ["green", "amber", "red"];
const worse = (a, b) => (RANK[b] > RANK[a] ? b : a);

/** The fog light from a point's visibility, with the backend's limits (score.py): red under 500 m, amber up to 1000 m. */
export const fogLight = (visM) => (visM == null ? "green" : visM < 500 ? "red" : visM <= 1000 ? "amber" : "green");

/**
 * What besides waves, wind and visibility makes a forecast point amber or red, the strongest only: hail, a
 * thunderstorm or heavy rain from 4 mm an hour (LakeWind.extra, app #388). An older backend sends only the
 * combined light: when fog does not explain it, a thunderstorm did. Null otherwise.
 */
export function pointExtra(w) {
  if (!w) return null;
  if (w.hail === true) return { kind: "hail", light: "red" };
  if (w.storm && w.storm !== "green") return { kind: "thunderstorm", light: w.storm };
  if (w.rainMm != null && w.rainMm >= 4) return { kind: "rain", light: "amber", mm: w.rainMm };
  if (w.storm == null && w.other && RANK[w.other] > RANK[fogLight(w.visM)]) return { kind: "thunderstorm", light: w.other };
  return null;
}

/**
 * The values under a tapped spot (LakeView.probe, app #388): waves, wind and, when sent, visibility, each with
 * its light against the map boat's limits (lower in cold water), and the strongest other reason when amber or red.
 */
export function spotProbe(view, hour, i, limits, at = null) {
  const w = at ? windAt(view, hour, at, i) : cellWind(view, hour, i);
  const cold = view.waterC != null ? view.waterC < 10 : hour.lakeWide.reasons.some((r) => r.condition === "cold_water");
  const l = limitsFor(limits.boat, limits.custom, cold ? 0 : null);
  const waveM = i < hour.wavesMm.length ? hour.wavesMm[i] / 1000 : null;
  return {
    waves: { m: waveM, light: light(waveM, l.value("waveAmber"), l.value("waveRed")) },
    wind: { speedMs: w?.speedMs ?? null, gustMs: w?.gustMs ?? null,
      light: worse(light(w?.speedMs, l.value("windAmber"), l.value("windRed")), light(w?.gustMs, l.value("gustAmber"), l.value("gustRed"))) },
    visibility: w?.visM != null ? { m: w.visM, light: fogLight(w.visM) } : null,
    extra: pointExtra(w),
  };
}

/** The blending of each lake grid, worked out once (LakeInterpolation.of). */
const interpolations = new WeakMap();
function interpolation(view) {
  let found = interpolations.get(view.grid);
  if (!found) {
    found = lakeInterpolation(view.grid, view.points ?? [], cellCoordinate);
    interpolations.set(view.grid, found);
  }
  return found;
}

/** The wind at a water cell, blended from the forecast points around it (LakeView.cellWind, app #392). */
export function cellWind(view, hour, i) {
  const near = hour.wind[view.grid.cellPoint[i] ?? 0] ?? null;
  if (!view.points?.length) return near;
  const weights = interpolation(view).cellWeights[i];
  return weights ? blendWind(weights, hour.wind, near) : near;
}

/** The wind at any spot on the water, such as where it was tapped or a route passes (LakeView.wind(at:)). */
export function windAt(view, hour, at, i) {
  const near = hour.wind[view.grid.cellPoint[i] ?? 0] ?? null;
  if (!view.points?.length || !at) return near;
  return blendWind(interpolation(view).weightsAt(at), hour.wind, near);
}

/** Official warnings: a DWD lake (storm or strong-wind) or weather warning (LakeWide.warningNames). */
export const WARNING_REASONS = ["lake_warning", "lake_strong_wind", "weather_warning"];

/** The strictest official warning among the reasons; green without one (LakeWide.warningLight). */
function warningLight(lakeWide) {
  return (lakeWide?.reasons ?? []).filter((r) => WARNING_REASONS.includes(r.condition)).reduce((w, r) => worse(w, r.light), "green");
}

/**
 * The least light every square and part gets this hour (LakeWide.floor): the official warning's, as it holds for the
 * whole lake (owner, 7 Dec 2026). Sunset and cold water leave the squares their own colours; a red whole lake greys them.
 */
export function warningFloor(lakeWide) {
  return !lakeWide || lakeWide.light === "red" ? "green" : warningLight(lakeWide);
}

/** Part `z`'s own warning this hour, from its shore towns, when it has one (LakeHour.warning(ofZone:); decision 0130). */
export function zoneWarning(hour, z) {
  const w = hour.zoneWide?.[z];
  return w && w.light !== "green" ? w : null;
}

/**
 * The hour with every square and part raised to the official warnings that hold for it: the whole lake's and each
 * part's own (LakeHour.applyWarningFloor). Without `cellZone` the squares get the whole lake's only.
 */
function withWarningFloor(hour, cellZone = []) {
  const whole = warningFloor(hour.lakeWide);
  const least = hour.zones.map((_, z) => worse(whole, warningLight(hour.zoneWide?.[z])));
  if (least.every((l) => l === "green")) return hour;
  return {
    ...hour,
    lights: hour.lights.map((l, i) => worse(l, least[cellZone[i]] ?? whole)),
    zones: hour.zones.map((z, i) => ({ ...z, light: worse(z.light, least[i]) })),
  };
}

/** The view as the backend sends it, with each hour's lights as a list (one digit per cell). */
export function decodeView(raw) {
  return {
    ...raw,
    hours: raw.hours.map((hour) => withWarningFloor({
      ...hour,
      lights: [...hour.lights].map((c) => LIGHTS[Number(c)] ?? "green"),
      wind: hour.wind.map((w) => ({ ...w, other: w.other == null ? null : LIGHTS[Math.min(2, w.other)],
        storm: w.storm == null ? null : LIGHTS[Math.min(2, w.storm)] })),
    }, raw.grid?.cellZone)),
  };
}

/** The hour that is running at `at`, else the first one. */
export function hourIndex(view, at = new Date()) {
  let found = 0;
  view.hours.forEach((h, i) => {
    if (new Date(h.time) <= at) found = i;
  });
  return found;
}

/**
 * The hour to show once a newer lake view came in: the same time when the new one has it, else the hour
 * running at that time, else the first; with no time picked, the old place kept inside the new hours
 * (LakeView.hourIndex(keeping:)).
 */
export function hourIndexKeeping(time, times, index) {
  if (!times.length) return 0;
  if (time == null) return Math.min(Math.max(0, index), times.length - 1);
  const at = new Date(time).getTime();
  const same = times.findIndex((x) => new Date(x).getTime() === at);
  if (same >= 0) return same;
  return hourIndex({ hours: times.map((x) => ({ time: x })) }, new Date(at));
}

/**
 * The whole-lake light as it stands at `t` (ms), inside its hour (LakeWide.at). The backend gives each hour
 * the strictest daylight of its minutes, so the hour of sunrise said "sun down" until it was over; "now" goes
 * by this minute, as on the club page: green, "sunset_soon" in the last hour before sunset, red with the sun
 * down. Other whole-lake reasons (warnings, cold water) stay.
 */
export function lakeWideAt(lakeWide, t, days) {
  if (!lakeWide || !days?.length || !(lakeWide.reasons ?? []).some((r) => DAYLIGHT_REASONS.includes(r.condition))) return lakeWide;
  const reasons = lakeWide.reasons.filter((r) => !DAYLIGHT_REASONS.includes(r.condition));
  const now = daylightAt(t, days);
  if (now === "red") reasons.push({ condition: "daylight", light: "red" });
  if (now === "amber") reasons.push({ condition: "sunset_soon", light: "amber" });
  return { ...lakeWide, reasons: orderReasons(reasons), light: reasons.reduce((worst, r) => (RANK[r.light] > RANK[worst] ? r.light : worst), "green") };
}

/** The view with its current hour's whole-lake light for this minute (LakeViewStore.view): only an hour already begun. */
export function withDaylightNow(view, days, now = new Date()) {
  if (!days?.length || !view.hours?.length) return view;
  const i = hourIndex(view, now);
  if (new Date(view.hours[i].time) > now) return view;
  const hours = [...view.hours];
  hours[i] = { ...hours[i], lakeWide: lakeWideAt(hours[i].lakeWide, now.getTime(), days) };
  return { ...view, hours };
}

/** Older than a club forecast may be: green turns grey. */
/** As LakeView.isStale in the app: the file older than 3 hours, or its weather older than 15. */
export const viewStale = (view, now = new Date()) => now - new Date(view.generatedAt) > 3 * 3600 * 1000
  || (!!view.weatherAt && now - new Date(view.weatherAt) > 15 * 3600 * 1000);

function light(value, amber, red) {
  if (value == null) return "green";
  return value > red ? "red" : value >= amber ? "amber" : "green";
}

/**
 * The lake coloured for a boat's wind, gust and wave limits (LakeView.applying);
 * unchanged with the backend's own, or when the backend sends no fog per point.
 */
export function applyLakeLimits(view, limits, standard) {
  if (standard || !view.hours.every((h) => h.wind.every((w) => w.other != null))) return view;
  const { grid } = view;
  return {
    ...view,
    hours: view.hours.map((hour) => {
      // In cold water the app's wind limits drop, as on the backend.
      const cold = view.waterC != null ? view.waterC < 10 : hour.lakeWide.reasons.some((r) => r.condition === "cold_water");
      const forBoat = limitsFor(limits.boat, limits.custom, cold ? 0 : null);
      const reasons = orderReasons(hour.lakeWide.reasons
        .map((r) => (r.condition === "lake_strong_wind" ? { ...r, light: forBoat.strongWindLight } : r))
        .filter((r) => r.condition !== "single_cold" || forBoat.maybeSingle));
      const zoneLights = hour.zones.map(() => "green");
      const lights = hour.lights.map((_, i) => {
        const wind = cellWind(view, hour, i);
        let l = wind?.other ?? "green";
        l = worse(l, light(wind?.speedMs, forBoat.value("windAmber"), forBoat.value("windRed")));
        l = worse(l, light(wind?.gustMs, forBoat.value("gustAmber"), forBoat.value("gustRed")));
        l = worse(l, light(hour.wavesMm[i] / 1000, forBoat.value("waveAmber"), forBoat.value("waveRed")));
        const z = grid.cellZone[i] ?? 0;
        if (z < zoneLights.length) zoneLights[z] = worse(zoneLights[z], l);
        return l;
      });
      return withWarningFloor({
        ...hour,
        lakeWide: { light: reasons.reduce((w, r) => worse(w, r.light), "green"), reasons },
        lights,
        zones: hour.zones.map((z, i) => ({ ...z, light: zoneLights[i] })),
      }, grid.cellZone);
    }),
  };
}

/** The stripes the maps draw over the water: red while the whole lake is red, amber for an amber lake-wide reason other than cold water. */
export function stripes(lakeWide) {
  if (lakeWide.light === "red") return "red";
  const cold = ["cold_water", "cool_water", "single_cold", "freezing_water"];
  return lakeWide.reasons.some((r) => r.light === "amber" && !cold.includes(r.condition)) ? "amber" : null;
}

/**
 * Whether the whole-lake stripes run from top left to bottom right instead of
 * bottom left to top right, so they cross the lake's long side
 * (LakeView.stripesFall). A long lake lying along the usual diagonal, like a
 * regatta course, gets the other one; round lakes keep the usual one.
 */
export function stripesFall(outline) {
  const first = outline?.[0]?.[0];
  if (!first || first.length < 2) return false;
  const squeeze = Math.cos((first[1] * Math.PI) / 180);
  // The shore's spread, each stretch weighted by its length, in degrees of latitude.
  let sum = 0, sx = 0, sy = 0, sxx = 0, syy = 0, sxy = 0;
  for (const ring of outline) {
    if (ring.length < 2) continue;
    ring.forEach((a, i) => {
      const b = ring[(i + 1) % ring.length];
      if (a.length < 2 || b.length < 2) return;
      const ax = a[0] * squeeze, ay = a[1], bx = b[0] * squeeze, by = b[1];
      const w = Math.hypot(bx - ax, by - ay), x = (ax + bx) / 2, y = (ay + by) / 2;
      sum += w; sx += w * x; sy += w * y;
      sxx += w * x * x; syy += w * y * y; sxy += w * x * y;
    });
  }
  if (!(sum > 0)) return false;
  const mx = sx / sum, my = sy / sum;
  const vxx = sxx / sum - mx * mx, vyy = syy / sum - my * my, vxy = sxy / sum - mx * my;
  const half = (vxx + vyy) / 2, spread = Math.sqrt(((vxx - vyy) / 2) ** 2 + vxy * vxy);
  if (!(half + spread > 1.5 * Math.max(half - spread, 0))) return false;
  // The long side's angle, north up, and how far it lies from the usual stripes at 45°;
  // a lake lying north-south or east-west keeps the usual ones.
  const along = Math.atan2(2 * vxy, vxx - vyy) / 2;
  const off = along - Math.PI / 4;
  return Math.abs(off - Math.PI * Math.round(off / Math.PI)) < Math.PI / 4 - 0.05;
}

/** The shore on the maps while the water is cold: "cool" from the life-jacket limit down, "cold" below 10 °C. */
export function coldShore(waterC, limits) {
  const kit = coldWaterKit(waterC, limits);
  return kit ? (kit === "lifeJacket" ? "cool" : "cold") : null;
}

/** Share of the water that is green, amber and red; a lake-wide red closes the whole lake. */
export function shares(hour) {
  if (hour.lakeWide.light === "red") return { red: 1 };
  const out = {};
  for (const l of hour.lights) out[l] = (out[l] ?? 0) + 1;
  for (const l of Object.keys(out)) out[l] /= Math.max(hour.lights.length, 1);
  return out;
}

export const ZONE_TITLES = {
  north: key("North"), northeast: key("Northeast"), east: key("East"), southeast: key("Southeast"), south: key("South"),
  southwest: key("Southwest"), west: key("West"), northwest: key("Northwest"), middle: key("Middle"),
};
export const ZONE_PHRASES = {
  north: key("in the north"), northeast: key("in the northeast"), east: key("in the east"), southeast: key("in the southeast"),
  south: key("in the south"), southwest: key("in the southwest"), west: key("in the west"), northwest: key("in the northwest"),
  middle: key("in the middle"),
};
export const zoneTitle = (name, water = "lake") => ZONE_TITLES[name] ?? (water === "lake" ? key("Whole lake") : key("Whole stretch"));

/** "lake", "river" or "canal": a river section is a club's stretch of its river or canal (WaterKind). */
export const waterKind = (view) => (view?.kind !== "river" ? "lake" : view.section?.waterway === "canal" ? "canal" : "river");

/** The view's names by water (WaterKind.viewTitle, opensHint, aboutTitle). */
export const WATER_TEXTS = {
  lake: { view: key("Lake view"), opens: key("Opens the lake view"), about: key("About the lake view") },
  river: { view: key("River view"), opens: key("Opens the river view"), about: key("About the river view") },
  canal: { view: key("Canal view"), opens: key("Opens the canal view"), about: key("About the canal view") },
};

/** Where a river section ends, for the map's pins: [English text, ...arguments] (SectionEnd.title). */
export function sectionEndTitle(end) {
  const [first, ...rest] = (end.what ?? "").split(" ");
  const name = rest.length ? ` ${rest.join(" ")}` : "";
  switch (end.end) {
    case "weir/lock":
      return [{ lock: key("Lock"), lock_gate: key("Lock"), dam: key("Dam"), waterfall: key("Waterfall") }[first] ?? key("Weir"), name];
    case "river": return [key("%@ joins"), end.what.replace(" joins", "").replace(" branches off", "")];
    case "mouth": return [key("River mouth")];
    case "harbour": return [key("Harbour")];
    case "km sign": return [key("River km %@"), end.what.replace("river km ", "")];
    default: return [key("End of the stretch")];
  }
}

/** A river opens on the 10 km around the page's club, not on its whole stretch (LakeOverlay.openRect). */
export function openBounds(view, club) {
  const e = gridEdges(view.grid);
  if (!view.section || !club?.launchPoint) return e;
  const { lat, lon } = club.launchPoint;
  const dLat = 5000 / 111320;
  const dLon = 5000 / (111320 * Math.cos((lat * Math.PI) / 180));
  const box = { south: Math.max(e.south, lat - dLat), north: Math.min(e.north, lat + dLat), west: Math.max(e.west, lon - dLon), east: Math.min(e.east, lon + dLon) };
  return box.south < box.north && box.west < box.east ? box : e;
}
export const zonePhrase = (name) => ZONE_PHRASES[name] ?? key("on the whole lake");

/**
 * One line for the hour (LakeView.headline): [English text, ...arguments], such
 * as ["Calmest %@, roughest %@", "in the south", "in the north"].
 */
export function headline(view, hour, limits = null) {
  const lake = waterKind(view) === "lake";
  const all = {
    green: lake ? key("Good to row on the whole lake") : key("Good to row on the whole stretch"),
    amber: lake ? key("Row with care on the whole lake") : key("Row with care on the whole stretch"),
    red: lake ? key("Stay ashore on the whole lake") : key("Stay ashore on the whole stretch"),
  };
  if (hour.lakeWide.light === "red") {
    // Every part red from its own wind or waves too: named first, the official warning follows as an
    // addition (LakeView.redHeadline, decision 0136).
    const own = limits ? ownRedCause(view, hour, limits) : null;
    if (own === "wind") return [lake ? key("Too much wind on the whole lake: stay ashore") : key("Too much wind on the whole stretch: stay ashore")];
    if (own === "waves") return [lake ? key("Waves too high on the whole lake: stay ashore") : key("Waves too high on the whole stretch: stay ashore")];
    return [all.red];
  }
  const ranked = view.zones.map((z, i) => [z, hour.zones[i]]).filter(([, z]) => z)
    .sort((a, b) => RANK[a[1].light] - RANK[b[1].light] || a[1].maxWaveM - b[1].maxWaveM);
  if (!ranked.length) return [""];
  const best = ranked[0];
  const worst = ranked[ranked.length - 1];
  if (best[1].light === worst[1].light || view.zones.length < 2) {
    // Every part as bad, but only near the shore or only out on open water: say so, as the map shows the rest
    // better (owner, 12 Nov 2026).
    const whole = limits && worst[1].light !== "green" ? zoneNotes(view, hour, limits).at(-1) : null;
    if (whole && whole.light === worst[1].light && whole.cause && whole.place && whole.place !== "parts") {
      const red = worst[1].light === "red";
      if (whole.place === "shore") return [red ? key("%@ near the shore: stay ashore") : key("%@ near the shore: row with care"), whole.cause];
      return [red ? key("%@ on open water: stay ashore") : key("%@ on open water: row with care"), whole.cause];
    }
    return [all[worst[1].light]];
  }
  // "Roughest" only when wind or waves make the worst part worse; fog or a thunderstorm is named instead (app
  // LakeView.calmCause; owner's MRC 1880 shot, 7 Dec 2026: "roughest in the north" with fog there and 1-2 cm waves).
  const cause = limits ? calmCause(view, hour, view.zones.indexOf(worst[0]), worst[1].light, limits) : null;
  if (cause) return [best[1].light === "green" ? key("%@ %@, good to row elsewhere") : key("%@ %@, row with care elsewhere"), cause, zonePhrase(worst[0])];
  return [key("Calmest %@, roughest %@"), zonePhrase(best[0]), zonePhrase(worst[0])];
}

/**
 * What makes a part `lit` when its wind and waves don't: its own official warning (as `{ reason }`), "Fog", or the
 * strongest other reason; null when wind or waves do.
 */
function calmCause(view, hour, zone, lit, limits) {
  if (lit === "green" || zone < 0) return null;
  const r = zoneValues(view, hour, zone, limits);
  if (!r || RANK[worse(r.waves.light, r.wind.light)] >= RANK[lit]) return null;
  // The part's own official warning (decision 0130): the page names it with its reason label.
  const warning = zoneWarning(hour, zone);
  if (warning?.light === lit && warning.reasons[0]) return { reason: warning.reasons[0] };
  if (r.visibility?.light === lit) return key("Fog");
  if (r.extra?.light === lit) return EXTRA_NAMES[r.extra.kind];
  return null;
}

/** Under a red whole lake: "wind" (else "waves") when it alone makes every part red; null otherwise (LakeView.ownRedCause). */
export function ownRedCause(view, hour, limits) {
  if (hour.lakeWide.light !== "red" || !view.zones.length) return null;
  const readings = view.zones.map((_, i) => zoneValues(view, hour, i, limits));
  if (readings.some((r) => !r)) return null;
  if (readings.every((r) => r.wind.light === "red")) return "wind";
  if (readings.every((r) => r.waves.light === "red")) return "waves";
  return null;
}

/** Weakest and strongest mean wind over the lake, the strongest gust and the mean direction. */
export function windSummary(hour) {
  const speeds = hour.wind.map((w) => w.speedMs).filter((v) => v != null);
  if (!speeds.length) return null;
  let x = 0;
  let y = 0;
  for (const w of hour.wind) {
    if (w.fromDeg == null || w.speedMs == null) continue;
    const r = (w.fromDeg * Math.PI) / 180;
    x += Math.sin(r) * w.speedMs;
    y += Math.cos(r) * w.speedMs;
  }
  const gusts = hour.wind.map((w) => w.gustMs).filter((v) => v != null);
  return {
    min: Math.min(...speeds), max: Math.max(...speeds), gust: gusts.length ? Math.max(...gusts) : Math.max(...speeds),
    fromDeg: x || y ? ((Math.atan2(x, y) * 180) / Math.PI + 360) % 360 : null,
  };
}

export const maxWave = (hour) => (hour.wavesMm.length ? Math.max(...hour.wavesMm) / 1000 : null);

// ---- The grid -------------------------------------------------------------------

export function gridEdges(grid) {
  return {
    north: grid.south + (grid.rows - 1) * grid.dLat + grid.dLat / 2,
    south: grid.south - grid.dLat / 2,
    west: grid.west - grid.dLon / 2,
    east: grid.west + (grid.cols - 1) * grid.dLon + grid.dLon / 2,
  };
}

/** The coordinate of a water cell's centre. */
export function cellCoordinate(grid, i) {
  const flat = grid.cells[i];
  return { lat: grid.south + Math.floor(flat / grid.cols) * grid.dLat, lon: grid.west + (flat % grid.cols) * grid.dLon };
}

const cellIndex = new WeakMap();
function byFlat(grid) {
  let map = cellIndex.get(grid);
  if (!map) {
    map = new Map(grid.cells.map((flat, i) => [flat, i]));
    cellIndex.set(grid, map);
  }
  return map;
}

/** The water cell at a coordinate, or null on land. */
export function cellAt(grid, { lat, lon }) {
  const col = Math.round((lon - grid.west) / grid.dLon);
  const row = Math.round((lat - grid.south) / grid.dLat);
  if (col < 0 || col >= grid.cols || row < 0 || row >= grid.rows) return null;
  return byFlat(grid).get(row * grid.cols + col) ?? null;
}

/** The water cell at the point, or the nearest one for a point on the shore. */
export function nearestCell(grid, c) {
  const found = cellAt(grid, c);
  if (found != null) return found;
  const k = Math.cos((c.lat * Math.PI) / 180);
  let best = 0;
  let bestD = Infinity;
  for (let i = 0; i < grid.cells.length; i++) {
    const p = cellCoordinate(grid, i);
    const d = ((p.lon - c.lon) * k) ** 2 + (p.lat - c.lat) ** 2;
    if (d < bestD) [best, bestD] = [i, d];
  }
  return best;
}

// ---- Colours (LakeRaster) -----------------------------------------------------------

export const RGB = { green: [52, 199, 89], amber: [255, 149, 0], red: [255, 59, 48] };
const CALM = [120, 205, 255];
const YELLOW = [255, 204, 0];
const PURPLE = [175, 82, 222];

/** When the whole lake is red the squares stay readable but faded to grey. */
export function greyed([r, g, b]) {
  const grey = 0.3 * r + 0.59 * g + 0.11 * b;
  return [grey + (r - grey) * 0.25, grey + (g - grey) * 0.25, grey + (b - grey) * 0.25];
}

/** Calm blue, yellow at the amber limit, red at the red limit, purple beyond. */
export function ramp(value, amber, red) {
  const stops = [[0, CALM], [amber, YELLOW], [red, RGB.red], [red * 1.6, PURPLE]];
  if (!(value > 0)) return CALM;
  for (let i = 1; i < stops.length; i++) {
    if (value <= stops[i][0]) {
      const [a, ca] = stops[i - 1];
      const [b, cb] = stops[i];
      const t = (value - a) / (b - a);
      return ca.map((v, j) => v + (cb[j] - v) * t);
    }
  }
  return PURPLE;
}

/** Each cell's colour for a layer ("light", "waves" or "wind"). */
/**
 * Visibility on the waves' and wind's ramp, by how foggy it is (LakeRaster.visibilityColor): calm blue from
 * 20 km, yellow at 1 km (fog: row with care), red at 500 m (fog: stay ashore), purple below about 50 m.
 */
export const fogginess = (m) => Math.max(0, Math.log10(20000 / Math.max(m, 1)));
export function visibilityColour(m) {
  return ramp(m == null ? 0 : fogginess(m), fogginess(1000), fogginess(500));
}

/** Whether a lake view has visibility per point, for its visibility layer (LakeLayer.available). */
export const hasVisibility = (view) => view.hours.some((hr) => hr.wind?.some((w) => w.visM != null));

export function cellColours(view, hour, layer, limits) {
  const { grid } = view;
  return grid.cells.map((_, i) => {
    if (layer === "waves") return ramp(hour.wavesMm[i] / 1000, limits.value("waveAmber"), limits.value("waveRed"));
    if (layer === "wind") return ramp(cellWind(view, hour, i)?.speedMs ?? 0, limits.value("windAmber"), limits.value("windRed"));
    if (layer === "visibility") return visibilityColour(cellWind(view, hour, i)?.visM);
    const c = RGB[hour.lights[i]] ?? RGB.green;
    return hour.lakeWide.light === "red" ? greyed(c) : c;
  });
}

/** Pixels per cell side for the fine rowing light, and the most pixels along the longer side (LakeRaster.maxFine). */
export const MAX_FINE = 8;
export const MAX_FINE_SIDE = 1600;

/**
 * The rowing light finer than the cells (LakeRaster.fineLight, owner's pick B, 12 Nov 2026): wind, gusts,
 * waves, visibility (in log space) and rain are blended between the cell centres and judged per pixel against
 * the boat's limits (lower in cold water), fog red under 500 m and amber to 1 km, heavy rain amber from 4 mm,
 * so the colour edges follow the blended values. Thunderstorms and hail stay per cell, and a cell the backend
 * made stricter for another reason keeps that. Null when the backend sends no light per point (older backends).
 * Returns RGBA pixels north up, `scale` pixels per cell side.
 */
export function fineLight(view, hour, limits) {
  const { cols: w, rows: h, cells } = view.grid;
  if (!(w > 0 && h > 0) || !cells.length || !hour.wind.every((x) => x.other != null)) return null;
  const cold = view.waterC != null ? view.waterC < COLD.waterC : hour.lakeWide.reasons.some((r) => r.condition === "cold_water");
  const forBoat = limitsFor(limits.boat, limits.custom, cold ? 0 : null);
  const lim = ["windAmber", "windRed", "gustAmber", "gustRed", "waveAmber", "waveRed"].map((name) => forBoat.value(name));
  // The same picture again (the club page draws its lake card up to five times as it fills in):
  // the last one, when everything it is made of is the same.
  // The grid and its points by identity, as for the blending (interpolation); the hour by its contents.
  const key = JSON.stringify([lim, hour.lakeWide.light, hour.lights, hour.wavesMm, hour.wind]);
  const last = lastFine;
  if (last && last.grid === view.grid && last.points === view.points && last.key === key) return last.result;
  const result = fineLightPixels(view, hour, lim);
  lastFine = { grid: view.grid, points: view.points, key, result };
  return result;
}

/** The last fine rowing light worked out, and what it was made of; one only, as a picture can be a few MB. */
let lastFine = null;

function fineLightPixels(view, hour, lim) {
  const { cols: w, rows: h, cells } = view.grid;
  const k = Math.max(2, Math.min(MAX_FINE, Math.floor(MAX_FINE_SIDE / Math.max(w, h))));
  const F = 5;
  const judged = (f) => {
    let l = worse(worse(light(nanNull(f[0]), lim[0], lim[1]), light(nanNull(f[1]), lim[2], lim[3])), light(nanNull(f[2]), lim[4], lim[5]));
    if (!Number.isNaN(f[3])) l = worse(l, fogLight(Math.exp(f[3])));
    if (!Number.isNaN(f[4]) && f[4] >= 4) l = worse(l, "amber");
    return l;
  };
  const n = w * h;
  const values = Array.from({ length: n }, () => new Float64Array(F).fill(NaN));
  const least = new Array(n).fill("green");
  const known = new Uint8Array(n);
  cells.forEach((flat, i) => {
    if (i >= hour.lights.length) return;
    const p = (h - 1 - Math.floor(flat / w)) * w + (flat % w);
    const wind = cellWind(view, hour, i);
    const f = values[p];
    f[0] = wind?.speedMs ?? NaN;
    f[1] = wind?.gustMs ?? NaN;
    f[2] = i < hour.wavesMm.length && hour.wavesMm[i] != null ? hour.wavesMm[i] / 1000 : NaN;
    let stays = "green";
    if (wind && wind.storm != null) {
      // Newer backends say what the combined light is made of.
      f[3] = wind.visM != null ? Math.log(Math.max(wind.visM, 1)) : NaN;
      f[4] = wind.rainMm ?? NaN;
      stays = worse(wind.storm ?? "green", wind.hail === true ? "red" : "green");
    } else {
      stays = wind?.other ?? "green"; // only the combined light: it stays per cell
    }
    // Waves come in whole millimetres: a cell at "250 mm" may be 250.4 mm and red over a 0.25 m limit.
    // Judged with the waves up to half a millimetre higher, so such a cell isn't kept as one hard
    // square (owner's zoomed-in lake map, 12 Nov 2026; LakeRaster.fineLight).
    const upper = Float64Array.from(f);
    if (!Number.isNaN(upper[2])) upper[2] += 0.0005;
    const own = worse(worse(judged(f), judged(upper)), stays);
    // The backend's light is stricter than these explain: keep it for the cell.
    least[p] = worse(stays, RANK[hour.lights[i]] > RANK[own] ? hour.lights[i] : "green");
    known[p] = 1;
  });
  // Spread two cells onto the land, so the blending does not fade at the shore; the shore line clips it again.
  for (let pass = 0; pass < 2; pass++) {
    const filled = known.slice();
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        if (filled[y * w + x]) continue;
        const sum = new Float64Array(F);
        const count = new Float64Array(F);
        let stays = "green";
        let any = false;
        for (const [dx, dy] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
          const nx = x + dx;
          const ny = y + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h || !filled[ny * w + nx]) continue;
          const j = ny * w + nx;
          any = true;
          stays = worse(stays, least[j]);
          for (let f = 0; f < F; f++) if (!Number.isNaN(values[j][f])) { sum[f] += values[j][f]; count[f]++; }
        }
        if (!any) continue;
        const j = y * w + x;
        for (let f = 0; f < F; f++) values[j][f] = count[f] > 0 ? sum[f] / count[f] : NaN;
        least[j] = stays;
        known[j] = 1;
      }
    }
  }
  const fw = w * k;
  const fh = h * k;
  const data = new Uint8ClampedArray(fw * fh * 4);
  const wholeRed = hour.lakeWide.light === "red";
  const colour = Object.fromEntries(LIGHTS.map((l) => [l, wholeRed ? greyed(RGB[l]) : RGB[l]]));
  const sum = new Float64Array(F);
  const weights = new Float64Array(F);
  const blended = new Float64Array(F);
  for (let fy = 0; fy < fh; fy++) {
    const v = (fy + 0.5) / k - 0.5;
    const y0 = Math.floor(v);
    const ty = v - y0;
    const cy = Math.floor(fy / k);
    for (let fx = 0; fx < fw; fx++) {
      const cx = Math.floor(fx / k);
      if (!known[cy * w + cx]) continue;
      const u = (fx + 0.5) / k - 0.5;
      const x0 = Math.floor(u);
      const tx = u - x0;
      // Bilinear between the four cell centres around the pixel, over the known ones.
      sum.fill(0);
      weights.fill(0);
      for (let corner = 0; corner < 4; corner++) {
        const dx = corner & 1;
        const dy = corner >> 1;
        const weight = (dx === 0 ? 1 - tx : tx) * (dy === 0 ? 1 - ty : ty);
        const x = x0 + dx;
        const y = y0 + dy;
        if (!(weight > 0) || x < 0 || x >= w || y < 0 || y >= h || !known[y * w + x]) continue;
        const cell = values[y * w + x];
        for (let f = 0; f < F; f++) if (!Number.isNaN(cell[f])) { sum[f] += cell[f] * weight; weights[f] += weight; }
      }
      // Rounded to a billionth: four cells of exactly 15 cm blend to 0.15 m, but the sums came out as
      // 0.1499999… at one pixel per cell, a green dot under a 0.15 m limit (owner's lake map, 26 Nov 2026).
      for (let f = 0; f < F; f++) blended[f] = weights[f] > 0 ? Math.round((sum[f] / weights[f]) * 1e9) / 1e9 : NaN;
      const c = colour[worse(least[cy * w + cx], judged(blended))];
      const j = (fy * fw + fx) * 4;
      data[j] = c[0];
      data[j + 1] = c[1];
      data[j + 2] = c[2];
      data[j + 3] = 255;
    }
  }
  return { width: fw, height: fh, data, scale: k };
}

const nanNull = (v) => (Number.isNaN(v) ? null : v);

/**
 * The cells as RGBA pixels, one per cell, north up, with the colours spread
 * two cells onto the land so the smoothing does not fade the water at the shore.
 */
export function rasterPixels(view, colours) {
  const { cols: w, rows: h, cells } = view.grid;
  const px = new Uint8ClampedArray(w * h * 4);
  const water = new Uint8Array(w * h);
  cells.forEach((flat, i) => {
    const p = (h - 1 - Math.floor(flat / w)) * w + (flat % w);
    water[p] = 1;
    px.set([colours[i][0], colours[i][1], colours[i][2], 255], p * 4);
  });
  for (let pass = 0; pass < 2; pass++) {
    const filled = water.slice();
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        if (filled[y * w + x]) continue;
        let r = 0;
        let g = 0;
        let b = 0;
        let n = 0;
        for (const [dx, dy] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
          const nx = x + dx;
          const ny = y + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h || !filled[ny * w + nx]) continue;
          const j = (ny * w + nx) * 4;
          r += px[j];
          g += px[j + 1];
          b += px[j + 2];
          n++;
        }
        if (!n) continue;
        px.set([r / n, g / n, b / n, 255], (y * w + x) * 4);
        water[y * w + x] = 1;
      }
    }
  }
  return { width: w, height: h, data: px };
}

// ---- Routes (Route.swift) ------------------------------------------------------------

/** Metres between two coordinates. */
export function distanceM(a, b) {
  const r = 6371000;
  const p1 = (a.lat * Math.PI) / 180;
  const p2 = (b.lat * Math.PI) / 180;
  const dp = p2 - p1;
  const dl = ((b.lon - a.lon) * Math.PI) / 180;
  const x = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * r * Math.asin(Math.sqrt(x));
}

/** Compass heading from a to b, degrees from north, clockwise. */
export function heading(a, b) {
  const dx = (b.lon - a.lon) * Math.cos((a.lat * Math.PI) / 180);
  const dy = b.lat - a.lat;
  return ((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 360;
}

const lerp = (a, b, t) => ({ lat: a.lat + (b.lat - a.lat) * t, lon: a.lon + (b.lon - a.lon) * t });

/** How the wind (or the waves it makes) meets the boat: "head", "tail" or "cross". */
export function windRelation(headingDeg, windFromDeg) {
  const off = Math.abs((((windFromDeg - headingDeg + 540) % 360) + 360) % 360 - 180);
  return off < 45 ? "head" : off > 135 ? "tail" : "cross";
}
export const RELATION_WIND = { head: key("headwind"), tail: key("tailwind"), cross: key("crosswind") };
export const RELATION_WAVES = { head: key("head sea"), tail: key("following sea"), cross: key("waves from the side") };

/** Changes to a route's turning points; the first is the launch point and stays (RouteEdit). */
export const RouteEdit = {
  closeDistanceM: 50,
  isLoop(points) {
    return points.length >= 3 && distanceM(points[0], points[points.length - 1]) < 1;
  },
  /** Adds a point; one near the start, after at least two turning points, closes the loop. */
  add(point, points) {
    if (RouteEdit.isLoop(points)) return points;
    if (points.length >= 3 && distanceM(point, points[0]) <= RouteEdit.closeDistanceM) return [...points, points[0]];
    return [...points, point];
  },
  close(points) {
    return points.length >= 3 && !RouteEdit.isLoop(points) ? [...points, points[0]] : points;
  },
  /** Opens a loop again: the route ends at its last turning point. */
  open(points) {
    return RouteEdit.isLoop(points) ? points.slice(0, -1) : points;
  },
  /** Removes a turning point; a loop left with one turning point opens again. */
  remove(index, points) {
    if (index <= 0 || index >= points.length) return points;
    const loop = RouteEdit.isLoop(points);
    const out = points.filter((_, i) => i !== index);
    if (loop && out.length < 4) out.pop();
    return out;
  },
  insert(point, index, points) {
    if (index <= 0 || index >= points.length) return points;
    return [...points.slice(0, index), point, ...points.slice(index)];
  },
  move(index, point, points) {
    if (index <= 0 || index >= points.length) return points;
    return points.map((p, i) => (i === index ? point : p));
  },
};

/** The whole outing in metres, back to the start when rowed out and back. */
export function routeLength(points, outAndBack) {
  let m = 0;
  for (let i = 1; i < points.length; i++) m += distanceM(points[i - 1], points[i]);
  return outAndBack ? m * 2 : m;
}

export const STEP_M = 150;
/** Slowest speed over ground counted where the current is about as fast as the boat (RoutePlanner.minGroundMs). */
export const MIN_GROUND_MS = 0.2;
/** The river line farther than this from a point of the route says nothing about its current (RoutePlanner.flowNearM). */
const FLOW_NEAR_M = 300;

/** The river line (pointing downstream, [lon, lat] points) as pieces from one point to the next. */
function flowPieces(flow) {
  return (flow ?? []).flatMap((line) => {
    const points = line.filter((x) => x.length >= 2).map(([lon, lat]) => ({ lat, lon }));
    return points.slice(1).map((b, i) => [points[i], b]);
  });
}

/** The cosine between the route's heading and the river's flow at the nearest piece of the river line; 0 away from it. */
export function withCurrent(c, headingDeg, pieces) {
  let nearest = null;
  for (const piece of pieces) {
    const d = distanceM(c, lerp(piece[0], piece[1], 0.5));
    if (!nearest || d < nearest.d) nearest = { piece, d };
  }
  if (!nearest || nearest.d >= FLOW_NEAR_M + distanceM(nearest.piece[0], nearest.piece[1]) / 2) return 0;
  return Math.cos(((headingDeg - heading(nearest.piece[0], nearest.piece[1])) * Math.PI) / 180);
}

/** The route's geometry, worked out once; plans for other start times reuse it (RoutePlanner). */
export function routePlanner(view, waypoints, outAndBack) {
  if (waypoints.length < 2 || !view.grid.cells.length) return null;
  const path = outAndBack ? [...waypoints, ...waypoints.slice(0, -1).reverse()] : waypoints;
  const points = [];
  const pieces = [];
  let travelled = 0;
  const flow = flowPieces(view.section?.flow);
  for (let s = 1; s < path.length; s++) {
    const a = path[s - 1];
    const b = path[s];
    const length = distanceM(a, b);
    if (length <= 1) continue;
    const hd = heading(a, b);
    const steps = Math.max(1, Math.ceil(length / STEP_M));
    for (let k = 0; k < steps; k++) {
      const mid = lerp(a, b, (k + 0.5) / steps);
      points.push({
        coordinate: mid, distanceM: travelled + (length * (k + 0.5)) / steps, cell: nearestCell(view.grid, mid), headingDeg: hd,
        // The length this point stands for, and how much of the current runs along it: 1 downstream, -1 upstream.
        stepM: length / steps, withCurrent: withCurrent(mid, hd, flow),
      });
      pieces.push([lerp(a, b, k / steps), lerp(a, b, (k + 1) / steps)]);
    }
    travelled += length;
  }
  if (!points.length) return null;
  return { view, path, points, pieces, distanceM: travelled };
}

/**
 * What the route meets when started at `start` at a pace in seconds per 500 m (RoutePlanner.plan).
 * On rivers `currentMs` (the club's gauge, mid-river) speeds the boat up downstream and slows it
 * down upstream: over ground, still-water speed ± current.
 */
export function planRoute(planner, start, paceSeconds, currentMs = null) {
  const speed = 500 / Math.max(paceSeconds, 60);
  const { view } = planner;
  const current = view.section ? currentMs ?? 0 : 0;
  const hours = view.hours;
  const last = new Date(hours[hours.length - 1].time).getTime();
  let beyond = false;
  let noHeadway = false;
  let elapsed = 0;
  const stops = planner.points.map((p) => {
    let ground = speed + current * p.withCurrent;
    if (ground < MIN_GROUND_MS) {
      noHeadway = true;
      ground = MIN_GROUND_MS;
    }
    const time = new Date(start.getTime() + (elapsed + p.stepM / 2 / ground) * 1000);
    elapsed += p.stepM / ground;
    let h = 0;
    hours.forEach((x, i) => {
      if (new Date(x.time) <= time) h = i;
    });
    if (time.getTime() >= last + 3600 * 1000) beyond = true;
    const hour = hours[h];
    const wind = windAt(view, hour, p.coordinate, p.cell);
    return {
      coordinate: p.coordinate, distanceM: p.distanceM, time, cell: p.cell,
      light: worse(hour.lights[p.cell], hour.lakeWide.light), waveM: hour.wavesMm[p.cell] / 1000,
      windMs: wind?.speedMs ?? null, gustMs: wind?.gustMs ?? null,
      relation: wind?.fromDeg == null ? null : windRelation(p.headingDeg, wind.fromDeg),
    };
  });
  const end = new Date(start.getTime() + elapsed * 1000);
  const worst = stops.reduce((w, s) => worse(w, s.light), "green");
  const maxWaveM = Math.max(0, ...stops.map((s) => s.waveM));
  return { start, end, distanceM: planner.distanceM, stops, segments: segments(stops, planner.pieces), beyondForecast: beyond, worstLight: worst, maxWaveM,
    currentMs: view.section ? currentMs : null, noHeadway };
}

function segments(stops, pieces) {
  const out = [];
  let current = [];
  let l = null;
  stops.forEach((stop, i) => {
    if (stop.light !== l && l && current.length) {
      out.push({ points: current, light: l });
      current = [current[current.length - 1]];
    }
    if (!current.length) current = [pieces[i][0]];
    current.push(pieces[i][1]);
    l = stop.light;
  });
  if (l && current.length > 1) out.push({ points: current, light: l });
  return out;
}

/** The stop with the worst light and, among those, the highest waves. */
export function roughest(plan) {
  return plan.stops.reduce((best, s) => (!best || RANK[s.light] > RANK[best.light] || (s.light === best.light && s.waveM > best.waveM) ? s : best), null);
}

/** The start within the forecast that meets the best conditions: best worst light, lowest waves, earliest. */
export function bestStart(planner, paceSeconds, from = new Date(), currentMs = null) {
  let best = null;
  for (const hour of planner.view.hours) {
    const t = new Date(hour.time);
    if (t.getTime() + 3600 * 1000 <= from.getTime()) continue;
    const plan = planRoute(planner, t < from ? from : t, paceSeconds, currentMs);
    if (plan.beyondForecast) continue;
    const score = [RANK[plan.worstLight], Math.round(plan.maxWaveM * 100), plan.start.getTime()];
    if (!best || compare(score, best.score) < 0) best = { plan, score };
  }
  return best?.plan ?? null;
}

function compare(a, b) {
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

/** Whether plan `a` meets better conditions than `b`: the worst light, then the waves in cm. */
export const plansBetter = (a, b) => compare([RANK[a.worstLight], Math.round(a.maxWaveM * 100)], [RANK[b.worstLight], Math.round(b.maxWaveM * 100)]) < 0;

/** "2:15" per 500 m. */
export function pace(seconds) {
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// ---- Club and launch point pins (ClubMarks.swift) ----------------------------------------------

/**
 * Zoomed out a club has one pin, at its launch point, where the forecast is for. Zoomed in until
 * the club's own place is `CLUB_SPLIT_AT` pixels from the launch point, the club's pin moves there;
 * under `CLUB_JOIN_AT` they join again. The place is the club's place in OpenStreetMap (the API's
 * `mapPlace`, where the map draws the club's name), so the pin covers that name and the club shows
 * once, as the app does with Apple Maps places (the owner's option A). A clubhouse checked by hand
 * (the API's `clubhouse`) more than `CLUB_ON_PLACE_M` from that place (often an entrance by a road)
 * keeps the pin instead. Oars mark the launch point only once it is set (by the club, or checked by
 * hand); clubs without one move to their place with no oars.
 */
export const CLUB_SAME_SPOT_M = 30;
export const CLUB_ON_PLACE_M = 80;
export const CLUB_SPLIT_AT = 48;
export const CLUB_JOIN_AT = 40;

/** Where the club's pin stands once split, or null when it never splits (ClubMarks.clubhouse). */
export function clubhouseOf(club) {
  if (!club?.launchPoint) return null;
  const checked = club.clubhouse ?? null;
  const place = club.mapPlace ? { lat: club.mapPlace.lat, lon: club.mapPlace.lon } : null;
  const spot = checked && place ? (distanceM(checked, place) <= CLUB_ON_PLACE_M ? place : checked) : place ?? checked;
  if (!spot) return null;
  return distanceM(spot, club.launchPoint) >= CLUB_SAME_SPOT_M ? spot : null;
}

/** Whether oars mark the club's launch point once its pin has moved off it: only a set launch point (ClubMarks.showsOars). */
export const showsOars = (club) => !!club?.launchPointSet;

/** Whether two pins this far apart on screen show apart, with room between splitting and joining so they don't flicker. */
export const shouldSplit = (apart, now) => apart >= (now ? CLUB_JOIN_AT : CLUB_SPLIT_AT);

// ---- Why each part of the lake is amber or red, and where (LakeZoneNotes.swift, app lake-notes) ----------

/** Below this share of better squares, a part counts as alike all over (LakeZoneNote.minBetterShare). */
export const MIN_BETTER_SHARE = 0.1;

const shoreDistances = new WeakMap();
/** How many squares each water cell lies from land: 1 along the shore, rising inwards; the grid's edge counts as land (LakeView.shoreDistance). */
export function shoreDistance(grid) {
  let found = shoreDistances.get(grid);
  if (found) return found;
  const index = byFlat(grid);
  const neighbours = (flat) => {
    const row = Math.floor(flat / grid.cols), col = flat % grid.cols;
    return [[row - 1, col], [row + 1, col], [row, col - 1], [row, col + 1]].map(([r, c]) =>
      r >= 0 && r < grid.rows && c >= 0 && c < grid.cols ? index.get(r * grid.cols + c) ?? null : null);
  };
  found = new Array(grid.cells.length).fill(0);
  const queue = [];
  grid.cells.forEach((flat, i) => {
    if (neighbours(flat).includes(null)) {
      found[i] = 1;
      queue.push(i);
    }
  });
  for (let head = 0; head < queue.length; head++) {
    const i = queue[head];
    for (const n of neighbours(grid.cells[i])) {
      if (n != null && found[n] === 0) {
        found[n] = found[i] + 1;
        queue.push(n);
      }
    }
  }
  shoreDistances.set(grid, found);
  return found;
}

const EXTRA_NAMES = { hail: key("Hail"), thunderstorm: key("Thunderstorm"), rain: key("Heavy rain") };

/** What makes a square its light: the strongest other reason, then fog, wind and waves, as on a tapped spot (LakeView.cause). */
export function cellCause(view, hour, i, limits) {
  const lit = hour.lights[i];
  if (!lit || lit === "green") return null;
  const p = spotProbe(view, hour, i, limits);
  if (p.extra && p.extra.light === lit) return EXTRA_NAMES[p.extra.kind];
  if (p.visibility?.light === lit) return key("Fog");
  if (p.wind.light === lit) return key("Wind");
  if (p.waves.light === lit) return key("Waves");
  return null;
}

/**
 * One note per part of the lake (same order as view.zones), plus one for the whole lake as the last entry
 * (LakeView.zoneNotes): { light, cause, place: "shore" | "openWater" | "parts" | null, rest }.
 */
export function zoneNotes(view, hour, limits) {
  const n = hour.lights.length;
  const zoneOf = view.grid.cellZone ?? [];
  if (!n || zoneOf.length !== n) return [];
  const distance = shoreDistance(view.grid);
  const note = (cells) => {
    const lit = cells.reduce((w, c) => worse(w, hour.lights[c]), "green");
    if (lit === "green") return { light: lit, cause: null, place: null, rest: "green" };
    const worseCells = cells.filter((c) => hour.lights[c] === lit);
    const better = cells.filter((c) => RANK[hour.lights[c]] < RANK[lit]);
    const counts = new Map();
    for (const c of worseCells) {
      const cause = cellCause(view, hour, c, limits);
      if (cause) counts.set(cause, (counts.get(cause) ?? 0) + 1);
    }
    const cause = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]?.[0] ?? null;
    if (!cells.length || better.length / cells.length < MIN_BETTER_SHARE) return { light: lit, cause, place: null, rest: lit };
    const mean = (list) => list.reduce((sum, c) => sum + distance[c], 0) / list.length;
    const gap = mean(worseCells) - mean(better);
    const place = gap <= -0.5 ? "shore" : gap >= 0.5 ? "openWater" : "parts";
    return { light: lit, cause, place, rest: better.reduce((w, c) => worse(w, hour.lights[c]), "green") };
  };
  const all = [...Array(n).keys()];
  return [...view.zones.map((_, z) => note(all.filter((c) => zoneOf[c] === z))), note(all)];
}

/** "Fog near the shore, open water clear" while the worse squares lie only near the shore or only on open water; null otherwise (LakeZoneNote.text). */
export function zoneNoteText(note) {
  if (!note || note.light === "green" || !note.cause) return null;
  if (note.place === "shore") return [note.rest === "green" ? key("%@ near the shore, open water clear") : key("%@ near the shore, open water: row with care"), note.cause];
  if (note.place === "openWater") return [note.rest === "green" ? key("%@ on open water, near the shore clear") : key("%@ on open water, near the shore: row with care"), note.cause];
  return null;
}

/**
 * The values of one part of the lake, as under a tapped spot (LakeView.zoneValues): the highest waves, the
 * strongest wind and gusts and the lowest visibility, each with its light, and the strongest other reason when
 * amber or red. Same shape as spotProbe.
 */
export function zoneValues(view, hour, zone, limits) {
  const zoneOf = view.grid.cellZone ?? [];
  const cells = hour.lights.map((_, i) => i).filter((i) => zoneOf[i] === zone && i < hour.wavesMm.length);
  if (!cells.length) return null;
  const cold = view.waterC != null ? view.waterC < COLD.waterC : hour.lakeWide.reasons.some((r) => r.condition === "cold_water");
  const l = limitsFor(limits.boat, limits.custom, cold ? 0 : null);
  const winds = cells.map((i) => cellWind(view, hour, i)).filter(Boolean);
  const top = (list) => (list.length ? Math.max(...list) : null);
  const waveM = top(cells.map((i) => hour.wavesMm[i] / 1000));
  const speedMs = top(winds.map((w) => w.speedMs).filter((v) => v != null));
  const gustMs = top(winds.map((w) => w.gustMs).filter((v) => v != null));
  const vis = winds.map((w) => w.visM).filter((v) => v != null);
  const extra = winds.map(pointExtra).filter(Boolean).reduce((a, b) => (!a || RANK[b.light] > RANK[a.light] ? b : a), null);
  return {
    waves: { m: waveM, light: light(waveM, l.value("waveAmber"), l.value("waveRed")) },
    wind: { speedMs, gustMs, light: worse(light(speedMs, l.value("windAmber"), l.value("windRed")), light(gustMs, l.value("gustAmber"), l.value("gustRed"))) },
    visibility: vis.length ? { m: Math.min(...vis), light: fogLight(Math.min(...vis)) } : null,
    extra: extra && extra.light !== "green" ? extra : null,
    fromDeg: meanFrom(winds),
  };
}

/** Where the wind comes from over a part, averaged as vectors weighted by speed (LakeZoneReading.meanFrom). */
export function meanFrom(winds) {
  let x = 0, y = 0, n = 0;
  for (const w of winds) {
    if (w?.fromDeg == null || !(w.speedMs > 0)) continue;
    x += Math.sin((w.fromDeg * Math.PI) / 180) * w.speedMs;
    y += Math.cos((w.fromDeg * Math.PI) / 180) * w.speedMs;
    n += 1;
  }
  if (!n || Math.hypot(x, y) === 0) return null;
  return ((Math.atan2(x, y) * 180) / Math.PI + 360) % 360;
}

/** The arrow nearest to where the wind blows: ↑ ↗ → ↘ ↓ ↙ ← ↖ (LakeZoneTable.arrowGlyph). */
export function arrowGlyph(towardDeg) {
  const arrows = ["↑", "↗", "→", "↘", "↓", "↙", "←", "↖"];
  return arrows[Math.floor(((towardDeg % 360) + 360 + 22.5) / 45) % 8];
}
