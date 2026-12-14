// What every page of the web app shares: what stays in the browser, the boats,
// loading the published files, the formatting (Format in the app) and the
// small pieces such as the rowing light's dot and the sheets.

import { t, num, locale, intl } from "./i18n.js";
import { icon, iconShape, skyArt } from "./icons.js";
import {
  key, API, ZONE, shownLight, UNITS, unitStep, localDay, sky, SKY_TITLES, skyIcon, precipitationKind, BOATS, sunDaysOf, daylightParts, weatherLight, DAYLIGHT_REASONS, SUNSET_WINDOW_MS, GROUPS, BOAT_TYPES, LIMITS, isGroup, limitsFor, applyLimits, beaufort, COLD, REASONS, lightFor, pressureChange, pressureTrend, loadable,
} from "./logic.js";
import { isOwn, loadOwnForecast } from "./ownplace.js";

// ---- Stored in the browser -------------------------------------------------

export function load(name, fallback) {
  try {
    const raw = localStorage.getItem(name);
    return raw == null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function save(name, value) {
  try {
    localStorage.setItem(name, JSON.stringify(value));
  } catch (error) {
    console.warn(`RowFrog: saving ${name} failed`, error);
  }
}

export const store = {
  get clubs() { return load("rf.clubs", []); },
  set clubs(list) { save("rf.clubs", list); },
  // m/s and small boats, as the app starts.
  get wind() { return unitId("wind"); },
  set wind(unit) { save("rf.wind", unit); },
  /** "device", "h24" or "h12" (TimeFormat). */
  // Light/Dark and the time and date formats follow the browser; the website's own choices count only
  // with the developer options (owner's pick, 5 Nov 2026; AppSettings.activeAppearance and the others).
  /** Settings > About > tap Version seven times: the Developer page and the website's own looks, language and formats. */
  get developerOptions() { return load("rf.developerOptions", false) === true; },
  set developerOptions(on) { save("rf.developerOptions", on); },
  // Developer choices for the 48 hours (ColumnFill, NightHours); switched off, the app's defaults.
  get columnFill() { return this.developerOptions && load("rf.columnFill") === "fold" ? "fold" : "fill"; },
  set columnFill(value) { save("rf.columnFill", value); },
  get nightHours() { return this.developerOptions && load("rf.nightHours") === "all" ? "all" : "fold"; },
  set nightHours(value) { save("rf.nightHours", value); },
  get timeFormat() { return this.developerOptions && TIME_FORMATS.includes(load("rf.timeFormat")) ? load("rf.timeFormat") : "device"; },
  set timeFormat(value) { save("rf.timeFormat", value); },
  /** "device", "long", "short", "dmy", "mdy" or "iso" (DateFormat). */
  get dateFormat() { return this.developerOptions && DATE_FORMATS.includes(load("rf.dateFormat")) ? load("rf.dateFormat") : "device"; },
  set dateFormat(value) { save("rf.dateFormat", value); },
  /** On mobile data, satellite pictures load only when tapped (AppSettings.saveMobileData). */
  get saveData() { return load("rf.saveData", false) === true; },
  set saveData(on) { save("rf.saveData", on); },
  /** "device", "light" or "dark". */
  get appearance() { return this.developerOptions && ["light", "dark"].includes(load("rf.appearance")) ? load("rf.appearance") : "device"; },
  set appearance(value) { save("rf.appearance", value); },
  // The boat the rowing light is for: a group or one of the user's own boats.
  get boat() { const id = load("rf.boat", "small"); return allBoats().some((b) => b.id === id) ? id : "small"; },
  set boat(id) { save("rf.boat", id); },
  /** The user's own boats, besides the small and big boat groups: { id, name, type, class }. */
  get boats() { return load("rf.boats", []); },
  set boats(list) { save("rf.boats", list); },
  /** The boat last picked at each club, by club id (AppSettings.clubBoats). */
  get clubBoats() { return load("rf.clubBoats", {}); },
  set clubBoats(map) { save("rf.clubBoats", map); },
  /** Limits the user changed, per boat id; a missing entry means the app's limit for the boat's type. */
  get limits() { return load("rf.limits", {}); },
  set limits(value) { save("rf.limits", value); },
  /** Saved routes: { id, name, lakeId, points: [{ lat, lon }], outAndBack }. */
  get routes() { return load("rf.routes", []); },
  set routes(list) { save("rf.routes", list); },
  /** Whether a value page's map follows its chart (DetailTime.linked). */
  get mapLinked() { return load("rf.mapLinked", true); },
  set mapLinked(on) { save("rf.mapLinked", on); },
  /** How much map the weather maps open with: "close", "normal" or "wide". */
  /** Where the launch point and directions open: "google", "apple" or "osm"; until picked, the device's own (deviceMapsApp). */
  get mapsApp() { const v = load("rf.mapsApp", null); return MAPS_APPS[v] ? v : deviceMapsApp(); },
  set mapsApp(v) { save("rf.mapsApp", v); },
  /** The launch point in the club header: the lake and town line opens it in a sheet, and its card leaves the page (owner's choice B, 4 Nov 2026). */
  get launchPointInHeader() { return load("rf.launchPointInHeader", true) !== false; },
  set launchPointInHeader(on) { save("rf.launchPointInHeader", on); },
  /** Current conditions inside the top tile, which opens into all tiles (owner's choice B, app #315); off keeps its own card. */
  get combinedTopTile() { return load("rf.combinedTopTile", true) !== false; },
  set combinedTopTile(on) { save("rf.combinedTopTile", on); },
  /**
   * Whether the page's club has its combined top tile open ("All values"), there and in its hour view.
   * Closed at first; each club remembers its own until the page loads again, so it is not saved
   * (owner, 14 Nov 2026; AppSettings.openTopTiles). `rf.topTileOpenAll` opens it everywhere, for tests.
   */
  get topTileOpen() { return openTopTiles.has(pageClub) || load("rf.topTileOpenAll", false) === true; },
  set topTileOpen(on) {
    if (on) openTopTiles.add(pageClub);
    else openTopTiles.delete(pageClub);
  },
  get mapZoom() { return load("rf.mapZoom", "normal"); },
  set mapZoom(zoom) { save("rf.mapZoom", zoom); },
  /** The pace route times are planned with, seconds per 500 m: 2:30 unless the crew sets its own (DefaultsKey.routePace). */
  get routePace() { const v = Number(load("rf.routePace", 150)); return v >= 90 && v <= 240 ? v : 150; },
  set routePace(seconds) { save("rf.routePace", seconds); },
  /** The full-screen map plays 3 times round. */
  get mapLoop() { return load("rf.mapLoop", true); },
  set mapLoop(on) { save("rf.mapLoop", on); },
  /** "About the limits" open on value pages. */
  get limitInfo() { return load("rf.limitInfo", false); },
  set limitInfo(on) { save("rf.limitInfo", on); },
  /** The layers drawn over the satellite picture (SatelliteLayers). */
  get satLayers() { const on = load("rf.satLayers", []); return Array.isArray(on) ? on : []; },
  set satLayers(list) { save("rf.satLayers", list); },
  get safety() { return load("rf.safety", null); },
  set safety(value) { save("rf.safety", value); },
};

export function savedClub(club, lake) {
  return {
    id: club.id, name: club.name, shortName: club.shortName, address: club.address, lakeId: lake.id, lakeName: lake.name,
    country: club.country ?? lake.country, launchPoint: club.launchPoint, launchPointVerified: club.launchPointVerified, launchPointSet: club.launchPointSet ?? false, source: club.source,
  };
}

// ---- Boats (AppSettings.boats) ------------------------------------------------

/** Small boats, big boats, then the user's own. */
export function allBoats() {
  return [...GROUPS, ...store.boats];
}

export const boatById = (id) => allBoats().find((b) => b.id === id) ?? GROUPS[0];
/** The ticked boat, wherever it is kept (AppSettings.selectedBoat). */
export const tickedBoat = () => boatById(store.boat);
export const boatLimits = (boat) => limitsFor(boat, store.limits[boat.id] ?? {});

/** The club whose page, value page or lake map shows; null on the other pages. */
let pageClub = null;
/** The clubs whose top tile is open in this visit (store.topTileOpen). */
const openTopTiles = new Set();
// Earlier versions saved one state for every club; it is no longer read.
try {
  localStorage.removeItem("rf.topTileOpen");
} catch {
  // Storage blocked: then there is nothing old to clean up either.
}
export function setPageClub(id) {
  pageClub = id ?? null;
}
export const pageClubId = () => pageClub;

/**
 * Whether a boat is at a club: small and big boats are everywhere, own boats at
 * the clubs where they are kept. Without a club (the settings), and for boats
 * not yet put at a club, every boat counts (AppSettings.isKept).
 */
export function isKept(boat, clubId = pageClub) {
  if (!clubId || isGroup(boat) || !boat.clubs?.length) return true;
  return boat.clubs.includes(clubId);
}
/** The user's own boats kept at a club. */
export const boatsKeptAt = (clubId = pageClub) => store.boats.filter((b) => isKept(b, clubId));
/**
 * The boat a club's page and lake maps use: the ticked one where it is kept, else
 * the user's boat last picked at that club, else the first one kept there, else
 * small boats, whose limits are the strictest (AppSettings.boat(at:)). A boat
 * kept only at some clubs is never used for the others.
 */
export function selectedBoat(clubId = pageClub) {
  const ticked = tickedBoat();
  if (isKept(ticked, clubId)) return ticked;
  const here = boatsKeptAt(clubId);
  return here.find((b) => b.id === store.clubBoats[clubId]) ?? here[0] ?? GROUPS[0];
}

/** Ticks a boat, and remembers it as the one picked at the club (AppSettings.pick). */
export function pickBoat(id, clubId = pageClub) {
  store.boat = id;
  if (clubId) store.clubBoats = { ...store.clubBoats, [clubId]: id };
}
/** The limits the rowing light uses at a club, on its page and lake maps alike. */
export const currentLimits = (clubId = pageClub) => boatLimits(selectedBoat(clubId));

/** Keeps a boat at one more club too, e.g. for a regatta. */
export function keepBoat(id, clubId) {
  store.boats = store.boats.map((b) => (b.id === id && !(b.clubs ?? []).includes(clubId) ? { ...b, clubs: [...(b.clubs ?? []), clubId] } : b));
}
/** Takes a boat off a club's list; the last club stays, so the boat shows somewhere. */
export function unkeepBoat(id, clubId) {
  store.boats = store.boats.map((b) => (b.id === id && (b.clubs ?? []).length > 1 ? { ...b, clubs: b.clubs.filter((c) => c !== clubId) } : b));
}
/** Boats from before clubs were kept, and boats added before a home base was picked, are put at the home base. */
export function keepUnplacedBoats() {
  const home = store.clubs[0]?.id;
  if (!home || !store.boats.some((b) => !b.clubs?.length)) return;
  store.boats = store.boats.map((b) => (b.clubs?.length ? b : { ...b, clubs: [home] }));
}
/** Names joined as the language writes a list: "MRC 1880 and DHRC". */
export const listJoin = (names) => intl(Intl.ListFormat, locale(), { type: "conjunction" }).format(names);
/** A club's short name from its id, for "At MRC 1880" in the boat menu. */
export function clubNameOf(id) {
  const club = store.clubs.find((c) => c.id === id);
  return club ? club.shortName || club.name : id;
}

export function boatTitle(boat) {
  if (isGroup(boat)) return t(BOATS[boat.id].title);
  return boat.name?.trim() || `${t(BOAT_TYPES[boat.type].title)} ${boat.class}`;
}

/** The boat inside a sentence: "for small boats", "for Anna". */
export const boatInSentence = (boat) => (isGroup(boat) ? t(BOATS[boat.id].inSentence) : boatTitle(boat));
export const boatDetail = (boat) => (isGroup(boat) ? t(BOATS[boat.id].detail) : t("%@ · %@", t(BOAT_TYPES[boat.type].title), boat.class));
/** For the bottom bar: "Small", "Big", its own name, or its class. */
/**
 * The map services a place opens in, as plain links: nothing goes to them
 * until the link is tapped, and none needs a key or a cookie banner here.
 * Directions go to the club (`to`: its address, and its name with the
 * address), as in the app; only a place without an address gets the launch
 * point, since there is no road to the water's edge.
 */
export const MAPS_APPS = {
  google: {
    name: "Google Maps",
    place: (lat, lon) => `https://www.google.com/maps/search/?api=1&query=${lat}%2C${lon}`,
    // By name and address, so Google takes its own entry of the club when it has one, else the address.
    directions: (lat, lon, to) => `https://www.google.com/maps/dir/?api=1&destination=${to ? encodeURIComponent(to.named) : `${lat}%2C${lon}`}`,
  },
  apple: {
    name: "Apple Maps",
    place: (lat, lon) => `https://maps.apple.com/?ll=${lat},${lon}&q=${lat},${lon}&z=16`,
    directions: (lat, lon, to) => (to ? `https://maps.apple.com/?daddr=${encodeURIComponent(to.named)}&sll=${lat},${lon}` : `https://maps.apple.com/?daddr=${lat},${lon}`),
  },
  osm: {
    name: "OpenStreetMap",
    place: (lat, lon) => `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=16/${lat}/${lon}`,
    // OpenStreetMap looks the address up itself; a club's name would confuse its search.
    directions: (lat, lon, to) => `https://www.openstreetmap.org/directions?to=${to ? encodeURIComponent(to.address) : `${lat}%2C${lon}`}`,
  },
};

/**
 * The map service a phone or tablet comes with: Apple Maps on iPhone and iPad
 * (iPadOS's Safari calls itself a Mac, so its touch screen tells them apart),
 * Google Maps on Android and on computers, the website's default.
 */
export function deviceMapsApp(agent = navigator.userAgent, touchPoints = navigator.maxTouchPoints ?? 0) {
  return /iPhone|iPad|iPod/.test(agent) || (/Macintosh/.test(agent) && touchPoints > 1) ? "apple" : "google";
}

/** The boat's class for the page bar, as rowers write it ("2x", "4+"); the two groups show their seats (Boat.classTag). */
export const boatTag = (boat) => (isGroup(boat) ? BOATS[boat.id].tag : boat.class);

/** The boat whose limits colour the lake view and route planning: the one the club's page uses, as everywhere else on screen (owner, 30 Oct 2026). */
export const mapBoat = () => selectedBoat();
export const mapLimits = () => boatLimits(mapBoat());

/**
 * The club page's boat button (PageBoatButton) for the lake map and the satellite picture's full
 * view: app.js, which owns the boat menu, fills this in. `open` calls `picked` once a boat is picked
 * there, so those screens redraw in place (owner's pick B, 5 Nov 2026).
 */
export const boatControl = { html: () => "", open: (_anchor, _picked) => {} };

/** A limit's value in the user's units; wind keeps its decimal so 5.5 m/s does not read as 6. */
export function limitText(limit, value) {
  const { condition } = LIMITS[limit];
  if (condition === "waves") return waves(value);
  if (condition === "waterTemperature") return temperature(value);
  if (condition === "current") return `${num(value, 1)} m/s`;
  if (store.wind === "bft") return `${beaufort(value)} Bft`;
  const v = inUnit("wind", value);
  return `${num(v, Math.abs(v - Math.round(v)) < 0.05 ? 0 : 1)} ${windUnit()}`;
}

/** The forecast for the boat in use at a club: the ticked one where it is kept, else small boats. */
export const forBoat = (raw, clubId = pageClub) => applyLimits(raw, currentLimits(clubId));

// ---- Loading ---------------------------------------------------------------

/**
 * A download gives up after 20 seconds (it was 30): on a plane's Wi-Fi that lets
 * only messaging through, the page said "Loading the forecast…" that long
 * before saying why (owner's screenshot from the app, 16 Nov 2026; the app
 * gives up after 15 seconds without a byte, APIClient.session).
 */
const READ_TIMEOUT = 20000;

export async function getJSON(path) {
  const response = await fetch(`${API}/${path}`, { cache: "no-cache", signal: AbortSignal.timeout?.(READ_TIMEOUT) });
  if (!response.ok) throw Object.assign(new Error(`${response.status} ${path}`), { status: response.status });
  return response.json();
}

/** Why a forecast could not be loaded: a few words and what happened, on whose side, what helps (RefreshFailure). */
export function refreshFailure(error, ownPlace = false) {
  // A TypeError is any failed fetch: no connection, but also an answer the browser
  // blocks (no CORS headers), so it only counts as offline when the browser says so.
  const kind = error?.name === "TimeoutError" ? "timeout"
    : error instanceof SyntaxError ? "unreadable"
      : ownPlace ? "placeService"
        : error?.status === 404 ? "notFound"
          : error?.status === 401 || error?.status === 403 ? "refused"
            : error?.status ? "server"
              : error instanceof TypeError ? (globalThis.navigator?.onLine === false ? "offline" : "unreachable") : "other";
  const code = String(error?.status ?? "");
  return {
    offline: [t("no internet connection"), t("Your browser could not reach the internet, or the connection dropped during the download. Check your connection, then try again.")],
    timeout: [t("the server did not answer in time"), t("The forecast server (api.rowfrog.com) did not answer in time. That is usually a slow connection or a short hiccup at the server. Try again in a minute.")],
    unreachable: [t("the server could not be reached"), t("The forecast server (api.rowfrog.com) could not be reached. Either your connection dropped, or the server did not answer properly, which is on our side. Try again in a minute.")],
    notFound: [t("no forecast for this club on the server"), t("The server has no forecast file for this club yet. Every club gets one with the server's run for all clubs, which comes every 6 hours. Nothing to fix on your side.")],
    refused: [t("server refused the download (error %@)", code), t("The forecast server (api.rowfrog.com) refused to hand out the forecast (error %@). That is on our side, not yours. Trying again will not help until we have fixed it; until then, check the conditions yourself.", code)],
    server: [t("server error %@", code), t("The forecast server (api.rowfrog.com) answered with error %@. That is on our side, not yours, and usually fixes itself. Try again later.", code)],
    unreadable: [t("the forecast could not be read"), t("The forecast arrived, but this version of the website could not read it. Reload the page; if that doesn't help, tell us.")],
    placeService: [t("the weather service did not answer"), t("Your own places get their forecast straight from Open-Meteo, which did not answer properly. That is on their side and usually passes quickly. Try again later.")],
    other: [t("unexpected error"), t("Loading the forecast failed in your browser for an unexpected reason (%@). Try again; if it keeps failing, please tell us.", error?.message ?? "")],
  }[kind];
}


export let catalog = null;

/**
 * Every water with its clubs, in all countries the search covers. When the
 * server cannot be read (offline, an error status, an answer that is not
 * JSON), the last good copy serves, however old (app #195).
 */
/** The countries index on its way: the list's search and the start's check of the saved clubs ask at once, one download for both. */
let countriesRunning = null;
const countriesIndex = () => (countriesRunning ??= getJSON("countries/index").finally(() => (countriesRunning = null)));

/** How long a catalog copy serves before the server is asked again: a day, as the app (APIClient.catalogAge). */
export const CATALOG_AGE = 24 * 3600 * 1000;
/** When this visit's catalog was downloaded: a tab left open asks the server again after a day too (stale copies audit #10, 12 Dec 2026). */
let catalogAt = 0;

export async function loadCatalog() {
  if (catalog && Date.now() - catalogAt < CATALOG_AGE) return catalog;
  const kept = load("rf.catalog", null);
  if (kept && Date.now() - kept.at < CATALOG_AGE) {
    catalogAt = kept.at;
    return (catalog = kept.lakes);
  }
  try {
    const countries = await countriesIndex();
    const lists = await Promise.all(countries.map((c) => getJSON(`countries/${c.code}/lakes`)));
    catalog = lists.flat();
    catalogAt = Date.now();
    save("rf.catalog", { at: catalogAt, lakes: catalog, countries });
    return catalog;
  } catch (error) {
    // Not kept as this visit's catalog, so the next look asks the server again.
    if (kept?.lakes) return kept.lakes;
    if (catalog) return catalog;
    throw error;
  }
}

/** The countries with their club counts (countries/index), else the last good copy kept with the catalog. */
export async function loadCountryIndex() {
  try {
    return await countriesIndex();
  } catch (error) {
    const kept = load("rf.catalog", null)?.countries;
    if (kept) return kept;
    throw error;
  }
}

/** The club with its lake from the catalog, for clubs saved before the launch point was kept. */
export async function findClub(id) {
  const lakes = await loadCatalog().catch(() => []);
  for (const lake of lakes) {
    const club = lake.clubs.find((c) => c.id === id);
    if (club) return savedClub(club, lake);
  }
  return null;
}

/**
 * The saved clubs brought up to date with the catalog, as the app looks each
 * one up by id (LocationStore.lake(of:)): a club moved to the water it rows
 * on, or renamed, shows its new water and name. True when something changed.
 */
export async function refreshSavedClubs() {
  const lakes = await loadCatalog().catch(() => null);
  if (!lakes) return false;
  const fresh = new Map();
  for (const lake of lakes) for (const club of lake.clubs) fresh.set(club.id, savedClub(club, lake));
  let changed = false;
  const clubs = store.clubs.map((club) => {
    const now = fresh.get(club.id);
    if (!now || Object.keys(now).every((k) => JSON.stringify(now[k]) === JSON.stringify(club[k]))) return club;
    changed = true;
    return { ...club, ...now };
  });
  if (changed) store.clubs = clubs;
  return changed;
}

/** Each club's forecast load in this visit, one state at a time (loadable in logic.js). */
export const forecasts = new Map();

/**
 * The download running per club. A second caller (a list row and the page, or the start's check of the
 * saved clubs drawing the page again) waits for it instead of asking the server again, forced or not
 * (ForecastStore.running, app #723, 29 Nov 2026).
 */
const running = new Map();

export function loadForecast(id, fresh = false) {
  if (running.has(id)) return running.get(id);
  const kept = forecasts.get(id);
  // A kept forecast shown at a start (renderClub marks it loading) still gets its download (ForecastStore.primed).
  if (kept?.value && !kept.loading && !fresh && Date.now() - kept.loadedAt < 5 * 60 * 1000) return Promise.resolve(kept.value);
  // Started here, so the club's state says "started" before this returns (renderClub reads it).
  const download = fetchForecast(id, kept);
  running.set(id, download);
  const done = () => running.get(id) === download && running.delete(id);
  download.then(done, done);
  return download;
}

async function fetchForecast(id, kept) {
  const own = isOwn(id) ? store.clubs.find((c) => c.id === id) : null;
  forecasts.set(id, loadable.started(kept));
  try {
    const forecast = own ? await loadOwnForecast(own) : await getJSON(`clubs/${encodeURIComponent(id)}/forecast`);
    forecasts.set(id, loadable.loaded(forecast));
    if (!own) keepForecast(id, forecast);
    return forecast;
  } catch (error) {
    // The error itself; refreshFailure() turns it into words when shown.
    let state = loadable.failing(forecasts.get(id), error);
    // Nothing loaded in this visit: the forecast kept from the last one shows, with the
    // reason, as in the app (ForecastStore.showKept) instead of "No forecast".
    const old = state.value || own ? null : await keptForecast(id);
    if (old) state = { ...loadable.loaded(old.forecast, old.at), failure: error };
    forecasts.set(id, state);
    if (state.value) return state.value;
    throw error;
  }
}

// ---- The last forecast per club, for a visit without internet (KeptFiles in the app) ----

/** Cache Storage rather than localStorage: a forecast is about 100 KB, localStorage holds about 5 MB in all. */
const KEPT_FORECASTS = "rf-forecasts";
const keptKey = (id) => `${API}/clubs/${encodeURIComponent(id)}/forecast`;

/** Keeps a club's forecast with the time it came; silently does nothing where the browser has no Cache Storage. */
export async function keepForecast(id, forecast, at = Date.now()) {
  try {
    const box = await globalThis.caches?.open(KEPT_FORECASTS);
    await box?.put(keptKey(id), new Response(JSON.stringify({ at, forecast }), { headers: { "Content-Type": "application/json" } }));
  } catch (error) {
    console.warn("RowFrog: keeping the forecast failed", error);
  }
}

/** The last forecast kept for a club and when it came; null = none, unreadable, or every hour of it is past. */
export async function keptForecast(id, now = Date.now()) {
  try {
    const box = await globalThis.caches?.open(KEPT_FORECASTS);
    const kept = await (await box?.match(keptKey(id)))?.json();
    const last = Math.max(...(kept?.forecast?.hours ?? []).map((hour) => new Date(hour.time).getTime()));
    return kept && last > now ? kept : null;
  } catch {
    return null;
  }
}

// ---- Units, as AppSettings in the app ----------------------------------------------

/** Where each unit is kept (rf.temperature, rf.wind, rf.waves, rf.rain, rf.distance, rf.pressure). */
const unitKey = (kind) => `rf.${kind}`;

/** The id of the unit picked for a kind of value, else the standard one. */
export function unitId(kind) {
  const id = load(unitKey(kind), UNITS[kind].standard);
  return UNITS[kind].options[id] ? id : UNITS[kind].standard;
}

export const setUnit = (kind, id) => save(unitKey(kind), id);

/** The picked unit: { label, title, from, digits }. */
export const unit = (kind) => UNITS[kind].options[unitId(kind)];

/** The unit's symbol as shown ("°C", "km/h", "NM" in English, "sm" in German). */
export const unitSymbol = (kind) => t(unit(kind).label);

/** A metric value in the picked unit, for charts and limits. */
export const inUnit = (kind, value) => (value == null ? null : unit(kind).from(value));

/** A metric change (a difference, a trend step) in the picked unit. */
export const unitChange = (kind, value) => unitStep(unit(kind), value);

export const TIME_FORMATS = ["device", "h24", "h12"];
export const DATE_FORMATS = ["device", "long", "short", "dmy", "mdy", "iso"];

/** Sets the colours: the browser's light or dark, or the one picked. */
export function applyAppearance() {
  const root = document.documentElement;
  if (store.appearance === "device") delete root.dataset.theme;
  else root.dataset.theme = store.appearance;
}

/**
 * Why the website is saving data now (DataSaver): "browser" when the browser
 * or phone asks to save data, "mobile" on mobile data with Save mobile data on,
 * else null. Only some browsers tell the website either.
 */
export function dataSaving() {
  const connection = navigator.connection;
  if (connection?.saveData) return "browser";
  if (store.saveData && connection?.type === "cellular") return "mobile";
  return null;
}

export const savingData = () => dataSaving() != null;

// ---- Formatting, as Format in the app ---------------------------------------------

export function h(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

/** Markup that is already safe: what html`` returns, or raw() marks. */
class SafeHTML {
  constructor(text) {
    this.text = text;
  }
  toString() {
    return this.text;
  }
}

/** Marks trusted markup (icon(), footerLinks()) so html`` keeps it as it is. Never for names or other data. */
export const raw = (text) => new SafeHTML(String(text ?? ""));

/**
 * Builds markup and escapes every value by default (code review finding 9):
 * html`<strong>${club.name}</strong>` is safe even when a name from
 * OpenStreetMap holds "<". Values from html`` and raw() stay as they are,
 * arrays are joined, and null, undefined and false give nothing. The result
 * works wherever a string does (innerHTML, other templates). Use it for new
 * markup instead of `...${h(x)}...` strings.
 */
export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((value, i) => {
    out += markup(value) + strings[i + 1];
  });
  return new SafeHTML(out);
}

function markup(value) {
  if (value == null || value === false) return "";
  if (value instanceof SafeHTML) return value.text;
  if (Array.isArray(value)) return value.map(markup).join("");
  return h(value);
}

/**
 * A club's name for a title on one line (ClubTitle in the app): the long name
 * with the short one in brackets where it fits, else the short name alone.
 * fitNames (app.js) picks which of the two shows.
 */
export function clubNameHtml(club, fallback = "") {
  const name = club?.name?.trim();
  const short = club?.shortName?.trim();
  if (!name || !short || name === short) return `<span class="fit-one">${h(short || name || fallback)}</span>`;
  return `<span class="fit-name"><span class="fit-long">${h(`${name} (${short})`)}</span><span class="fit-short">${h(short)}</span></span>`;
}

/** A clock time in the picked format: the browser's own, "18:05" or "6:05 PM" (TimeFormat). */
export function time(value, format = store.timeFormat) {
  if (format === "h12") return intl(Intl.DateTimeFormat, "en-US", { timeZone: ZONE, hour: "numeric", minute: "2-digit", hour12: true }).format(new Date(value));
  if (format === "h24") return intl(Intl.DateTimeFormat, "en-GB", { timeZone: ZONE, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(value));
  return deviceTime().format(new Date(value));
}

/** The browser's own 12- or 24-hour style; 24-hour times with two-digit hours ("04:00"), as iOS's "jmm" template gives (TimeFormat.device). */
let deviceTimeFormat = null;
function deviceTime() {
  if (deviceTimeFormat) return deviceTimeFormat;
  const tag = navigator.language || locale();
  const cycle = intl(Intl.DateTimeFormat, tag, { hour: "numeric" }).resolvedOptions().hourCycle;
  const hour = cycle === "h23" || cycle === "h24" ? "2-digit" : "numeric";
  deviceTimeFormat = intl(Intl.DateTimeFormat, tag, { timeZone: ZONE, hour, minute: "2-digit" });
  return deviceTimeFormat;
}

/** The hour alone, "17", "8" or "5 PM", for the night line of the 48 hours (TimeFormat.hour). */
export function hourOnly(value) {
  return time(value).replace(":00", "");
}

/** Whether times carry AM or PM, so take more room. */
export const usesAMPM = () => /[AP]M/i.test(time(Date.UTC(2026, 0, 1, 18)));

/** A day in the picked format (DateFormat), without "Today" or "Tomorrow". */
export function dateText(day, format = store.dateFormat) {
  const date = new Date(`${day}T12:00:00Z`);
  const f = (options) => intl(Intl.DateTimeFormat, locale(), { timeZone: "UTC", ...options }).format(date);
  const [y, m, d] = day.split("-");
  switch (format) {
    case "long": return f({ weekday: "long", day: "numeric", month: "long" });
    case "short": return f({ weekday: "short", day: "numeric", month: "short" });
    case "dmy": return `${f({ weekday: "short" })} ${d}.${m}.${y}`;
    case "mdy": return `${f({ weekday: "short" })} ${m}/${d}/${y}`;
    case "iso": return `${f({ weekday: "short" })} ${day}`;
    default: return f({ weekday: "long", day: "numeric", month: "short" });
  }
}

/** "Today", "Tomorrow" or the day in the picked format, e.g. "Tuesday, 27 Oct". */
export function dayLabel(value) {
  const day = typeof value === "string" && value.length === 10 ? value : localDay(value);
  if (day === localDay(new Date())) return t("Today");
  if (day === localDay(new Date(Date.now() + 86400000))) return t("Tomorrow");
  return dateText(day);
}

/** "Today 21:00", "Tomorrow 03:00" or "Mon 21:00". */
export function dayTime(value) {
  const day = localDay(value);
  let label;
  if (day === localDay(new Date())) label = t("Today");
  else if (day === localDay(new Date(Date.now() + 86400000))) label = t("Tomorrow");
  else label = intl(Intl.DateTimeFormat, locale(), { timeZone: ZONE, weekday: "short" }).format(new Date(value));
  return `${label} ${time(value)}`;
}

export function duration(from, to) {
  const minutes = Math.max(0, Math.floor((to - from) / 60000));
  return minutes >= 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : `${minutes} min`;
}

/**
 * Minutes left until `to` (sunset), counted the way the reader sees them: the clock minute
 * shown for `to` minus the clock minute now, so "16:36" at 16:31 is 5 min whatever the seconds.
 * At least 1 while `to` is still ahead. Every "until sunset" count (sun line, Sunset tile,
 * daylight sheet) uses this, as the app does (Format.minutesLeft).
 */
export function minutesLeft(from, to) {
  if (to <= from) return 0;
  return Math.max(1, Math.floor(to / 60000) - Math.floor(from / 60000));
}

/** minutesLeft written as "5 min" or "1 h 4 min". */
export function timeLeft(from, to) {
  const minutes = minutesLeft(from, to);
  return minutes >= 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : `${minutes} min`;
}

export const degrees = (c, digits = 0) => (c == null ? "–" : `${num(inUnit("temperature", c), digits)}°`);
export const temperature = (c, digits = 0) => (c == null ? "–" : `${num(inUnit("temperature", c), digits)} ${unitSymbol("temperature")}`);
export const windUnit = () => unitSymbol("wind");
export const windNumber = (ms) => (ms == null ? "–" : num(Math.round(inUnit("wind", ms))));
export const wind = (ms) => (ms == null ? "–" : `${windNumber(ms)} ${windUnit()}`);
// Mean wind – strongest gust, "3–5"; one number, "1", when both round the same (app
// Format.windSpan, decision 0060). Hour tables use windPair so the column always reads mean–gust.
export const windRange = (ms, gust) => {
  if (ms == null) return "–";
  const mean = windNumber(ms), strongest = windNumber(gust);
  return gust == null || mean === strongest ? mean : `${mean}–${strongest}`;
};
export const windPair = (ms, gust) => (ms == null ? "–" : `${windNumber(ms)}–${windNumber(gust)}`);
export const wavesNumber = (m) => (m == null ? "–" : num(inUnit("waves", m), unit("waves").digits));
export const waves = (m) => (m == null ? "–" : `${wavesNumber(m)} ${unitSymbol("waves")}`);
export const rainNumber = (mm) => (mm == null ? "–" : num(inUnit("rain", mm), unit("rain").digits));
export const rain = (mm) => (mm == null ? "–" : `${rainNumber(mm)} ${unitSymbol("rain")}`);
/** One decimal below 10, e.g. "2.4 km", "12 km". */
export function distanceNumber(m) {
  if (m == null) return "–";
  const value = inUnit("distance", m);
  return num(value, value < 10 ? 1 : 0);
}
export const distance = (m) => (m == null ? "–" : `${distanceNumber(m)} ${unitSymbol("distance")}`);
export const pressureNumber = (hpa) => (hpa == null ? "–" : num(inUnit("pressure", hpa), unit("pressure").digits));
/** "1013 hPa", "1.013 bar", "29.92 inHg". */
export const pressure = (hpa) => (hpa == null ? "–" : `${pressureNumber(hpa)} ${unitSymbol("pressure")}`);
/** A change over some hours: "2.5 hPa", "0.07 inHg". */
export const pressureChangeText = (hpa) => `${num(unitChange("pressure", hpa), unit("pressure").changeDigits)} ${unitSymbol("pressure")}`;

/** "Rain 3.1 mm", or null when nothing falls. */
export function precipitationText(hour) {
  const kind = precipitationKind(sky(hour.weatherCode));
  if (hour.precipitationMm == null) return kind ? t(kind) : "–";
  if (hour.precipitationMm < 0.05 && !kind) return null;
  return `${t(kind ?? "Rain")} ${rain(hour.precipitationMm)}`;
}

export function lightTitle(light, stale = false) {
  if (stale && light === "green") return t("Forecast out of date");
  return { green: t("Good to row"), amber: t("Row with care"), red: t("Stay ashore"), grey: t("Forecast out of date") }[light];
}

/** A reason's short label; "(your limit)" when the user's own limit decided it. */
export function reasonLabel(reason) {
  const base = baseLabel(reason.condition ?? reason, reason.topic, reason.value);
  return reason.mine ? t("%@ (your limit)", base) : base;
}

/** What an official weather warning is about, from the backend ("wind", "thunderstorm", "rain", "snow", "fog" or "other"). */
const WARNING_TOPICS = {
  wind: [key("Wind warning"), key("An official wind warning is out for this place.")],
  thunderstorm: [key("Thunderstorm warning"), key("An official thunderstorm warning is out for this place.")],
  rain: [key("Rain warning"), key("An official rain warning is out for this place.")],
  snow: [key("Snow warning"), key("An official snow warning is out for this place.")],
  fog: [key("Fog warning"), key("An official fog warning is out for this place.")],
};

/** "Fog nearby: 300 m", "Wind nearby: 9 m/s": the water within 1 km of the launch point (Reason.nearbyLabel, app #395). */
function nearbyLabel(topic, value) {
  switch (topic) {
    case "wind": return t("Wind nearby: %@", wind(value));
    case "gusts": return t("Gusts nearby: %@", wind(value));
    case "waves": return t("Waves nearby: %@", waves(value));
    case "fog": return t("Fog nearby: %@", distance(value));
    case "heavy_rain": return t("Heavy rain nearby: %@", rain(value));
    case "hail": return t("Hail nearby");
    case "thunderstorm": return t("Thunderstorm risk nearby");
    default: return t("Rougher water nearby");
  }
}

export function baseLabel(condition, topic = null, value = null) {
  if (condition === "weather_warning" && WARNING_TOPICS[topic]) return t(WARNING_TOPICS[topic][0]);
  if (condition === "nearby_water") return nearbyLabel(topic, value);
  return {
    lake_warning: t("DWD storm warning"), lake_strong_wind: t("DWD strong-wind warning"), single_cold: t("Single in cold water"),
    freezing_water: t("Near-freezing water"), weather_warning: t("Weather warning"), wind: t("Wind"), gusts: t("Gusts"),
    waves: t("Waves"), fog: t("Fog"), heavy_rain: t("Heavy rain"), hail: t("Hail"), thunderstorm: t("Thunderstorm risk"),
    ice: t("Ice"), daylight: t("Sun down"), twilight: t("Sunset soon"), sunset_soon: t("Sunset soon"), cold_water: t("Very cold water"),
    cool_water: t("Cold-water shock possible"), shipping_stopped: t("Shipping stopped"), high_water: t("High water"),
    current: t("Strong current"), lake_lowered: t("Lake lowered"), lake_drained: t("Lake drained"),
  // A reason newer than this page (testdata/reasons.json): never its raw name.
  }[condition] ?? t("Other condition");
}

/** "Water near Aken" in the page's language (Lake.title). */
export const lakeTitle = (name) => (name?.startsWith("Water near ") ? t("Water near %@", name.slice("Water near ".length)) : name);

/** A reason's sentence for an hour; "sunrise or sunset in this hour" says which, and when. */
/**
 * For a "nearby_water" reason whose thing the launch point also has as a reason: one sentence with
 * both places (ForecastHour.nearbyWithLaunchPoint); null otherwise, or when a value is missing.
 */
export function nearbyWithLaunchPoint(reason, hour) {
  if (reason.condition !== "nearby_water" || !reason.topic) return null;
  const own = (hour?.reasons ?? []).find((r) => r.condition === reason.topic);
  if (!own) return null;
  const v = reason.value;
  const at = { fog: hour.visibilityM, wind: hour.windSpeedMs, gusts: hour.windGustMs, waves: hour.waveHeightM, heavy_rain: hour.precipitationMm }[reason.topic];
  const has = at != null && v != null;
  let text = null;
  switch (reason.topic) {
    case "fog": if (has) text = t("Fog: visibility %@ at the launch point, only %@ within 1 km.", distance(at), distance(v)); break;
    case "wind": if (has) text = t("Wind %@ at the launch point, up to %@ within 1 km.", wind(at), wind(v)); break;
    case "gusts": if (has) text = t("Gusts %@ at the launch point, up to %@ within 1 km.", wind(at), wind(v)); break;
    case "waves": if (has) text = t("Waves %@ at the launch point, up to %@ within 1 km.", waves(at), waves(v)); break;
    case "heavy_rain": if (has) text = t("Heavy rain: %@ in the hour at the launch point, up to %@ within 1 km.", rain(at), rain(v)); break;
    case "thunderstorm": text = t("Thunderstorms are possible at the launch point and within 1 km of it."); break;
    case "hail": text = t("Hail is forecast at the launch point and within 1 km of it."); break;
  }
  if (text == null) return null;
  return own.mine ? `${text} ${t("You set this limit yourself.")}` : text;
}

export function hourExplanation(forecast, reason, hour, _now = new Date()) {
  const both = nearbyWithLaunchPoint(reason, hour);
  if (both) return both;
  const days = sunDaysOf(forecast);
  if (DAYLIGHT_REASONS.includes(reason.condition) && days.length) {
    // "Now" in the last hour: one line, the count down is at the sun (owner's pick E, 20 Nov 2026).
    if (reason.condition === "sunset_soon") return t("Be back ashore by sunset.");
    const start = Date.parse(hour.time);
    const parts = daylightParts(start, days);
    if (parts.length > 1) {
      // The light from the change on is the one the 48-hour table shows: never better than the
      // hour's own weather, and at the hour's end held to the next hour's (pick B), so the line
      // never says "good to row" above a red table (owner, 1 Dec 2026). ClubForecast.explanation.
      const floor = weatherLight(hour);
      const next = weatherLight((forecast.hours ?? []).find((x) => Date.parse(x.time) === start + 3600e3));
      const rank = { green: 0, amber: 1, red: 2 };
      const worst = (...lights) => lights.reduce((w, l) => (rank[l] > rank[w] ? l : w), "green");
      return parts.slice(1).map((p) => {
        const shown = worst(p.light, floor, p.to >= start + 3600e3 ? next : "green");
        if (p.light === "green") {
          if (shown === "red") return t("Sunrise at %@, but stay ashore after it too.", time(new Date(p.from)));
          if (shown === "amber") return t("Sunrise at %@: row with care from then.", time(new Date(p.from)));
          return t("Sunrise at %@: good to row from then.", time(new Date(p.from)));
        }
        if (p.light === "red") return t("Sunset at %@: stay ashore from then.", time(new Date(p.from)));
        if (shown === "red") return t("Sunset at %@: back ashore by then.", time(new Date(p.from + SUNSET_WINDOW_MS)));
        return t("Sunset at %@: row with care from %@.", time(new Date(p.from + SUNSET_WINDOW_MS)), time(new Date(p.from)));
      }).join(" ");
    }
    const set = days.map((d) => d.sunset).sort((a, b) => a - b).find((x) => x > start);
    if (parts[0]?.light === "amber" && set != null) return t("Sunset at %@: back ashore by then.", time(new Date(set)));
  }
  const text = reasonExplanation(reason.condition, reason.light, reason.topic, reason.value);
  return reason.mine ? `${text} ${t("You set this limit yourself.")}` : text;
}

/** A note under the reasons: a value within the user's own limit but above the app's (Reason.noteText). */
export function noteText(note) {
  if (note.condition === "cold_margin") {
    return t("Cold water: the app lowers its wind and gust limits by %@ below %@. Your own limits stay as you set them, so take extra care.", wind(COLD.marginMs), temperature(COLD.waterC));
  }
  return t("%@: above the app's usual limit for %@, within yours. Take extra care.", baseLabel(note.condition), boatInSentence(selectedBoat()));
}

/** For the Why line: what the water within 1 km is like, with its worst value (Reason.nearbyExplanation). */
function nearbyExplanation(topic, value) {
  switch (topic) {
    case "wind": return t("Wind within 1 km of the launch point reaches %@.", wind(value));
    case "gusts": return t("Gusts within 1 km of the launch point reach %@.", wind(value));
    case "waves": return t("Waves within 1 km of the launch point reach %@.", waves(value));
    case "fog": return t("Fog within 1 km of the launch point: visibility %@.", distance(value));
    case "heavy_rain": return t("Heavy rain within 1 km of the launch point: %@ in the hour.", rain(value));
    case "thunderstorm": return t("Thunderstorms are possible within 1 km of the launch point.");
    case "hail": return t("Hail is forecast within 1 km of the launch point.");
    default: return t("Within 1 km of the launch point the water is worse than at the launch point itself, so the light counts it too.");
  }
}

export function reasonExplanation(condition, light, topic = null, value = null) {
  if (condition === "weather_warning" && WARNING_TOPICS[topic]) return t(WARNING_TOPICS[topic][1]);
  switch (condition) {
    case "lake_warning": return t("DWD has issued a storm warning for the lake; where the lake has storm lights, they flash 90 times a minute.");
    case "lake_strong_wind": return t("DWD has issued a strong-wind warning for the lake; where the lake has storm lights, they flash 40 times a minute.");
    case "single_cold": return t("In a single, row with a coach boat or a partner boat while the water is this cold.");
    case "freezing_water": return t("The water is below %@. You are strongly advised not to go out, at least not in a small boat.", temperature(4));
    case "weather_warning": return t("An official weather warning is out for this place.");
    case "wind": return t("Mean wind is above the limit.");
    case "gusts": return t("Gusts are above the limit.");
    case "waves": return t("Waves at the launch point are too high.");
    case "fog": return t("Fog: visibility is poor.");
    case "heavy_rain": return t("Heavy rain of %@ or more in the hour.", rain(4));
    case "hail": return t("Hail is forecast with a thunderstorm.");
    case "thunderstorm": return t("Thunderstorms are possible.");
    case "ice": return light === "red" ? t("Ice on the lake is likely (estimate).") : t("Thin ice at the shore or drift ice is possible (estimate).");
    case "daylight": return t("Row in daylight only."); // One line; the sun line gives the sunrise (decision 0066)
    case "twilight":
    case "sunset_soon": return t("The last hour before sunset: back ashore by sunset.");
    case "nearby_water": return nearbyExplanation(topic, value);
    case "cold_water": return t("Very cold water, below %@: wear a life jacket, stay near the shore and row with a second boat nearby.", temperature(10));
    case "cool_water": return t("Water is below %@: a capsize can cause cold-water shock. We advise a life jacket.", temperature(15));
    case "shipping_stopped": return t("The river is above the gauge's shipping mark: even motor ships stay in.");
    case "high_water": return t("The river is at or above the shipping mark I or mean high water: strong current, flotsam and flooded banks.");
    case "current": return t("The current is strong (from the nearest gauge).");
    case "lake_lowered": return t("The lake is let down for the winter: shallows, and a long way to the water.");
    case "lake_drained": return t("The lake is let down for the winter: too little water at the club to row.");
    default: return t("A condition this version of the app does not know yet. Updating the app shows what it is.");
  }
}

/**
 * Frost, black ice, thaw, heat or cold: shown in the warnings card but left out
 * of the rowing light (DWDWarning.isInfoOnly; backend forecast.py INFO_ONLY_WORDS).
 */
const INFO_ONLY_WORDS = ["FROST", "GLÄTTE", "GLATT", "TAUWETTER", "HITZE", "KÄLTE", "UV"];
const SLIPPERY_WORDS = ["FROST", "GLÄTTE", "GLATT"];
const eventHas = (w, words) => w.kind !== "lake" && words.some((word) => (w.event ?? "").toUpperCase().includes(word));
export const warningInfoOnly = (w) => eventHas(w, INFO_ONLY_WORDS);
/** Frost or black ice: the jetty and the boat area can be slippery. */
export const warningSlippery = (w) => eventHas(w, SLIPPERY_WORDS);

/** The badge's short text and full advice for what cold water calls for (ColdWaterKit). */
export function coldWaterText(kit) {
  return {
    lifeJacket: [t("Life jacket on"), t("Cold water: a capsize can cause cold-water shock. Wear a life jacket and clothes that keep you warm when wet.")],
    partnerBoat: [t("Life jacket on · with partner boat"), t("Very cold water, below %@: wear a life jacket, stay near the shore and row a single only with a coach boat or a partner boat.", temperature(10))],
    nearShore: [t("Life jacket on · stay near shore"), t("Very cold water, below %@: wear a life jacket, stay near the shore and row with a second boat nearby.", temperature(10))],
  }[kit];
}

/** The blue badge under the rowing light: what to bring, not a warning (ColdWaterBadge).
 * Words only, wrapping rather than shortening; the ≈ sits on the water value (owner's pick A4, 12 Nov 2026). */
export function coldWaterBadge(kit, estimated) {
  const [title, advice] = coldWaterText(kit);
  return `<button class="kit" data-tile="waterTemperature" title="${h(estimated ? t("Estimated: %@", advice) : advice)}">${icon("life-buoy")}<span>${h(title)}</span></button>`;
}

export const flag = (code) => String.fromCodePoint(...[...(code ?? "de").toUpperCase()].map((c) => 0x1f1a5 + c.charCodeAt(0)));

export function setTitle(text) {
  document.title = text ? `${text} · Row Frog` : "Row Frog";
}

// ---- Small pieces, as in the app ---------------------------------------------------

/**
 * The rowing light as a dot; green turns grey on an old forecast. With `halves` ({ start, end },
 * hourHalves) an hour in which the daylight light changes shows half and half (TrafficLightDot).
 */
export function dot(light, size = 14, stale = false, halves = null) {
  if (halves && !stale) {
    return `<span class="dot split ${h(halves.start)}-${h(halves.end)}" style="--s:${size}px;--l:var(--${h(halves.start)});--r:var(--${h(halves.end)})" aria-hidden="true"></span>`;
  }
  return `<span class="dot ${h(shownLight(light, stale))}" style="--s:${size}px" aria-hidden="true"></span>`;
}

/** The weather symbol for an hour, coloured like the app's multicolour symbols. */
export function skySymbol(hour, cls = "", kind = sky(hour.weatherCode)) {
  const [name, colour] = skyIcon(kind, hour.sunUp === false);
  return `<span class="sky ${colour} ${cls}" title="${h(t(SKY_TITLES[kind]))}">${skyArt(name)}</span>`;
}

export const CONDITION_ICONS = {
  temperature: "thermometer", feelsLike: "thermometer-figure", humidity: "humidity", pressure: "gauge", wind: "wind", waves: "waves",
  waterTemperature: "thermometer-waves", precipitation: "cloud-rain", visibility: "binoculars", cloudCover: "cloud",
  thunderstorm: "cloud-lightning", uvIndex: "sun-alert", ice: "snowflake", daylight: "sun-horizon", warning: "triangle-alert",
  current: "circle-arrow-right", waterLevel: "arrow-down-to-line",
};

export function conditionIcon(condition) {
  return `<span class="cond ${condition}">${icon(CONDITION_ICONS[condition] ?? "info")}</span>`;
}

/** A card with an uppercase caption and an icon, like Card in the app. */
export function card(title, iconName, body, { legend = null, id = "", cls = "" } = {}) {
  return `<section class="card ${cls}" ${id ? `id="${id}"` : ""}>
    <header class="card-title">${icon(iconName)}<span>${h(title)}</span>
      ${legend ? `<button class="info" data-legend="${legend}" aria-label="${h(t("What the symbols mean"))}">${icon("info")}</button>` : ""}</header>
    ${body}</section>`;
}

/**
 * A coloured bar with a dot where the value sits (ScaleBar). The dot stays inside the bar, as in the app
 * (offset fraction x (width - dot)): centred on the bar's end it stuck out half a dot, so a bar with its
 * dot at either end looked longer than the others (owner, 13 Nov 2026).
 */
export function scaleBar(fraction, colours) {
  const f = Math.min(1, Math.max(0, fraction ?? 0));
  return `<span class="scale" style="--bar:linear-gradient(90deg, ${colours.join(", ")})"><span class="knob" style="left:calc((100% - 11px) * ${+f.toFixed(4)})"></span></span>`;
}

/** Colour zones from a list of [start, colour] (ScaleBar with zones). */
export function zoneBar(fraction, zones) {
  const stops = zones.map(([start, colour], i) => {
    const end = i + 1 < zones.length ? zones[i + 1][0] : 1;
    return `${colour} ${start * 100}% ${end * 100}%`;
  });
  return scaleBar(fraction, stops);
}

/** The symbol marking a club on a map: a house for the home base, else a rower (LocationStore.markSymbol). */
export const markIcon = (clubId) => (clubId != null && store.clubs[0]?.id === clubId ? "house" : "rower");

/** The blue round pin with the club's symbol, as on the launch point map. */
export const clubPin = (L, mark) => L.divIcon({ className: "pin", html: icon(mark), iconSize: [30, 30], iconAnchor: [15, 15] });

export const C = { blue: "var(--blue)", teal: "var(--teal)", green: "var(--green)", orange: "var(--orange)", red: "var(--red)", yellow: "var(--yellow)", purple: "var(--purple)" };

/**
 * The wind's compass dial as the app's WindDial: ticks round the edge (longer every 90°), on the large one
 * N E S W and the unit, an arrow right across the dial pointing where the wind blows to, the speed inside.
 */
export function windDial(hour, big = false) {
  if (hour.windFromDeg == null) return "";
  const n = big ? 72 : 36;
  const long = big ? 18 : 9;
  const ticks = Array.from({ length: n }, (_, i) => {
    const a = (i / n) * 2 * Math.PI;
    const inner = 50 - (i % long === 0 ? 8 : 4.5);
    const p = (r) => `${(50 + r * Math.sin(a)).toFixed(2)} ${(50 - r * Math.cos(a)).toFixed(2)}`;
    return `<path d="M${p(inner)}L${p(50)}" class="${i % long === 0 ? "long" : ""}" />`;
  }).join("");
  const letters = big ? [["N", 50, 15], ["E", 85, 50], ["S", 50, 85], ["W", 15, 50]]
    .map(([l, x, y]) => `<text x="${x}" y="${y}" class="letter">${l}</text>`).join("") : "";
  const w = big ? 3 : 2.5;
  const hub = big
    ? `<text x="50" y="49" class="speed">${h(windNumber(hour.windSpeedMs))}</text><text x="50" y="62" class="unit">${h(windUnit())}</text>`
    : `<text x="50" y="51" class="speed">${h(windNumber(hour.windSpeedMs))}</text>`;
  return `<svg class="dial ${big ? "big" : ""}" viewBox="-2 -2 104 104" aria-hidden="true"><g class="ticks">${ticks}</g>${letters}
    <g transform="rotate(${hour.windFromDeg + 180} 50 50)"><rect x="${50 - w / 2}" y="7" width="${w}" height="86" rx="${w / 2}" class="needle" /><path d="M50 ${big ? -1 : 0}l${big ? 6 : 7} ${big ? 11 : 12}h-${big ? 12 : 14}z" class="needle" /></g>
    <circle cx="50" cy="50" r="22" class="hub" />${hub}</svg>`;
}

export function sparkBars(values) {
  const top = Math.max(1, ...values);
  return `<span class="spark">${values.map((v) => `<span style="height:${Math.max(6, (v / top) * 100)}%" class="${v >= 0.1 ? "wet" : ""}"></span>`).join("")}</span>`;
}

export function levelSegments(level) {
  const colours = [C.green, C.orange, C.red];
  return `<span class="levels">${colours.map((c, i) => `<span style="height:${40 + i * 30}%;background:${i < level ? c : "var(--fill)"}"></span>`).join("")}</span>`;
}

/**
 * A condition's graphic, the same on its tile and at the top of its own page
 * (the app's tile graphics). Daylight draws its sun path where it is shown; ice has none.
 */
export function conditionGraphic(condition, forecast, hour) {
  const warm = [C.blue, C.teal, C.green, C.orange, C.red];
  switch (condition) {
    case "temperature": return scaleBar(((hour.temperatureC ?? 0) + 10) / 45, warm);
    case "feelsLike": return scaleBar(((hour.apparentTemperatureC ?? 0) + 10) / 45, warm);
    case "wind": return windDial(hour);
    case "waves": {
      // The limits for the boat: amber and red zones up to a third past red.
      const limits = currentLimits();
      const [amber, red] = [limits.value("waveAmber"), limits.value("waveRed")];
      const top = (red * 4) / 3;
      return zoneBar((hour.waveHeightM ?? 0) / top, [[0, C.green], [amber / top, C.orange], [red / top, C.red]]);
    }
    case "waterTemperature": {
      const water = forecast.waterTemperature;
      // Blues for cold water: it calls for a life jacket, not a warning colour.
      return water ? zoneBar(water.celsius / 25, [[0, "var(--deep-water)"], [0.16, "var(--kit)"], [0.4, "var(--kit-light)"], [0.6, C.green]]) : "";
    }
    case "precipitation": {
      const i = Math.max(0, forecast.hours.findIndex((x) => x.time === hour.time));
      return sparkBars(forecast.hours.slice(i, i + 8).map((x) => x.precipitationMm ?? 0));
    }
    case "thunderstorm": {
      const light = lightFor(hour, REASONS.thunderstorm);
      return levelSegments(light === "red" ? 3 : light === "amber" ? 2 : 1);
    }
    case "visibility": {
      const f = Math.log10(Math.max(hour.visibilityM ?? 40000, 100) / 100) / Math.log10(400);
      return zoneBar(f, [[0, C.red], [0.27, C.orange], [0.384, C.green]]);
    }
    case "cloudCover": return cloudBig(hour);
    case "humidity":
      return `<span class="humid">${filledIcon("droplet", hour.humidityPct, 2.5, 22, "drop")}${hour.temperatureC != null && hour.dewPointC != null ? dewGap(hour.temperatureC, hour.dewPointC) : ""}</span>`;
    case "pressure": {
      const change = pressureChange(forecast.hours, hour);
      return pressureGauge(hour.pressureHpa, change == null ? null : pressureTrend(change));
    }
    case "uvIndex": return scaleBar((hour.uvIndex ?? 0) / 11, [C.green, C.yellow, C.orange, C.red, C.purple]);
    default: return "";
  }
}

/** Air temperature and dew point as two dots with the gap between them (DewGap): mist when they touch. */
export function dewGap(air, dewPoint) {
  const gap = air - dewPoint;
  // 0–8 degrees of gap across the bar.
  const offset = (Math.min(Math.max(gap, 0), 8) / 8) * 34;
  return `<span class="dewgap"><small>${num(Math.round(unitChange("temperature", gap)))}°</small>
    <span class="track"><i class="dew"></i><i class="air" style="left:${offset}px"></i></span></span>`;
}

export function cloudLayers(hour) {
  if (hour.cloudCoverHighPct == null) return "";
  const rows = [[t("H"), hour.cloudCoverHighPct], [t("M"), hour.cloudCoverMidPct], [t("L"), hour.cloudCoverLowPct]];
  return `<span class="layers">${rows.map(([name, pct]) => `<span><small>${h(name)}</small><span class="track"><span style="width:${pct ?? 0}%"></span></span></span>`).join("")}</span>`;
}

/**
 * An outlined icon filled from the bottom to `pct` (the humidity drop, the
 * cloud cover); `top` and `bottom` are where the shape starts and ends in its 24-unit box.
 */
export function filledIcon(name, pct, top, bottom, cls) {
  const shape = iconShape(name);
  const level = bottom - ((bottom - top) * Math.min(100, Math.max(0, pct ?? 0))) / 100;
  const id = `fill-${name}`;
  return `<svg class="filled ${cls}" viewBox="0 0 24 24" aria-hidden="true"><defs><clipPath id="${id}"><rect x="0" y="${level.toFixed(2)}" width="24" height="24" /></clipPath></defs>
    <g class="fill" clip-path="url(#${id})">${shape}</g><g class="outline">${shape}</g></svg>`;
}

/** The cloud filling with the cover and the three layers beside it. */
export const cloudBig = (hour) => `<span class="cloud-big">${filledIcon("cloud", hour.cloudCoverPct, 3, 19, "cloudy")}${cloudLayers(hour)}</span>`;

export function pressureGauge(hpa, trend) {
  // 960 hPa at the left end of the arc, 1060 hPa at the right.
  const angle = -120 + Math.min(1, Math.max(0, ((hpa ?? 1013) - 960) / 100)) * 240;
  const arrow = trend === "Rising" ? "arrow-up" : trend === "Falling" ? "arrow-up" : null;
  return `<span class="gauge"><span class="needle" style="transform:rotate(${angle}deg)"></span>
    ${arrow ? `<span class="trend ${trend === "Falling" ? "down" : ""}">${icon(arrow)}</span>` : `<span class="trend">=</span>`}</span>`;
}

/** The sun's path over the day with the sun at `at` (SunPath). */
/** Hours of the day (0–24) of a time on the lakes' clock. */
function clockHours(value) {
  const parts = intl(Intl.DateTimeFormat, "en-GB", { timeZone: ZONE, hour: "numeric", minute: "numeric", hourCycle: "h23" }).formatToParts(new Date(value));
  const part = (type) => Number(parts.find((x) => x.type === type)?.value ?? 0);
  return part("hour") + part("minute") / 60;
}

let sunPaths = 0;

/**
 * The day's sun path as in the Weather app (SunPath / SunPathGraph): the
 * whole 24 hours, bright above the horizon and faint below it, with the sun
 * where it is at `at`, by day or by night.
 */
export function sunPath(sunrise, sunset, at, width = 64, height = 32) {
  const rise = clockHours(sunrise);
  const down = clockHours(sunset);
  const noon = (rise + down) / 2;
  const lineWidth = height >= 48 ? 3 : 2;
  // Sun height through the day, 0 at sunrise and sunset; noon touches the top, midnight the bottom.
  const sunHeight = (hr) => Math.cos((2 * Math.PI * (hr - noon)) / 24) - Math.cos((2 * Math.PI * (down - noon)) / 24);
  const top = sunHeight(noon);
  const bottom = sunHeight(noon + 12);
  const inset = lineWidth * 2 + 2;
  const y = (hr) => ((top - sunHeight(hr)) / (top - bottom)) * (height - 2 * inset) + inset;
  const x = (hr) => (hr / 24) * width;
  const points = Array.from({ length: 97 }, (_, i) => `${x(i / 4).toFixed(1)},${y(i / 4).toFixed(1)}`).join(" ");
  const horizon = y(rise);
  const now = clockHours(at);
  const r = lineWidth * 2 + 1;
  const id = `sun${++sunPaths}`;
  return `<svg class="sunpath" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" aria-hidden="true">
    <defs><clipPath id="${id}-day"><rect width="${width}" height="${horizon}" /></clipPath>
      <clipPath id="${id}-night"><rect y="${horizon}" width="${width}" height="${height - horizon}" /></clipPath></defs>
    <polyline class="day" points="${points}" clip-path="url(#${id}-day)" stroke-width="${lineWidth}" />
    <polyline class="night" points="${points}" clip-path="url(#${id}-night)" stroke-width="${Math.max(1, lineWidth - 1)}" />
    <line x1="0" y1="${horizon}" x2="${width}" y2="${horizon}" />
    <circle cx="${x(now).toFixed(1)}" cy="${y(now).toFixed(1)}" r="${r}" /></svg>`;
}


// ---- Maps ----------------------------------------------------------------------------

let leaflet = null;

/** Leaflet (in vendor/) with OpenStreetMap's tiles, loaded only when a launch point is shown. */
export function loadLeaflet() {
  leaflet ??= new Promise((resolve, reject) => {
    const css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = new URL("vendor/leaflet/leaflet.css", import.meta.url).href;
    document.head.append(css);
    const script = document.createElement("script");
    script.src = new URL("vendor/leaflet/leaflet.js", import.meta.url).href;
    script.onload = () => resolve(window.L);
    script.onerror = reject;
    document.head.append(script);
  });
  return leaflet;
}

// ---- Sheets ------------------------------------------------------------------------

/**
 * A menu that opens at the button that asked for it, as a SwiftUI Menu does:
 * no title and no Done; a tap outside or Escape closes it. It opens below the
 * button, or above it when the button sits in the lower half of the window.
 */
export function openMenu(anchor, body, wire) {
  document.querySelector("dialog.sheet")?.remove();
  const dialog = document.createElement("dialog");
  dialog.className = "sheet menu";
  dialog.innerHTML = `<div class="sheet-body">${body}</div>`;
  document.body.append(dialog);
  dialog.addEventListener("click", (e) => e.target === dialog && dialog.close());
  dialog.addEventListener("close", () => dialog.remove());
  wire?.(dialog);
  // Focus on the sheet itself, not its first button: no focus ring on ✕ or "Cancel" as it opens (keyboard Tab still goes on from here).
  dialog.autofocus = true;
  dialog.showModal();
  const place = () => {
    const at = anchor?.isConnected ? anchor.getBoundingClientRect() : null;
    if (!at) return;
    const width = dialog.offsetWidth;
    dialog.style.left = `${Math.max(12, Math.min(at.left, innerWidth - width - 12))}px`;
    if (at.top + at.height / 2 > innerHeight / 2) {
      dialog.style.top = "auto";
      dialog.style.bottom = `${innerHeight - at.top + 8}px`;
      dialog.style.maxHeight = `${at.top - 20}px`;
    } else {
      dialog.style.bottom = "auto";
      dialog.style.top = `${at.bottom + 8}px`;
      dialog.style.maxHeight = `${innerHeight - at.bottom - 20}px`;
    }
  };
  place();
  addEventListener("resize", place);
  dialog.addEventListener("close", () => removeEventListener("resize", place));
}

/**
 * Closes a screen or sheet that is only looked at: the round X at the top left, as iOS 26's close role in the app
 * (CloseButton.swift; owner's pick A, 12 Nov 2026). attrs adds the button's own id or class; href makes it a link.
 */
export function closeX(attrs = `class="link close-x"`, href = null) {
  const inner = `aria-label="${h(t("Close"))}">${icon("x")}`;
  return href ? `<a ${attrs} href="${h(href)}" ${inner}</a>` : `<button ${attrs} ${inner}</button>`;
}

export function openSheet(title, body, wire) {
  document.querySelector("dialog.sheet")?.remove();
  const dialog = document.createElement("dialog");
  dialog.className = "sheet";
  // The round X at the top left, as the app's sheets (owner's pick A, 12 Nov 2026, docs/decisions/0023).
  dialog.innerHTML = `<header>${closeX('class="done close-x"')}<strong>${h(title)}</strong></header><div class="sheet-body">${body}</div>`;
  document.body.append(dialog);
  dialog.querySelector(".done").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => e.target === dialog && dialog.close());
  dialog.addEventListener("close", () => dialog.remove());
  wire?.(dialog);
  // Focus on the sheet itself, not its first button: no focus ring on ✕ or "Cancel" as it opens (keyboard Tab still goes on from here).
  dialog.autofocus = true;
  dialog.showModal();
}

// ---- Notes every page shows --------------------------------------------------------

export const adviceOnly = () => `<p class="advice">${icon("user-round-search")}<span>${h(t("Advice only. You decide whether to go out. When in doubt, ask experienced rowers or stay ashore."))}</span></p>`;

/** Build number and commit of this website, as the app's Settings > About (BuildInfo.swift);
 * scripts/build_web.py stamps the real ones into this line, so keep it exactly as it is. */
export const BUILD = { build: "1", commit: "dev" };

/**
 * Whether the website on the server is a newer build than the code running here. A Home Screen
 * web app left open kept its old JavaScript after a deploy, reading new data with old code until
 * it was closed (stale copies audit #16, 12 Dec 2026). A build from the source (dev) never counts.
 */
export function newerBuild(found, running = BUILD) {
  return Boolean(found?.commit) && running.commit !== "dev" && found.commit !== running.commit;
}

/** How often coming back to the page asks the server for its build: at most every 10 minutes. */
export const BUILD_CHECK_GAP = 10 * 60 * 1000;
let buildCheckedAt = 0;

/**
 * On coming back: the server's build (version.json), at most every 10 minutes; true when it is
 * newer than this page's, so the page loads again. `fetchJSON` for the tests.
 */
export async function serverHasNewerBuild(now = Date.now(), fetchJSON = async () => (await fetch(new URL("version.json", import.meta.url), { cache: "no-cache" })).json()) {
  if (now - buildCheckedAt < BUILD_CHECK_GAP) return false;
  buildCheckedAt = now;
  try {
    return newerBuild(await fetchJSON());
  } catch {
    return false;
  }
}

export function footerLinks() {
  return `<footer class="links">
    <a href="/impressum/">${h(t("Legal notice"))}</a> · <a href="/privacy/">${h(t("Privacy"))}</a> · <a href="/credits/">${h(t("Data sources"))}</a>
    · <span class="build">Build ${h(BUILD.build)} · ${h(BUILD.commit)}</span>
  </footer>`;
}


// ---- Conditions (Condition in the app) --------------------------------------------

/** The tiles of Current conditions, in order (Condition.tileOrder). */
export const TILE_ORDER = ["temperature", "feelsLike", "wind", "waves", "waterTemperature", "ice", "precipitation", "thunderstorm", "visibility", "cloudCover", "humidity", "pressure", "uvIndex", "daylight"];

/** Each condition's icon key, title, unit and explanation. */
export function conditionTexts() {
  const r = (c, title, unitText, text) => [c, title, unitText, text];
  return {
    temperature: r("temperature", t("Air temperature"), unitSymbol("temperature"), t("Air temperature at 2 m.")),
    feelsLike: r("feelsLike", t("Feels like"), unitSymbol("temperature"), t("How warm or cold it feels on the water. Wind makes it feel colder (wind chill); humid air and sun make it feel warmer (heat index).")),
    humidity: r("humidity", t("Humidity"), "%", t("Relative humidity. The dew point is the temperature at which the air turns to mist or dew.")),
    pressure: r("pressure", t("Air pressure"), unitSymbol("pressure"), t("Air pressure at sea level and where it goes in the next 3 hours. Falling fast often means wind and rain ahead.")),
    wind: r("wind", t("Wind and gusts"), windUnit(), t("Mean wind – strongest gust, in %@. The arrow points where the wind blows to, as do the arrows above the wind chart.", windUnit())),
    waves: r("waves", t("Waves"), unitSymbol("waves"), t("Estimated wave height at the launch point, from wind and open water upwind.")),
    waterTemperature: r("waterTemperature", t("Water temperature"), unitSymbol("temperature"), t("Latest lake measurement. Below %@, extra care; below %@, cold water.", temperature(15), temperature(10))),
    precipitation: r("precipitation", t("Precipitation"), unitSymbol("rain"), t("What falls in the hour (rain, drizzle, snow, hail) and how much, in %@. Hail comes with thunderstorms.", unitSymbol("rain"))),
    visibility: r("visibility", t("Visibility"), unitSymbol("distance"), t("How far you can see. Fog below %@ is amber, below %@ red.", distance(1000), distance(500))),
    cloudCover: r("cloudCover", t("Cloud cover"), "%", t("Share of the sky covered by cloud.")),
    thunderstorm: r("thunderstorm", t("Thunderstorm risk"), "", t("Estimated from the forecast. Official thunderstorm warnings for the place appear under the warnings.")),
    uvIndex: r("uvIndex", t("UV index"), "", t("How strong the sun's UV light is (WHO scale). From 3, protect your skin and eyes; the water reflects extra UV.")),
    ice: r("ice", t("Ice cover"), "", t("Estimated from the last weeks' frost and the water temperature, and on larger lakes checked against the Copernicus satellite ice map when clouds allow. Likely ice turns the light red, possible ice at the shore or drift ice amber. Never go onto the ice because of this app.")),
    daylight: r("daylight", t("Daylight"), "", t("Rowing is only advised while the sun is up. The last hour before sunset is amber, the dark red; an hour in which the light changes shows its dot half and half.")),
  };
}

/** The ice tile's second line. */
/** "Satellite, Today: open water" or "Satellite, Mon 20 Jan: 60 % ice" (IceSatellite.summary). */
export function iceSatelliteSummary(satellite) {
  if (!satellite?.date) return null;
  const day = dayLabel(satellite.date);
  return satellite.iceShare < 0.1 ? t("Satellite, %@: open water", day) : t("Satellite, %@: %@ %% ice", day, num(satellite.iceShare * 100));
}

export function iceDetail(ice) {
  if (ice.thicknessCm > 0) return t("About %@ cm, estimated", num(ice.thicknessCm));
  if (ice.satellite && (ice.basis === "satellite" || ice.basis === "model")) return iceSatelliteSummary(ice.satellite);
  if (ice.basis === "season") return t("No ice this time of year");
  if (ice.basis === "measured") return t("Water %@, too warm for ice", temperature(ice.waterTemperatureC, 1));
  if (ice.basis === "model") return ice.status === "edges" ? t("Bays and harbours first") : t("Estimated from frost");
  return t("Check the lake yourself");
}
