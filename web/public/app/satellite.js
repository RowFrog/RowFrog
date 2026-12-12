// The Sentinel-2 pictures of a lake (SatellitePicture.swift): the card on a
// club page with the choice of picture, the layers drawn over it and their
// legend, and the picture full screen with zoom and pan.

import { t, tk, num, locale, intl } from "./i18n.js";
import { icon } from "./icons.js";
import { API, key } from "./logic.js";
import { store, getJSON, h, dayLabel, windNumber, openSheet, savingData, mapLimits, temperature, boatControl, closeX } from "./shared.js";
import { tip, paceTips } from "./tour.js";
import { hourIndex, gridEdges, coldShore, stripes, stripesFall, waterKind, shouldSplit } from "./lake.js";
import { viewForMap, rasterCanvas, layerLegend, mapBoatNote, kitBadge, COLD_SHORE, COLOUR_OPACITY } from "./lakeview.js";
import { loadLandWind, landWind } from "./weathermap.js";
import { SPACING, BLEND_M, arrowLength, arrowLines, windArrows } from "./windarrows.js";

/** What can be drawn over the picture: shore, clubs and routes, then as on the lake view; ice last. */
const LAYERS = [
  { id: "shore", title: key("Shore"), icon: "signature" },
  { id: "clubs", title: key("Clubs"), icon: "map-pin" },
  { id: "routes", title: key("Routes"), icon: "route" },
  { id: "light", title: key("Rowing light"), icon: "siren", water: true },
  { id: "wind", title: key("Wind"), icon: "wind" },
  { id: "waves", title: key("Waves"), icon: "waves", water: true },
  { id: "ice", title: key("Ice map"), icon: "snowflake" },
];

const KINDS = [["latest", key("Latest")], ["mostlyClear", key("Mostly clear")], ["clearest", key("Clearest")]];

/** Waves and rowing light both colour the water, so only one is on at a time. */
export function toggleLayer(on, id) {
  if (on.includes(id)) return on.filter((x) => x !== id);
  const water = LAYERS.find((l) => l.id === id)?.water;
  return [...on.filter((x) => !(water && LAYERS.find((l) => l.id === x)?.water)), id];
}

/** Everything drawn over a lake's picture redraws when a layer is switched. */
const redraws = new Set();

function switchLayer(id) {
  store.satLayers = toggleLayer(store.satLayers, id);
  for (const badge of document.querySelectorAll(".sat-kit")) badge.style.display = shoreOn() ? "" : "none";
  for (const f of redraws) f();
}

/**
 * Each lake's list of passes, kept for half an hour as the app's SatelliteStore keeps it for the run:
 * the club page draws its cards twice (kept forecast, then the new one), and each drawing asked again
 * (web profile after app #723, 29 Nov 2026). Cards asking at once share one download. A lake without
 * pictures (404, rivers: the club's square is asked for then) stays known as such; another failure is
 * forgotten, so the next drawing tries again.
 */
const metas = new Map();
function loadMeta(lakeId) {
  const kept = metas.get(lakeId);
  if (kept && Date.now() - kept.at < 30 * 60 * 1000) return kept.meta;
  const meta = getJSON(`lakes/${encodeURIComponent(lakeId)}/satellite`);
  metas.set(lakeId, { at: Date.now(), meta });
  meta.catch((error) => error?.status !== 404 && metas.get(lakeId)?.meta === meta && metas.delete(lakeId));
  return meta;
}

/** Coming back renews a lake's passes with its lake view (refreshOnReturn, SatelliteStore.refresh). */
export const forgetPasses = (id) => metas.delete(id);

/** The lake's pictures and its lake view (for the layers). */
async function loadLake(lakeId) {
  const meta = await loadMeta(lakeId);
  const view = lakeId.startsWith("club-") ? null : await viewForMap(lakeId).catch(() => null);
  return { lakeId, meta, view, kinds: pictureKinds(meta) };
}

/** The pictures to pick from, one per day: a clearest pass from the latest day is the latest picture (SatellitePicture.kinds). */
export function pictureKinds(meta) {
  const dates = new Set();
  return KINDS.filter(([k]) => {
    const shot = meta[k];
    if (!shot?.image || dates.has(shot.date)) return false;
    dates.add(shot.date);
    return true;
  });
}

/** From this share of cloud over the club and around it, the card opens on the clearest picture (SatellitePicture.coveredFrom). */
export const COVERED_FROM = 0.9;

/**
 * The picture a card opens on (SatellitePicture.startKind): the clearest when the latest is covered
 * over the club's 2 x 2 km (else over the whole lake) and the clearest is another pass, otherwise the first
 * to pick. The latest stays one tap away (owner 12 Nov 2026, docs/decisions/0024).
 */
export function startKind(meta, kinds, clubId) {
  const first = kinds[0]?.[0];
  const { latest, clearest } = meta;
  if (!latest || !clearest?.image || clearest.date === latest.date) return first;
  const cloud = latest.clubCloud?.[clubId] ?? latest.lakeCloud ?? 0;
  return cloud >= COVERED_FROM && kinds.some(([k]) => k === "clearest") ? "clearest" : first;
}

/** The layers with something to show on this lake. */
function available(lake) {
  const { view, meta } = lake;
  return LAYERS.filter(({ id }) => {
    if (id === "shore") return view != null;
    if (id === "clubs") return view?.clubs?.length > 0;
    if (id === "routes") return store.routes.some((r) => r.lakeId === lake.lakeId && r.points.length > 1);
    if (id === "ice") return meta.ice?.image != null && meta.ice.bbox?.length === 4;
    return view?.hours?.length > 0;
  });
}

/**
 * The picture's frame, short (SatellitePicture.frameKey): it changes when the
 * frame does (a small water shown wider, a corrected outline), so a copy kept
 * for the same day but the old frame never shows under the new shore line.
 */
export function frameKey(meta) {
  const { bbox, width, height } = meta ?? {};
  if (!bbox || width == null || height == null) return null;
  const text = `${bbox.map((v) => v.toFixed(5)).join(",")}|${width}x${height}`;
  // FNV-1a, as the app, so both name the same frame alike.
  let hash = 2166136261;
  for (const byte of new TextEncoder().encode(text)) hash = Math.imul(hash ^ byte, 16777619) >>> 0;
  return hash.toString(16).padStart(8, "0");
}

/**
 * The day for a picture's address, with its content mark ("v") where there is one
 * (as the app's Shot.addressDay): a pass drawn again for the same day gets a new
 * address, so no kept copy shows beside the new caption and "i" (7 Dec 2026).
 */
export const addressDay = (shot) => (shot.v ? `${shot.date}-${shot.v}` : shot.date);

/** A file's address; the day it shows and the picture's frame (as the app's `d` and `f`) keep kept copies and caches from showing an older one under the same name. */
export function fileUrl(lake, file, date) {
  const query = new URLSearchParams();
  if (date) query.set("d", date);
  const frame = frameKey(lake.meta);
  if (frame) query.set("f", frame);
  const search = query.toString();
  return `${API}/lakes/${encodeURIComponent(lake.lakeId)}/${file.split("/").map(encodeURIComponent).join("/")}${search ? `?${search}` : ""}`;
}

/**
 * The Copernicus notice in the page's language, as the app's SatelliteCaption.credit: the API sends
 * the English notice; German shows BKG's German wording of it ("Enthält veränderte Copernicus
 * Sentinel-Daten [Jahr]"). Any other text shows as sent.
 */
export function satelliteCredit(attribution) {
  const english = "Contains modified Copernicus Sentinel data ";
  if (typeof attribution !== "string" || !attribution.startsWith(english)) return attribution ?? "";
  return t("Contains modified Copernicus Sentinel data %@", attribution.slice(english.length));
}

function caption(lake, shot) {
  const { meta } = lake;
  const cloud = (shot.lakeCloud ?? 0) * 100;
  // A grey area (the pass's strip ended inside the frame): the "i" is filled and blue and
  // explains it first, as the app's SatelliteCaption (owner 21 Nov 2026, decision 0056).
  const gap = (shot.gap ?? 0) > 0;
  const ice = store.satLayers.includes("ice") && available(lake).some((l) => l.id === "ice");
  // The first line is always two lines high, so the picture above keeps its size when switching between
  // pictures whose line wraps and whose doesn't (SatelliteCaption, reservesSpace; owner 12 Nov 2026).
  // As the app's caption: the line and the info button on one row, the button at its end; the credit
  // under it in caption size, 2 px below (SatelliteCaption: VStack spacing 2, footnote and caption2).
  return `<div class="sat-caption"><p class="sub small sat-line"><span>${h(overLake(lake) ? (cloud < 1 ? t("%@ · lake free of cloud", dayLabel(shot.date)) : t("%@ · lake %@%% cloudy", dayLabel(shot.date), num(cloud))) : (cloud < 1 ? t("%@ · no cloud", dayLabel(shot.date)) : t("%@ · %@%% cloudy", dayLabel(shot.date), num(cloud))))}</span><button class="link sub sat-why${gap ? " has-gap" : ""}" data-sat-why${gap ? ` data-gap-day="${h(dayLabel(shot.date))}"` : ""} aria-label="${h(gap ? t("Grey area") : t("Why only every few days?"))}">${icon(gap ? "info-fill" : "info")}</button></p>
    ${ice ? `<p class="sub small">${h(t("Satellite ice map, %@", dayLabel(meta.ice.date)))}</p>` : ""}
    <p class="sub sat-credit">${h(satelliteCredit(meta.attribution))}${ice && meta.ice.attribution ? ` · ${h(meta.ice.attribution)}` : ""}</p></div>`;
}

/**
 * The legend and the layer switches. The full view has the club page's boat button beside the
 * legend while a layer coloured for the boat is on (owner's pick B, 5 Nov 2026).
 */
function chips(lake, boat = false) {
  const on = store.satLayers;
  const forBoat = boat && ["light", "waves", "shore"].some((l) => on.includes(l));
  return `<div class="chips"><button class="chip" data-sat-legend aria-label="${h(t("Legend"))}">${icon("list")}</button>${forBoat ? `<span class="chip-boat">${boatControl.html()}</span>` : ""}
    ${available(lake).map((l) => `<button class="chip ${on.includes(l.id) ? "on" : ""}" data-layer="${l.id}" aria-pressed="${on.includes(l.id)}">${icon(l.icon)} ${h(t(l.title))}</button>`).join("")}</div>`;
}

/**
 * "Latest, 3 Nov" | "Clearest, 27 Oct"; with three pictures just "Latest", as the grey line below names
 * the day (SatelliteKindPicker.label).
 */
export function kindLabel(lake, kind, label) {
  // "Fast klar" with three pictures: the sky's "Überwiegend klar" does not fit its third (the app's "Mostly clear (picture)").
  if (lake.kinds.length > 2) return kind === "mostlyClear" ? tk("Mostly clear", "Mostly clear (picture)") : t(label);
  const date = lake.meta[kind]?.date;
  const day = date ? intl(Intl.DateTimeFormat, locale(), { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${date}T12:00:00Z`)) : "";
  return { latest: t("Latest, %@", day), mostlyClear: t("Mostly clear, %@", day), clearest: t("Clearest, %@", day) }[kind];
}

function kindPicker(lake, kind) {
  if (lake.kinds.length < 2) return "";
  return `<div class="segmented">${lake.kinds.map(([k, label]) => `<button data-kind="${k}" class="${k === kind ? "on" : ""}">${h(kindLabel(lake, k, label))}</button>`).join("")}</div>`;
}

function wireControls(el, lake, setKind) {
  el.querySelectorAll("[data-kind]").forEach((b) => b.addEventListener("click", () => setKind(b.dataset.kind)));
  el.querySelectorAll("[data-layer]").forEach((b) => b.addEventListener("click", () => switchLayer(b.dataset.layer)));
  el.querySelector("[data-sat-legend]")?.addEventListener("click", () => openSheet(t("Legend"), legend(lake)));
  el.querySelectorAll("[data-sat-why]").forEach((b) => b.addEventListener("click", () => {
    const sentinel = `<p>${h(t("Sentinel-2 photographs each lake from about 800 km up, every 2 to 5 days in the late morning, as its two satellites circle the Earth. It takes pictures in daylight like a camera and cannot see through clouds, so the latest picture may be cloudy and the clearest one older."))}</p>`;
    const day = b.dataset.gapDay;
    if (!day) return openSheet(t("Why only every few days?"), sentinel);
    openSheet(t("Grey area"), `<p>${h(t("On %@ the satellite photographed only part of this view: its strip of pictures ended here. The grey area is not in this picture, and the cloud share counts only the part it photographed.", day))}</p>${sentinel}`);
  }));
}

/** The picture with an empty layer for the overlay, which is drawn once its size is known. */
/** A lake's picture covers the lake; a river section's or a club place's ("club-<id>") the area around the club. */
const overLake = (lake) => !lake.lakeId.startsWith("club-") && waterKind(lake.view) === "lake";

const pictureHtml = (lake, shot) => `<img data-picture="${h(fileUrl(lake, shot.image, addressDay(shot)))}" alt="${h(overLake(lake) ? t("Satellite picture of the lake") : t("Satellite picture of the water around the club"))}" draggable="false"><div class="sat-over"></div>`;

/**
 * The pictures loaded this visit, by address, as local copies: switching
 * between the latest, mostly clear and clearest picture shows them again
 * without asking the server, as the app keeps them in its cache folder.
 * A failed load is tried twice more, then forgotten so the next try asks again.
 */
const pictures = new Map();
function loadPicture(url) {
  let kept = pictures.get(url);
  if (!kept) {
    kept = (async () => {
      for (const wait of [0, 1500, 4000]) {
        if (wait) await new Promise((done) => setTimeout(done, wait));
        try {
          const response = await fetch(url, { cache: wait ? "reload" : "default" });
          if (response.ok) return URL.createObjectURL(await response.blob());
        } catch {
          // Offline for a moment, or the server didn't answer: try again.
        }
      }
      throw new Error(`picture ${url}`);
    })();
    kept.catch(() => pictures.delete(url));
    pictures.set(url, kept);
  }
  return kept;
}

/** Fills the pictures in `root` from the local copies; one that can't be loaded offers to try again. */
function showPictures(root) {
  for (const img of root.querySelectorAll("img[data-picture]")) {
    const url = img.dataset.picture;
    img.parentElement.querySelector(".sat-retry")?.remove();
    loadPicture(url).then((src) => {
      img.src = src;
    }, () => {
      if (!img.isConnected) return;
      img.insertAdjacentHTML("afterend", `<button class="sat-retry">${icon("rotate-ccw")}<span>${h(t("The picture could not be loaded."))}</span><span class="link">${h(t("Try again"))}</span></button>`);
      img.parentElement.querySelector(".sat-retry").addEventListener("click", (e) => {
        e.stopPropagation();
        showPictures(img.parentElement);
      });
    });
  }
}

/** The lake view's life-jacket badge in the picture's corner while the water is cold, as on the lake map
 * (SatelliteColdBadge); it explains the blue shore, so it shows only with the shore line. */
const coldBadge = (lake) => (lake.view ? kitBadge(lake.view).replace('class="kit"', `class="kit sat-kit"${shoreOn() ? "" : ' style="display:none"'}`) : "");
const shoreOn = () => store.satLayers.includes("shore");

/** The cold water's shore colour, if the water is cold (the lake view's blue shore). */
const shoreCold = (view) => (view ? coldShore(view.shoreWaterC, mapLimits()) : null);

// ---- The card --------------------------------------------------------------------------

/**
 * "Satellite picture" on a club page: the latest picture, the mostly clear
 * and clearest ones to pick, the layers, and a tap for full screen. The
 * card stays hidden when the lake has no picture.
 */
export async function satelliteCard(box, lakeId, clubId, changed) {
  let lake;
  try {
    // Water without an outline (rivers) has no lake picture, only the 4 x 3 km
    // around the club, "club-<id>" (LocationPageView.satelliteID).
    lake = await loadLake(lakeId).catch(() => loadLake(`club-${clubId}`));
  } catch {
    return;
  }
  if (!lake.kinds.length || !box.isConnected) return;
  const { meta } = lake;
  let kind = startKind(meta, lake.kinds, clubId);
  const show = () => {
    const shot = meta[kind];
    // Saving data: the picture loads only when tapped (SatellitePictureStore.mayDownload).
    if (savingData() && !tapped.has(lakeId)) {
      box.innerHTML = `<header class="card-title">${icon("earth")}<span>${h(t("Satellite picture"))}</span></header>
        <button class="picture tap-to-load" style="aspect-ratio:${meta.width}/${meta.height}">${icon("circle-arrow-down")}<span>${h(t("Tap to load the picture"))}</span><small>${h(t("Saving data: satellite pictures load only when asked for."))}</small></button>
        <p class="sub small">${h(satelliteCredit(meta.attribution))}</p>`;
      box.querySelector(".tap-to-load").addEventListener("click", () => {
        tapped.add(lakeId);
        show();
      });
      changed?.();
      return;
    }
    box.innerHTML = `<header class="card-title">${icon("earth")}<span>${h(t("Satellite picture"))}</span></header>
      ${tip("satellite")}
      ${kindPicker(lake, kind)}
      <div class="picture" role="button" tabindex="0" aria-label="${h(t("Satellite picture"))}" data-ratio="${meta.width / meta.height}" style="aspect-ratio:${meta.width}/${meta.height}">${pictureHtml(lake, shot)}${coldBadge(lake)}</div>
      ${caption(lake, shot)}
      ${chips(lake)}`;
    // Drawn after the page: its tip still waits its turn (paceTips).
    paceTips(box.closest("main"));
    const picture = box.querySelector(".picture");
    showPictures(picture);
    const open = () => openSatelliteScreen(lake, clubId, kind, (k) => { kind = k; show(); });
    picture.addEventListener("click", open);
    picture.addEventListener("keydown", (e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), open()));
    wireControls(box, lake, (k) => { kind = k; show(); });
    watchSize(picture, () => drawOver(picture, lake, shot, clubId));
    changed?.();
  };
  redraws.add(function redraw() {
    if (!box.isConnected) return redraws.delete(redraw);
    show();
  });
  box.hidden = false;
  show();
}

/** Lakes whose picture was tapped to load while saving data, for this visit. */
const tapped = new Set();

const sizeWatch = new WeakMap();

/** Draws again whenever the picture changes size (the page or window is resized, the device turns). */
function watchSize(el, draw) {
  sizeWatch.get(el)?.disconnect();
  let last = "";
  const watch = new ResizeObserver(() => {
    const size = `${el.clientWidth}x${el.clientHeight}`;
    if (size !== last && el.clientWidth) {
      last = size;
      draw();
    }
  });
  watch.observe(el);
  sizeWatch.set(el, watch);
}

// ---- What is drawn over the picture -------------------------------------------------------

let clipCount = 0;
let measure = null;

function textWidth(text) {
  measure ??= document.createElement("canvas").getContext("2d");
  measure.font = "600 11px -apple-system, system-ui, sans-serif";
  return measure.measureText(text).width;
}

function drawOver(el, lake, shot, clubId) {
  const layer = el.querySelector(".sat-over");
  if (!layer) return;
  layer.innerHTML = overlaySvg(lake, shot, clubId, el.clientWidth, el.clientHeight);
  placeBadge(el, lake, el.clientWidth, el.clientHeight);
  const again = () => el.isConnected && drawOver(el, lake, shot, clubId);
  whenLandWind(lake, again);
  if (store.satLayers.includes("wind")) whenBrightness(fileUrl(lake, shot.image, addressDay(shot)), again);
}

const gridCentre = (view) => {
  const e = gridEdges(view.grid);
  return { lat: (e.north + e.south) / 2, lon: (e.west + e.east) / 2 };
};

/** Loads the weather map's wind for the arrows on land once the wind is on, and draws again when it is in. */
function whenLandWind(lake, redraw) {
  if (!lake.view || !store.satLayers.includes("wind")) return;
  // Once loaded, every drawing has it; only those drawn while it loads draw again.
  if (lake.landLoaded) return;
  lake.landWind ??= loadLandWind(gridCentre(lake.view)).catch(() => {}).then(() => {
    lake.landLoaded = true;
  });
  lake.landWind.then(redraw);
}

/**
 * Shore, clubs, routes, wind, the coloured water and the ice map in the
 * picture's own lon/lat box, sized in screen pixels (SatelliteOverlay). With
 * `screen` ({ size: [width, height] at zoom 1, zoom, x, y: where the picture's
 * corner sits}) it is drawn on the screen above a zoomed picture, `w` × `hgt`
 * being the screen, so lines, marks and names keep their size.
 */
export function overlaySvg(lake, shot, clubId, w, hgt, screen = null) {
  const { meta, view } = lake;
  const on = new Set(store.satLayers.filter((id) => available(lake).some((l) => l.id === id)));
  const box = meta.bbox;
  if (!on.size || box?.length !== 4 || !w || !hgt) return "";
  const { size: [fw, fh] = [w, hgt], zoom = 1, x: ox = 0, y: oy = 0 } = screen ?? {};
  const pt = (lon, lat) => [((lon - box[0]) / (box[2] - box[0])) * fw * zoom + ox, ((box[3] - lat) / (box[3] - box[1])) * fh * zoom + oy];
  const f = (v) => v.toFixed(1);
  const ringsPath = () => view.outline.filter((r) => r.length > 1).map((r) => `M${r.map(([lon, lat]) => pt(lon, lat).map(f).join(" ")).join("L")}Z`).join("");
  const parts = [];
  if (on.has("ice")) {
    const ice = meta.ice.bbox;
    const [x0, y0] = pt(ice[0], ice[3]);
    const [x1, y1] = pt(ice[2], ice[1]);
    parts.push(`<image href="${fileUrl(lake, meta.ice.image, addressDay(meta.ice))}" x="${f(x0)}" y="${f(y0)}" width="${f(x1 - x0)}" height="${f(y1 - y0)}" preserveAspectRatio="none" style="image-rendering:pixelated"/>`);
  }
  const hour = view?.hours?.length ? view.hours[hourIndex(view)] : null;
  const fill = ["light", "waves"].find((x) => on.has(x));
  if (fill && hour) {
    // The lake view's squares for the hour now, clipped to the shore.
    const id = `sat-clip-${++clipCount}`;
    const g = gridEdges(view.grid);
    const [x0, y0] = pt(g.west, g.north);
    const [x1, y1] = pt(g.east, g.south);
    parts.push(`<clipPath id="${id}"><path d="${ringsPath()}" clip-rule="evenodd"/></clipPath>
      <image href="${rasterUrl(view, hour, fill)}" x="${f(x0)}" y="${f(y0)}" width="${f(x1 - x0)}" height="${f(y1 - y0)}" preserveAspectRatio="none" opacity="${COLOUR_OPACITY}" clip-path="url(#${id})"/>`);
    // Darkness or an official warning for the whole lake: stripes, as on the lake map.
    if (fill === "light") parts.push(stripeSvg(stripes(hour.lakeWide), w, hgt, id, stripesFall(view.outline)));
  }
  // Wind under the lines and marks, so shore, routes and clubs stay on top.
  if (on.has("wind") && hour) parts.push(windSvg(view, hour, box, [fw, fh], zoom, [ox, oy], [w, hgt], brightnessOf(fileUrl(lake, shot.image, addressDay(shot)))));
  if (on.has("shore")) {
    // Over mostly white cloud the shore is dark with a light edge, over a clear lake light with a dark edge.
    // Cold water: the lake view's blue shore, with an edge that stands out from dark water (white) or from cloud (dark).
    const cloudy = (shot.lakeCloud ?? 0) >= 0.5;
    const cold = shoreCold(view);
    const [edge, core] = cold
      ? [cloudy ? "rgba(0,0,0,.7)" : "rgba(255,255,255,.9)", COLD_SHORE[cold]]
      : cloudy ? ["rgba(255,255,255,.85)", "rgb(13,31,77)"] : ["rgba(0,0,0,.7)", "#fff"];
    const width = cold === "cold" ? 2.2 : 1.5;
    const d = ringsPath();
    parts.push(`<g fill="none" stroke-linejoin="round"><path d="${d}" stroke="${edge}" stroke-width="${width + 2}"/><path d="${d}" stroke="${core}" stroke-width="${width}"/></g>`);
  }
  if (on.has("routes")) {
    const d = store.routes.filter((r) => r.lakeId === lake.lakeId && r.points.length > 1)
      .map((r) => `M${r.points.map((p) => pt(p.lon, p.lat).map(f).join(" ")).join("L")}`).join("");
    parts.push(`<g fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="${d}" stroke="rgba(0,0,0,.6)" stroke-width="4"/><path d="${d}" stroke="#ffcc00" stroke-width="2.5"/></g>`);
  }
  if (on.has("clubs")) parts.push(clubMarks(view, pt, clubId, w, hgt));
  return `<svg viewBox="0 0 ${f(w)} ${f(hgt)}" width="${f(w)}" height="${f(hgt)}" aria-hidden="true">${parts.join("")}</svg>`;
}

/**
 * Diagonal stripes over the screen, clipped to the shore, while the whole lake
 * is red (grey squares, red stripes) or amber, as on the lake map.
 */
export function stripeSvg(kind, w, hgt, clipId, fall = false) {
  if (!kind) return "";
  const red = kind === "red";
  const gap = red ? 8 : 14;
  let d = "";
  const [y0, y1] = fall ? [0, hgt] : [hgt, 0];
  for (let x = -hgt; x < w; x += gap) d += `M${x.toFixed(1)} ${y0.toFixed(1)}L${(x + hgt).toFixed(1)} ${y1.toFixed(1)}`;
  return `<path d="${d}" fill="none" stroke="${red ? "rgba(255,59,48,.75)" : "rgba(255,149,0,.8)"}" stroke-width="${red ? 1.5 : 1.2}" clip-path="url(#${clipId})"/>`;
}

/**
 * The life-jacket badge in the first corner (top left, top right, bottom left,
 * bottom right) where it covers neither the shore line nor the water; if none
 * is free, just the symbol, where it covers least (BadgePlacement).
 */
function placeBadge(container, lake, w, hgt, screen = null) {
  const badge = container.querySelector(".sat-kit");
  const box = lake.meta.bbox;
  if (!badge || badge.style.display === "none" || !lake.view || box?.length !== 4 || !w) return;
  const { size: [fw, fh] = [w, hgt], zoom = 1, x: ox = 0, y: oy = 0 } = screen ?? {};
  const shore = lake.view.outline.map((r) => r.map(([lon, lat]) => [((lon - box[0]) / (box[2] - box[0])) * fw * zoom + ox, ((box[3] - lat) / (box[3] - box[1])) * fh * zoom + oy]));
  badge.classList.remove("compact");
  const full = [badge.offsetWidth, badge.offsetHeight];
  const place = badgeCorner(shore, w, hgt, full, [full[1], full[1]]);
  badge.classList.toggle("compact", place.compact);
  badge.dataset.corner = place.corner;
}

const BADGE_INSET = 8;
const CORNERS = ["top-left", "top-right", "bottom-left", "bottom-right"];

/** Where the badge goes: `shore` rings in screen points, `full` and `compact` badge sizes [w, h]. */
export function badgeCorner(shore, w, hgt, full, compact) {
  const rect = (corner, [bw, bh]) => {
    const x = corner.endsWith("left") ? BADGE_INSET : w - BADGE_INSET - bw;
    const y = corner.startsWith("top") ? BADGE_INSET : hgt - BADGE_INSET - bh;
    return [x - 3, y - 3, x + bw + 3, y + bh + 3];
  };
  const free = CORNERS.find((c) => overlap(rect(c, full), shore) === 0);
  if (free) return { corner: free, compact: false };
  let best = CORNERS[0];
  for (const c of CORNERS) if (overlap(rect(c, compact), shore) < overlap(rect(best, compact), shore)) best = c;
  return { corner: best, compact: true };
}

/** Points of the shore (every 3 px) inside the rectangle, or 1 when it sits on open water. */
function overlap([x0, y0, x1, y1], shore) {
  let hits = 0;
  for (const ring of shore) {
    if (ring.length < 2) continue;
    ring.forEach((a, i) => {
      const b = ring[(i + 1) % ring.length];
      const steps = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 3));
      for (let k = 0; k <= steps; k++) {
        const x = a[0] + ((b[0] - a[0]) * k) / steps;
        const y = a[1] + ((b[1] - a[1]) * k) / steps;
        if (x >= x0 && x <= x1 && y >= y0 && y <= y1) hits++;
      }
    });
  }
  if (!hits && insideShore([(x0 + x1) / 2, (y0 + y1) / 2], shore)) return 1;
  return hits;
}

/** Even-odd, so islands count as land. */
function insideShore([px, py], shore) {
  let inside = false;
  for (const ring of shore) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [ax, ay] = ring[i];
      const [bx, by] = ring[j];
      if (ay > py !== by > py && px < ((bx - ax) * (py - ay)) / (by - ay) + ax) inside = !inside;
    }
  }
  return inside;
}

/** The hour's coloured water as a picture, kept while the hour is shown, as the full view draws it on every move. */
const rasters = new WeakMap();
function rasterUrl(view, hour, fill) {
  const kept = rasters.get(hour) ?? {};
  kept[fill] ??= rasterCanvas(view, hour, fill).toDataURL();
  rasters.set(hour, kept);
  return kept[fill];
}

/**
 * How bright each part of a shown picture is, shrunk to a grey grid 128
 * pixels on its long side, to tell white cloud (and snow) from dark water and
 * land under each mark (PictureBrightness); null until loaded, or when the
 * picture can't be read. `brightnessReady` draws again once it is in.
 */
const brightness = new Map();
function brightnessOf(url) {
  const kept = brightness.get(url);
  if (kept) return kept.map;
  const entry = { map: null, ready: null };
  brightness.set(url, entry);
  entry.ready = new Promise((done) => {
    const img = new Image();
    img.onload = () => {
      try {
        const scale = 128 / Math.max(img.naturalWidth, img.naturalHeight);
        const width = Math.max(1, Math.round(img.naturalWidth * scale));
        const height = Math.max(1, Math.round(img.naturalHeight * scale));
        const ctx = Object.assign(document.createElement("canvas"), { width, height }).getContext("2d", { willReadFrequently: true });
        ctx.drawImage(img, 0, 0, width, height);
        const rgba = ctx.getImageData(0, 0, width, height).data;
        const values = new Uint8Array(width * height);
        for (let i = 0; i < values.length; i++) values[i] = 0.299 * rgba[i * 4] + 0.587 * rgba[i * 4 + 1] + 0.114 * rgba[i * 4 + 2];
        entry.map = { width, height, values };
      } catch {
        // A picture that can't be read: arrows stay white.
      }
      done();
    };
    img.onerror = done;
    // The local copy is the page's own, so its pixels can be read.
    loadPicture(url).then((src) => {
      img.src = src;
    }, done);
  });
  return null;
}

/** Draws again once the shown picture's brightness is in, if it wasn't when drawn. */
function whenBrightness(url, redraw) {
  const entry = brightness.get(url);
  if (entry && !entry.map) entry.ready.then(() => entry.map && redraw());
}

/** Whether the picture is mostly white (mean over 0.5) within `radius` of a point, all in shares of the picture. */
export function isBright({ width, height, values }, x, y, radius) {
  const clampTo = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
  const x0 = clampTo(Math.floor((x - radius) * width), 0, width - 1);
  const x1 = clampTo(Math.floor((x + radius) * width), x0, width - 1);
  const y0 = clampTo(Math.floor((y - radius) * height), 0, height - 1);
  const y1 = clampTo(Math.floor((y + radius) * height), y0, height - 1);
  let sum = 0;
  let count = 0;
  for (let row = y0; row <= y1; row++) {
    for (let column = x0; column <= x1; column++) {
      sum += values[row * width + column];
      count++;
    }
  }
  return sum / (count * 255) > 0.5;
}

/**
 * The wind arrows as on the lake map: an even grid over the whole picture,
 * more arrows as it zooms in, the same size on screen. On the water the wind
 * is worked out between the lake's forecast points, on land it is the weather
 * map's. The arrow nearest each forecast point carries its speed
 * (SatelliteWind). The picture is `size` at zoom 1, its corner at `offset` on
 * a screen of `visible`. Each arrow and number is white with a dark edge, or
 * black with a white edge where the picture under it is white (cloud, snow),
 * judged from `brightness`.
 */
function windSvg(view, hour, box, [fw, fh], zoom, [ox, oy], [w, hgt], brightnessShown) {
  const f = (v) => v.toFixed(1);
  const point = (lon, lat) => [((lon - box[0]) / (box[2] - box[0])) * fw, ((box[3] - lat) / (box[3] - box[1])) * fh];
  const samples = view.points.flatMap((p, i) => {
    const wnd = hour.wind[i];
    if (wnd?.fromDeg == null || wnd.speedMs == null) return [];
    const [x, y] = point(p.lon, p.lat);
    return [{ x, y, towardDeg: (wnd.fromDeg + 180) % 360, speedMs: wnd.speedMs }];
  });
  const rings = view.outline.filter((r) => r.length > 2).map((r) => r.map(([lon, lat]) => point(lon, lat)));
  // The part of the picture on screen, in its own pixels; arrows stay on the picture.
  const area = [Math.max(-ox / zoom, 0), Math.max(-oy / zoom, 0), Math.min((w - ox) / zoom, fw), Math.min((hgt - oy) / zoom, fh)];
  const fromLand = landWind(gridCentre(view), hour.time);
  const widthM = (box[2] - box[0]) * 111320 * Math.cos((((box[1] + box[3]) / 2) * Math.PI) / 180);
  const spacing = SPACING / zoom;
  const arrows = windArrows({
    area, spacing, rings, samples, blend: (BLEND_M / widthM) * fw,
    land: fromLand && (([x, y]) => fromLand({ lat: box[3] - (y / fh) * (box[3] - box[1]), lon: box[0] + (x / fw) * (box[2] - box[0]) })),
  });
  const screen = (x, y) => [x * zoom + ox, y * zoom + oy];
  // Whether the picture is white under a point of the picture, within `reach` screen pixels.
  const bright = (x, y, reach) => brightnessShown != null && isBright(brightnessShown, x / fw, y / fh, reach / zoom / Math.max(fw, fh));
  const colours = (light) => (light ? ["rgba(255,255,255,.9)", "#000"] : ["rgba(0,0,0,.6)", "#fff"]);
  const out = [];
  for (const light of [false, true]) {
    const d = arrows.filter((a) => bright(a.x, a.y, arrowLength(a.speedMs) / 2) === light)
      .flatMap((a) => arrowLines(...screen(a.x, a.y), a.towardDeg, arrowLength(a.speedMs)))
      .map(([from, to]) => `M${f(from[0])} ${f(from[1])}L${f(to[0])} ${f(to[1])}`).join("");
    const [edge, core] = colours(light);
    if (d) out.push(`<g fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="${d}" stroke="${edge}" stroke-width="3.5"/><path d="${d}" stroke="${core}" stroke-width="2"/></g>`);
  }
  // Each forecast point's speed, at the tail of the arrow nearest it, with a
  // halo in the edge colour so it reads on cloud and on dark water alike.
  const labels = samples.flatMap((s) => {
    let best = null;
    let bestD = spacing * spacing;
    for (const a of arrows) {
      const d = (a.x - s.x) ** 2 + (a.y - s.y) ** 2;
      if (d <= bestD) {
        best = a;
        bestD = d;
      }
    }
    if (!best) return [];
    const r = (best.towardDeg * Math.PI) / 180;
    const half = arrowLength(best.speedMs) / 2 + 6;
    const [dx, dy] = [-Math.sin(r) * half, Math.cos(r) * half];
    const [x, y] = screen(best.x, best.y);
    const [edge, core] = colours(bright(best.x + dx / zoom, best.y + dy / zoom, 6));
    return [`<text x="${f(x + dx)}" y="${f(y + dy)}" style="fill:${core};stroke:${edge}">${h(windNumber(s.speedMs))}</text>`];
  });
  return `${out.join("")}<g class="sat-wind">${labels.join("")}</g>`;
}

/**
 * As on the lake view: a grey round mark per club, the page's club blue (with
 * a house for the home base). Names go right, left, above or below the mark,
 * wherever they touch no other; with no room the mark stays alone.
 */
/** The clubs whose marks show apart from their launch point now, so they join again only under 40 px. */
const splitClubs = new Set();

function clubMarks(view, pt, clubId, w, hgt) {
  // Zoomed in until a club's own place is 48 px from its launch point, its mark moves there and oars mark a set launch point (ClubMarks).
  const oars = [];
  const marks = view.clubs.map((club) => {
    const launch = pt(club.launchPoint.lon, club.launchPoint.lat);
    if (!club.clubhouse) return { club, p: launch };
    const house = pt(club.clubhouse.lon, club.clubhouse.lat);
    const split = shouldSplit(Math.hypot(house[0] - launch[0], house[1] - launch[1]), splitClubs.has(club.id));
    splitClubs[split ? "add" : "delete"](club.id);
    if (!split) return { club, p: launch };
    if (club.oars !== false) oars.push({ own: club.id === clubId, p: launch });
    return { club, p: house };
  });
  const taken = [...marks, ...oars].map(({ p }) => [p[0] - 9, p[1] - 9, 18, 18]);
  const meets = (a, b) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
  const home = store.clubs[0]?.id;
  const out = [];
  // The page's club picks its name's spot first, but its mark goes on top of clubs sharing its launch point.
  const dots = [], ownDot = [];
  for (const { own, p } of oars) {
    dots.unshift(`<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="8" fill="${own ? "#007aff" : "#737373"}" stroke="#fff" stroke-width="1.5"/>
      <svg x="${(p[0] - 5.5).toFixed(1)}" y="${(p[1] - 5.5).toFixed(1)}" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">${icon("oars").replace(/^<svg[^>]*>|<\/svg>$/g, "")}</svg>`);
  }
  marks.sort((a, b) => (a.club.id === clubId ? 0 : 1) - (b.club.id === clubId ? 0 : 1) || a.p[1] - b.p[1]);
  for (const { club, p } of marks) {
    const own = club.id === clubId;
    (own ? ownDot : dots).push(`<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="9" fill="${own ? "#007aff" : "#737373"}" stroke="#fff" stroke-width="1.5"/>`);
    if (own && club.id === home) ownDot.push(`<svg x="${(p[0] - 6).toFixed(1)}" y="${(p[1] - 6).toFixed(1)}" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">${icon("house").replace(/^<svg[^>]*>|<\/svg>$/g, "")}</svg>`);
    const name = club.shortName ?? club.name ?? "";
    const lw = textWidth(name);
    const lh = 13;
    const spots = [
      [p[0] + 12, p[1] - lh / 2], [p[0] - 12 - lw, p[1] - lh / 2], [p[0] - lw / 2, p[1] - 11 - lh], [p[0] - lw / 2, p[1] + 11],
    ].map(([x, y]) => [x, y, lw, lh]);
    const spot = spots.find((r) => {
      // The pill must stay on the picture, not run off its edge.
      const inside = r[0] >= 5 && r[1] >= 2 && r[0] + r[2] <= w - 5 && r[1] + r[3] <= hgt - 2;
      return inside && !taken.some((x) => meets(x, [r[0] - 2, r[1] - 1, r[2] + 4, r[3] + 2]));
    });
    if (!spot) continue;
    taken.push(spot);
    out.push(`<rect x="${(spot[0] - 4).toFixed(1)}" y="${(spot[1] - 1).toFixed(1)}" width="${(lw + 8).toFixed(1)}" height="${lh + 2}" rx="6" fill="rgba(0,0,0,.55)"/>
      <text class="sat-name" x="${spot[0].toFixed(1)}" y="${(spot[1] + lh - 3).toFixed(1)}">${h(name)}</text>`);
  }
  return `<g>${[...dots, ...ownDot, ...out].join("")}</g>`;
}

// ---- The legend ---------------------------------------------------------------------------

function shoreRow(lake, row, line) {
  const cold = shoreCold(lake.view);
  if (!cold) return row(line("#fff"), t("Shore line: white on a clear picture, dark blue on a cloudy one"));
  return row(line(COLD_SHORE[cold]), t("Blue shore: the water is cold. Bring a life jacket; light blue below %@, deeper blue below %@.", temperature(mapLimits().value("lifeJacket")), temperature(10)));
}

function legend(lake) {
  const on = new Set(store.satLayers.filter((id) => available(lake).some((l) => l.id === id)));
  const row = (sym, text) => `<li>${sym}<span>${h(text)}</span></li>`;
  const swatch = (colour) => `<span class="swatch" style="background:${colour}"></span>`;
  const line = (colour) => `<span class="line-mark" style="background:${colour}"></span>`;
  const own = lake.view?.clubs?.some((c) => c.id === store.clubs[0]?.id) && store.clubs[0]?.id;
  let body = `<h3>${h(t("The picture"))}</h3><ul class="legend">
      ${row(icon("image"), t("A true-colour photo from the Sentinel-2 satellites, as a camera would see it from space."))}
      ${row(icon("cloud"), t("White and grey: clouds, haze, or snow and ice on the ground."))}
      ${row(`<span style="color:rgb(26,51,77)">${icon("droplet")}</span>`, t("Dark blue to black: open water."))}</ul>`;
  if (on.has("light")) {
    const hour = lake.view?.hours?.length ? lake.view.hours[hourIndex(lake.view)] : null;
    const kind = hour ? stripes(hour.lakeWide) : null;
    const stripeRow = kind === "red"
      ? row(`<span class="stripes red"></span>`, t("Grey with red stripes: the whole lake is red now (official warning or darkness)."))
      : kind === "amber" ? row(`<span class="stripes amber"></span>`, t("Amber stripes: the whole lake is amber now (the last hour before sunset, official warning).")) : "";
    body += `<h3>${h(t("Rowing light"))}</h3>${layerLegend("light")}${stripeRow ? `<ul class="legend">${stripeRow}</ul>` : ""}${mapBoatNote()}`;
  }
  if (on.has("waves")) body += `<h3>${h(t("Waves"))}</h3>${layerLegend("waves")}`;
  if (on.has("wind")) {
    body += `<h3>${h(t("Wind"))}</h3><ul class="legend">${row(icon("arrow-up-right"), t("Points where the wind blows to in the current hour, estimated between the forecast points, with more arrows as you zoom in; longer arrows mean stronger wind. The number is the wind speed at a forecast point. On land the arrows show the weather map's wind forecast for each place."))}</ul>`;
  }
  if (on.has("ice")) {
    body += `<h3>${h(t("Ice map"))}</h3><ul class="legend">
      ${row(swatch("#fff"), t("Snow-covered ice"))}${row(swatch("rgb(200,235,255)"), t("Clear ice"))}${row(swatch("rgba(0,90,200,.5)"), t("Open water"))}</ul>`;
  }
  if (on.has("shore") || on.has("routes") || on.has("clubs")) {
    body += `<h3>${h(t("Lines and marks"))}</h3><ul class="legend">
      ${on.has("shore") ? shoreRow(lake, row, line) : ""}
      ${on.has("routes") ? row(line("#ffcc00"), t("Your saved routes on this lake")) : ""}
      ${on.has("clubs") ? row(`<span class="club-mark own"></span>`, own ? t("Your home base, the club of this page") : t("The club of this page")) + row(`<span class="club-mark other"></span>`, t("Other clubs on the lake")) : ""}</ul>`;
  }
  return `${body}<p class="sub small">${h(t("Switch layers on and off with the buttons under the picture."))}</p>`;
}

// ---- Full screen ------------------------------------------------------------------------------

/**
 * The picture on its own, filling the window, with wheel or pinch to zoom,
 * drag to move, a double click or tap to zoom in or back, and the same
 * switches (SatellitePictureScreen).
 */
function openSatelliteScreen(lake, clubId, firstKind, onKind) {
  document.querySelector(".sat-full")?.remove();
  const { meta } = lake;
  const ratio = meta.width / meta.height;
  let kind = firstKind;
  const el = document.createElement("div");
  el.className = "sat-full";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", t("Satellite picture"));
  document.body.append(el);
  document.body.classList.add("locked");
  const zoom = { s: 1, x: 0, y: 0, fit: 0 };

  const close = () => {
    redraws.delete(render);
    window.removeEventListener("resize", layout);
    document.removeEventListener("keydown", keys);
    el.remove();
    document.body.classList.remove("locked");
    if (kind !== firstKind) onKind(kind);
    // The club page under the full view follows a boat picked here once the view closes.
    if (boatPicked) document.dispatchEvent(new CustomEvent("rf-boat-picked"));
  };
  const keys = (e) => e.key === "Escape" && close();

  function render() {
    if (!el.isConnected) return redraws.delete(render);
    const shot = meta[kind];
    el.innerHTML = `<header class="nav value-nav">${closeX(`class="link close-x" id="sat-done"`)}<strong class="nav-title">${h(t("Satellite picture"))}</strong><span class="spacer"></span></header>
      ${kindPicker(lake, kind)}
      <div class="sat-stage"><div class="sat-zoom">${pictureHtml(lake, shot)}<div class="sat-sharp"></div></div><div class="sat-over sat-screen"></div>${coldBadge(lake)}</div>
      <div class="sat-panel">${caption(lake, shot)}${chips(lake, !!clubId)}</div>`;
    el.querySelector("#sat-done").addEventListener("click", close);
    el.querySelector("[data-map-boat]")?.addEventListener("click", (e) => boatControl.open(e.currentTarget, () => {
      boatPicked = true;
      render();
    }));
    showPictures(el.querySelector(".sat-zoom"));
    wireControls(el, lake, (k) => { kind = k; render(); });
    wireGestures(el.querySelector(".sat-stage"));
    // Another picture or layer keeps the zoom and the place on the lake; only opening sets them.
    layout(opened ? "again" : true);
    opened = true;
  }
  let opened = false;
  let boatPicked = false;

  /** The whole picture fits at first; `fresh` also sets where it opens. */
  function layout(fresh) {
    const stage = el.querySelector(".sat-stage");
    const content = el.querySelector(".sat-zoom");
    if (!stage || !content) return;
    const W = stage.clientWidth;
    const H = stage.clientHeight;
    const fit = Math.min(W, H * ratio);
    const changed = Math.abs(fit - zoom.fit) > 0.5;
    if (changed && zoom.fit) {
      // The same spot of the picture stays in the middle when its fitted size changes.
      zoom.x = W / 2 - ((W / 2 - zoom.x) / zoom.fit) * fit;
      zoom.y = H / 2 - ((H / 2 - zoom.y) / zoom.fit) * fit;
    }
    zoom.fit = fit;
    content.style.width = `${fit}px`;
    content.style.height = `${fit / ratio}px`;
    if (fresh === true) focus(W, H, fit, fit / ratio);
    apply();
  }

  /** Opens on the saved routes on this lake, all in view; without routes on the page's club, filling the width. */
  function focus(W, H, cw, ch) {
    const box = meta.bbox;
    const pt = (lon, lat) => [((lon - box[0]) / (box[2] - box[0])) * cw, ((box[3] - lat) / (box[3] - box[1])) * ch];
    const points = store.routes.filter((r) => r.lakeId === lake.lakeId).flatMap((r) => r.points).map((p) => pt(p.lon, p.lat));
    if (points.length && store.satLayers.includes("routes")) {
      const xs = points.map((p) => p[0]);
      const ys = points.map((p) => p[1]);
      const [x0, x1, y0, y1] = [Math.min(...xs) - 24, Math.max(...xs) + 24, Math.min(...ys) - 24, Math.max(...ys) + 24];
      zoom.s = clamp(Math.min(W / (x1 - x0), H / (y1 - y0)), 1, 6);
      zoom.x = W / 2 - ((x0 + x1) / 2) * zoom.s;
      zoom.y = H / 2 - ((y0 + y1) / 2) * zoom.s;
      return;
    }
    // In a wide window, filling its width would show only a sliver of the lake: the whole picture shows instead.
    if (W > H) {
      zoom.s = 1;
      return;
    }
    const club = lake.view?.clubs?.find((c) => c.id === clubId);
    const centre = club ? pt(club.launchPoint.lon, club.launchPoint.lat) : [cw / 2, ch / 2];
    zoom.s = clamp(W / cw, 1, 6);
    zoom.x = W / 2 - centre[0] * zoom.s;
    zoom.y = H / 2 - centre[1] * zoom.s;
  }

  /** Keeps the picture in the middle while it is smaller than the window, and on screen when bigger. */
  function apply() {
    const stage = el.querySelector(".sat-stage");
    const content = el.querySelector(".sat-zoom");
    if (!stage || !content) return;
    const W = stage.clientWidth;
    const H = stage.clientHeight;
    const w = zoom.fit * zoom.s;
    const hh = (zoom.fit / ratio) * zoom.s;
    zoom.x = w <= W ? (W - w) / 2 : clamp(zoom.x, W - w, 0);
    zoom.y = hh <= H ? (H - hh) / 2 : clamp(zoom.y, H - hh, 0);
    content.style.transform = `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.s})`;
    if (!frame) frame = requestAnimationFrame(drawMarks);
  }
  let frame = 0;

  /**
   * Shore, routes, clubs and wind on the screen above the zoomed picture
   * rather than in it, so lines, marks, names and arrows stay sharp and the
   * same size when zoomed in, with more arrows, as on the lake map.
   */
  function drawMarks() {
    frame = 0;
    const stage = el.querySelector(".sat-stage");
    const over = el.querySelector(".sat-screen");
    if (!stage || !over) return;
    const screen = { size: [zoom.fit, zoom.fit / ratio], zoom: zoom.s, x: zoom.x, y: zoom.y };
    over.innerHTML = overlaySvg(lake, meta[kind], clubId, stage.clientWidth, stage.clientHeight, screen);
    placeBadge(stage, lake, stage.clientWidth, stage.clientHeight, screen);
    whenLandWind(lake, redrawMarks);
    if (store.satLayers.includes("wind")) whenBrightness(fileUrl(lake, meta[kind].image, addressDay(meta[kind])), redrawMarks);
    sharpTiles(stage);
  }

  /** Big lakes with 10 m tiles zoom until a tile pixel is two screen pixels. */
  function maxZoom() {
    const sharp = meta.sharp;
    if (!sharp || !meta[kind]?.tiles || !zoom.fit) return 6;
    return Math.max(6, (sharp.width / (zoom.fit * devicePixelRatio)) * 2);
  }

  /**
   * Big lakes: once zoomed in further than the picture is sharp, the overview
   * (the three biggest lakes), then Sentinel-2's own 10 m tiles over it; on
   * lakes without an overview all tiles at once, on those with one only the
   * tiles in sight (SharpTiles). Clear until loaded, so the picture shows meanwhile.
   */
  function sharpTiles(stage) {
    const sharp = meta.sharp;
    const shot = meta[kind];
    const layer = el.querySelector(".sat-sharp");
    if (!sharp || !shot?.tiles || !layer) return;
    const below = shot.overview ? (sharp.width * 2500) / Math.max(sharp.width, sharp.height, 1) : meta.width;
    if (zoom.fit * zoom.s * devicePixelRatio <= below * 1.1) return;
    if (shot.overview && !layer.querySelector(".overview")) layer.insertAdjacentHTML("afterbegin", `<img class="overview" src="${fileUrl(lake, shot.overview, addressDay(shot))}" alt="" draggable="false">`);
    // The part in sight, a little beyond the screen so tiles are there before they come into sight, as shares of the picture.
    const w = zoom.fit * zoom.s;
    const hh = (zoom.fit / ratio) * zoom.s;
    const view = [(-zoom.x - stage.clientWidth * 0.05) / w, (-zoom.y - stage.clientHeight * 0.05) / hh, (stage.clientWidth * 1.1 - zoom.x) / w, (stage.clientHeight * 1.1 - zoom.y) / hh];
    for (let row = 0; row < sharp.rows; row++) {
      for (let column = 0; column < sharp.columns; column++) {
        const x0 = (column * sharp.tile) / sharp.width;
        const x1 = Math.min(sharp.width, (column + 1) * sharp.tile) / sharp.width;
        const y0 = (row * sharp.tile) / sharp.height;
        const y1 = Math.min(sharp.height, (row + 1) * sharp.tile) / sharp.height;
        if (shot.overview && (x1 < view[0] || x0 > view[2] || y1 < view[1] || y0 > view[3])) continue;
        const id = `${row}-${column}`;
        if (layer.querySelector(`[data-tile="${id}"]`)) continue;
        const img = new Image();
        img.dataset.tile = id;
        img.alt = "";
        img.draggable = false;
        img.style.cssText = `left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%;opacity:0`;
        img.onload = () => (img.style.opacity = 1);
        img.src = fileUrl(lake, `${shot.tiles}/${id}.jpg`, addressDay(shot));
        layer.append(img);
      }
    }
  }
  const redrawMarks = () => el.isConnected && drawMarks();

  /** Zooms by a factor around a point of the stage. */
  function zoomAt(factor, px, py) {
    const s = clamp(zoom.s * factor, 1, maxZoom());
    zoom.x = px - ((px - zoom.x) * s) / zoom.s;
    zoom.y = py - ((py - zoom.y) * s) / zoom.s;
    zoom.s = s;
    apply();
  }

  function wireGestures(stage) {
    const pointers = new Map();
    let pinch = null;
    let lastTap = null;
    let moved = false;
    const local = (e) => {
      const r = stage.getBoundingClientRect();
      return [e.clientX - r.left, e.clientY - r.top];
    };
    stage.addEventListener("wheel", (e) => {
      e.preventDefault();
      zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.002)), ...local(e));
    }, { passive: false });
    stage.addEventListener("pointerdown", (e) => {
      stage.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, local(e));
      moved = false;
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]) };
      }
    });
    stage.addEventListener("pointermove", (e) => {
      const before = pointers.get(e.pointerId);
      if (!before) return;
      const now = local(e);
      pointers.set(e.pointerId, now);
      if (pointers.size === 2 && pinch) {
        const [a, b] = [...pointers.values()];
        const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch.d > 0) zoomAt(d / pinch.d, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
        pinch.d = d;
        moved = true;
        return;
      }
      if (Math.hypot(now[0] - before[0], now[1] - before[1]) > 0) {
        zoom.x += now[0] - before[0];
        zoom.y += now[1] - before[1];
        if (Math.abs(now[0] - before[0]) + Math.abs(now[1] - before[1]) > 1) moved = true;
        apply();
      }
    });
    const up = (e) => {
      const p = pointers.get(e.pointerId);
      pointers.delete(e.pointerId);
      if (pointers.size < 2) pinch = null;
      if (!p || moved || e.type === "pointercancel") return;
      // A double tap or click: in when the whole picture shows, otherwise back to it.
      const now = Date.now();
      if (lastTap && now - lastTap.at < 350 && Math.hypot(p[0] - lastTap.p[0], p[1] - lastTap.p[1]) < 30) {
        lastTap = null;
        if (zoom.s > 1.05) {
          zoom.s = 1;
          apply();
        } else zoomAt(2.5, ...p);
      } else lastTap = { at: now, p };
    };
    stage.addEventListener("pointerup", up);
    stage.addEventListener("pointercancel", up);
  }

  redraws.add(render);
  window.addEventListener("resize", layout);
  document.addEventListener("keydown", keys);
  render();
}

const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
