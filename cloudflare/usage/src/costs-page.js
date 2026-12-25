// The Costs page (decisions 0069, 0073, 0074, 0075): HTML, CSS and one script.
//
// The script is written here as plain functions and put into the page with
// Function.prototype.toString, so it needs no escaping and the pure helpers can be
// tested in node (cloudflare/tests/costs-page.test.mjs). Helpers must not use
// anything outside themselves except the other helpers and the constants in PAGE_CONSTANTS.

// The free limits, as in backend/rowfrog/limits.py (LIMITS and NAMES).
export const LIMITS = {
  "open-meteo": { day: 10000, month: 300000, hour: 5000, name: "Weather API (Open-Meteo)", unit: "calls" },
  copernicus: { month: 10000, name: "Satellite requests (Copernicus)", unit: "requests" },
  "copernicus-units": { month: 10000, name: "Satellite processing units (Copernicus)", unit: "units" },
  "cloudflare-workers": { day: 100000, name: "Worker requests (Cloudflare)", unit: "requests" },
  "cloudflare-d1-writes": { day: 100000, name: "D1 rows written (Cloudflare)", unit: "rows" },
  "cloudflare-d1-reads": { day: 5000000, name: "D1 rows read (Cloudflare)", unit: "rows" },
  "cloudflare-r2-writes": { month: 1000000, name: "R2 writes, class A (Cloudflare)", unit: "operations" },
  "cloudflare-r2-reads": { month: 10000000, name: "R2 reads, class B (Cloudflare)", unit: "operations" },
};
// R2's billing period starts on the 10th (Cloudflare dashboard, seen 29 Nov 2026).
export const PERIOD_START_DAY = { "cloudflare-r2-writes": 10, "cloudflare-r2-reads": 10 };

// When each limit starts again (checked 29 Nov 2026; see docs/decisions/0075).
export const RESETS = {
  "open-meteo": "reset time not published; counted per UTC day, and as any 60 minutes and 24 hours in the budget check",
  copernicus: "1st of the month",
  "copernicus-units": "1st of the month",
  "cloudflare-workers": "00:00 UTC",
  "cloudflare-d1-writes": "00:00 UTC",
  "cloudflare-d1-reads": "00:00 UTC",
  "cloudflare-r2-writes": "billing period, the 10th of each month",
  "cloudflare-r2-reads": "billing period, the 10th of each month",
};

// Open-Meteo categories by what they load: clubs, lakes, or neither.
export const CLUB_CATEGORIES = ["club-48h", "outlook", "uv", "fog-ifs", "sleet", "daily-mean", "other-models"];
export const LAKE_CATEGORIES = ["lake-views"];

// --- Pure helpers (also run in the page) --------------------------------------------------

export function fmt(n, d) {
  const digits = d || 0;
  return Number(n || 0).toLocaleString("en", { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

// The app side's kind; a Pi page (service "monitor", decision 0098) by its address: the category
// is the address's first label (monitors, monitors-rowfrog, ...), all under rowfrog.com.
export function appKind(line) {
  return line.service === "monitor" ? line.category + ".rowfrog.com" : line.category;
}

// Bytes as MB (1,000,000 bytes), one decimal; "–" when nothing was counted (lines from before decision 0098).
export function mb(n) {
  return n ? fmt(n / 1e6, 1) : "–";
}

export function esc(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

export function addDays(day, n) {
  return new Date(Date.parse(day + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10);
}

export function daysBetween(from, to) {
  return Math.round((Date.parse(to + "T00:00:00Z") - Date.parse(from + "T00:00:00Z")) / 86400000) + 1;
}

export function minusYear(day) {
  const y = Number(day.slice(0, 4)) - 1;
  const md = day.slice(5) === "02-29" ? "02-28" : day.slice(5);
  return y + "-" + md;
}

// The days of a preset, both ends included, by UTC days; `today` is YYYY-MM-DD (UTC).
export function periodRange(preset, today) {
  const y = Number(today.slice(0, 4)), m = Number(today.slice(5, 7));
  const iso = (yy, mm, dd) => new Date(Date.UTC(yy, mm - 1, dd)).toISOString().slice(0, 10);
  switch (preset) {
    case "today": return { from: today, to: today };
    case "yesterday": return { from: addDays(today, -1), to: addDays(today, -1) };
    case "7d": return { from: addDays(today, -6), to: today };
    case "month": return { from: iso(y, m, 1), to: today };
    case "lastmonth": return { from: iso(y, m - 1, 1), to: iso(y, m, 0) };
    case "3m": return { from: addDays(today, -89), to: today };
    case "12m": return { from: addDays(today, -364), to: today };
    case "winter": {
      // November to March: the one running now, else the last one.
      const start = m >= 11 ? y : m <= 3 ? y - 1 : y - 1;
      const end = iso(start + 1, 4, 0);
      return { from: iso(start, 11, 1), to: end < today ? end : today };
    }
    case "summer": {
      // April to October: the one running now, else the last one.
      const start = m >= 4 ? y : y - 1;
      const end = iso(start, 10, 31);
      return { from: iso(start, 4, 1), to: end < today ? end : today };
    }
    default: return null;
  }
}

// What to compare with: the same number of days just before, or the same days a year before.
export function compareRange(from, to, mode) {
  if (mode === "previous") {
    const n = daysBetween(from, to);
    return { from: addDays(from, -n), to: addDays(from, -1) };
  }
  if (mode === "year") return { from: minusYear(from), to: minusYear(to) };
  return null;
}

export function kindOf(line) {
  if (line.service !== "open-meteo") return "other";
  if (CLUB_CATEGORIES.includes(line.category)) return "clubs";
  if (LAKE_CATEGORIES.includes(line.category)) return "lakes";
  return "other";
}

// filters: {service, category, job, part, kind}; empty values let everything through.
export function filterLines(lines, filters) {
  const f = filters || {};
  return lines.filter((r) =>
    (!f.service || r.service === f.service) && (!f.category || r.category === f.category) && (!f.job || r.job === f.job) &&
    (!f.part || r.part === f.part) && (!f.kind || kindOf(r) === f.kind));
}

// One line per service, category, part and job over all days: counts added, points the most on one day.
export function sumLines(lines) {
  const by = new Map();
  for (const r of lines) {
    const k = [r.service, r.category, r.part, r.job].join("|");
    const m = by.get(k) || { service: r.service, category: r.category, part: r.part, job: r.job, calls: 0, requests: 0, failed: 0, offline: 0, points: 0, bytes_in: 0, bytes_out: 0, vars: new Set() };
    m.calls += r.calls || 0; m.requests += r.requests || 0; m.failed += r.failed || 0; m.offline += r.offline || 0;
    m.bytes_in += r.bytes_in || 0; m.bytes_out += r.bytes_out || 0;
    m.points = Math.max(m.points, r.points || 0);
    for (const v of String(r.variables || "").split(",")) if (v) m.vars.add(v);
    by.set(k, m);
  }
  return [...by.values()].map((m) => {
    const { vars, ...rest } = m;
    return { ...rest, variables: [...vars].sort().join(",") };
  }).sort((a, b) => a.service.localeCompare(b.service) || b.calls - a.calls || b.requests - a.requests);
}

// Open-Meteo calls by group: used/unused clubs, used/unused lakes, and the rest.
export function groups(lines) {
  const out = [
    { key: "used-clubs", name: "Used clubs", calls: 0 },
    { key: "unused-clubs", name: "Unused clubs", calls: 0 },
    { key: "used-lakes", name: "Used lakes", calls: 0 },
    { key: "unused-lakes", name: "Unused lakes", calls: 0 },
    { key: "both", name: "Clubs and lakes, not split (part all)", calls: 0 },
    { key: "other", name: "Checks and other", calls: 0 },
  ];
  const at = (k) => out.find((g) => g.key === k);
  for (const r of lines) {
    if (r.service !== "open-meteo") continue;
    const kind = kindOf(r);
    if (kind === "other") at("other").calls += r.calls;
    else if (r.part === "all") at("both").calls += r.calls;
    else at((r.part === "used" ? "used-" : "unused-") + kind).calls += r.calls;
  }
  const total = out.reduce((s, g) => s + g.calls, 0);
  return out.filter((g) => g.calls > 0).map((g) => ({ ...g, share: total ? g.calls / total : 0 }));
}

// Daily values of a service: from the budget table (the jobs' totals) or, for Cloudflare,
// from the budget check reports' "daily" figures (the newest report wins for a day).
export function dailyValues(budget, reports, service) {
  const out = {};
  if (service.startsWith("cloudflare")) {
    const sorted = (reports || []).slice().sort((a, b) => a.day.localeCompare(b.day));
    for (const r of sorted) {
      const daily = r.summary && r.summary.daily && r.summary.daily[service];
      if (daily) for (const [d, v] of Object.entries(daily)) out[d] = v;
    }
  } else {
    for (const r of budget || []) if (r.service === service) out[r.day] = (out[r.day] || 0) + r.calls;
  }
  return out;
}

// Bars for one service in [from, to]: per day, or per month (with the share of the month's limit).
export function limitBlock(values, service, from, to, per) {
  const limit = LIMITS[service];
  const days = [];
  for (let d = from; d <= to; d = addDays(d, 1)) days.push(d);
  const known = days.filter((d) => values[d] !== undefined);
  let bars;
  if (per === "month") {
    const months = [...new Set(days.map((d) => d.slice(0, 7)))];
    bars = months.map((m) => {
      const these = known.filter((d) => d.slice(0, 7) === m);
      const used = these.reduce((s, d) => s + values[d], 0);
      return { key: m, used, limit: limit.month || (limit.day ? limit.day * 30 : 0), days: these.length };
    });
  } else {
    bars = days.map((d) => ({ key: d, used: values[d], limit: limit.day || (limit.month ? limit.month / 30 : 0), days: values[d] === undefined ? 0 : 1 }));
  }
  bars = bars.map((b) => ({ ...b, share: b.used === undefined || !b.limit ? null : b.used / b.limit }));
  const busiest = known.reduce((m, d) => (values[d] > (m ? values[m] : -1) ? d : m), null);
  return { service, name: limit.name, unit: limit.unit, day: limit.day, month: limit.month, bars, busiest, busiestValue: busiest ? values[busiest] : null, known: known.length };
}

// The month so far and where it ends at the pace of the last 7 days with figures.
export function monthPace(values, today, startDay = 1) {
  // The monthly period holding today: calendar month, or e.g. R2's billing period from the 10th.
  const y = Number(today.slice(0, 4)), m = Number(today.slice(5, 7)), d = Number(today.slice(8, 10));
  const back = d >= startDay ? 0 : 1;
  const first = new Date(Date.UTC(y, m - 1 - back, startDay)).toISOString().slice(0, 10);
  const end = addDays(new Date(Date.UTC(y, m - back, startDay)).toISOString().slice(0, 10), -1);
  const days = Object.keys(values).filter((k) => k >= first && k <= today).sort();
  const soFar = days.reduce((s, k) => s + values[k], 0);
  const last7 = Object.keys(values).filter((k) => k < today && k >= addDays(today, -7)).map((k) => values[k]);
  const avg = last7.length ? last7.reduce((s, v) => s + v, 0) / last7.length : 0;
  const left = daysBetween(today, end) - (values[today] !== undefined ? 1 : 0);
  return { month: startDay === 1 ? today.slice(0, 7) : first + " to " + end, soFar, projected: soFar + avg * Math.max(0, left), days: days.length };
}

// The busiest UTC hour by a service's calls, from the job runs (start hour; runs are short).
export function busiestHour(runs, service) {
  const by = {};
  for (const r of runs || []) {
    const calls = r.summary && r.summary.calls && r.summary.calls[service];
    if (!calls) continue;
    const hour = String(r.start).slice(0, 13);
    by[hour] = (by[hour] || 0) + calls;
  }
  const best = Object.entries(by).sort((a, b) => b[1] - a[1])[0];
  return best ? { hour: best[0] + ":00:00Z", calls: best[1], hours: Object.keys(by).length } : null;
}

export function change(now, before) {
  if (!before) return now ? "new" : "–";
  const p = (100 * (now - before)) / before;
  return (p > 0 ? "+" : "") + fmt(p) + " %";
}

// How the budget check measured a limit (limits.py: "day", "month", and the windows "hour", "24h").
export function measuredAs(period) {
  return { day: "busiest UTC day, last 7", month: "month, projected", hour: "busiest 60 minutes, last 7 days", "24h": "busiest 24 hours, last 7 days" }[period] || period;
}

export function mdCell(v) {
  return String(v === undefined || v === null ? "" : v).split("|").join("/").split("\n").join(" ");
}

export function mdTable(head, rows) {
  return ["| " + head.join(" | ") + " |", "|" + head.map(() => "---").join("|") + "|", ...rows.map((r) => "| " + r.map(mdCell).join(" | ") + " |")].join("\n");
}

// The places that match the search (part of the id), kind ("club", "lake" or "") and use
// ("used": used on at least one day, "unused": on none, ""), most calls first, with each one's
// share of all matching calls in %.
export function placeRows(places, { q = "", kind = "", use = "" } = {}) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = places.filter((p) =>
    (!kind || p.kind === kind) &&
    (!use || (use === "used" ? p.used > 0 : p.used === 0)) &&
    words.every((w) => p.id.includes(w)));
  const all = rows.reduce((s, p) => s + p.calls, 0);
  return rows
    .map((p) => ({ ...p, share: all ? (100 * p.calls) / all : 0 }))
    .sort((a, b) => b.calls - a.calls || (a.id < b.id ? -1 : 1));
}

// Totals of placeRows: calls of the used and the unused places, and how many of each.
export function placeTotals(rows) {
  const t = { calls: 0, used: 0, unused: 0, nUsed: 0, nUnused: 0 };
  for (const p of rows) {
    t.calls += p.calls;
    if (p.used > 0) { t.used += p.calls; t.nUsed++; } else { t.unused += p.calls; t.nUnused++; }
  }
  return t;
}

const HELPERS = [fmt, mb, appKind, esc, addDays, daysBetween, minusYear, periodRange, compareRange, kindOf, filterLines, sumLines, groups,
  dailyValues, limitBlock, monthPace, busiestHour, change, measuredAs, mdCell, mdTable, placeRows, placeTotals];

// --- The page's own code (browser only) ------------------------------------------------------

function main() {
  const el = (id) => document.getElementById(id);
  const PRESETS = [["today", "Today"], ["yesterday", "Yesterday"], ["7d", "7 days"], ["month", "This month"], ["lastmonth", "Last month"],
    ["3m", "3 months"], ["12m", "12 months"], ["winter", "Winter"], ["summer", "Summer"]];
  const FILTERS = ["service", "category", "job", "part", "kind"];
  const todayUtc = new Date().toISOString().slice(0, 10);
  const q = new URLSearchParams(location.search);
  const state = {
    preset: q.get("p") || (q.get("from") ? "" : "today"),
    from: q.get("from") || "", to: q.get("to") || "",
    cmp: q.get("cmp") || "", per: q.get("per") || "day",
    filters: Object.fromEntries(FILTERS.map((k) => [k, q.get(k) || ""])),
    place: q.get("place") || "",   // "club/mrc-1880": the place view
  };
  let data = null, before = null, view = null;
  let places = null, placeView = null;   // loaded only once "Clubs and lakes" is opened

  // "10:30 (09:30 UTC)" from "2026-11-29T09:30:00Z": German time first.
  function clock(iso, withDay) {
    const t = new Date(iso);
    if (isNaN(t)) return String(iso || "");
    const opts = { timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit" };
    if (withDay) Object.assign(opts, { day: "numeric", month: "short" });
    return t.toLocaleString("en-GB", opts) + " (" + String(iso).slice(11, 16) + " UTC)";
  }

  function range() {
    if (state.preset) return periodRange(state.preset, todayUtc);
    const from = state.from || todayUtc, to = state.to && state.to >= from ? state.to : from;
    return { from, to };
  }

  function keepInAddress() {
    const p = new URLSearchParams();
    if (state.preset) p.set("p", state.preset);
    else { p.set("from", state.from); p.set("to", state.to); }
    if (state.cmp) p.set("cmp", state.cmp);
    if (state.per !== "day") p.set("per", state.per);
    for (const k of FILTERS) if (state.filters[k]) p.set(k, state.filters[k]);
    if (state.place) p.set("place", state.place);
    history.replaceState(null, "", location.pathname + "?" + p.toString());
  }

  async function fetchRange(r) {
    const res = await fetch("/costs/data?from=" + r.from + "&to=" + r.to, { credentials: "same-origin" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    return res.json();
  }

  async function load() {
    const r = range();
    el("from").value = r.from; el("to").value = r.to;
    el("status").className = "muted";
    el("status").textContent = "Loading " + r.from + " to " + r.to + "…";
    keepInAddress();
    try {
      const c = compareRange(r.from, r.to, state.cmp);
      [data, before] = await Promise.all([fetchRange(r), c ? fetchRange(c) : Promise.resolve(null)]);
      el("status").textContent = "";
      fillFilterChoices();
      render();
      places = null;
      if (el("places-box").open) loadPlaces();
    } catch (e) {
      el("status").className = "err";
      el("status").textContent = "Could not load the data: " + e.message;
    }
  }

  function fillFilterChoices() {
    const lines = data.lines.filter((r) => r.job !== "app");
    const opts = (key, values, label) => {
      const s = el("f-" + key), now = state.filters[key];
      s.innerHTML = '<option value="">' + label + "</option>" + values.map((v) => "<option" + (v === now ? " selected" : "") + ">" + esc(v) + "</option>").join("");
    };
    opts("service", [...new Set(lines.map((r) => r.service))].sort(), "all services");
    opts("category", [...new Set(lines.filter((r) => !state.filters.service || r.service === state.filters.service).map((r) => r.category))].sort(), "all categories");
    opts("job", [...new Set(lines.map((r) => r.job))].sort(), "all jobs");
    el("f-part").value = state.filters.part;
    el("f-kind").value = state.filters.kind;
  }

  function tile(name, value, compareValue, compareText) {
    return '<div class="tile"><span class="muted">' + esc(name) + "</span><b>" + value + "</b>" +
      (compareText !== undefined ? '<span class="cmp">' + esc(compareText) + "</span>" : "") + "</div>";
  }

  function totals(d) {
    const lines = filterLines(d.lines.filter((r) => r.job !== "app"), state.filters);
    const om = lines.filter((r) => r.service === "open-meteo");
    const omCalls = om.reduce((s, r) => s + r.calls, 0);
    const used = om.filter((r) => r.part === "used").reduce((s, r) => s + r.calls, 0);
    const n = daysBetween(d.from, d.to);
    return { lines, omCalls, used, perDay: omCalls / n, requests: lines.reduce((s, r) => s + r.requests, 0), failed: lines.reduce((s, r) => s + r.failed, 0), days: n };
  }

  function render() {
    const r = { from: data.from, to: data.to };
    const t = totals(data), b = before ? totals(before) : null;
    const cmpText = (now, was, digits) => (b ? "before " + fmt(was, digits) + " (" + change(now, was) + ")" : undefined);
    const omValues = dailyValues(data.budget, data.reports, "open-meteo");
    const busiest = limitBlock(omValues, "open-meteo", r.from, r.to, "day");
    const hour = busiestHour(data.runs, "open-meteo");
    const title = (r.from === r.to ? r.from : r.from + " to " + r.to) + " (UTC days)";
    el("period-title").textContent = title + (b ? ", compared with " + before.from + " to " + before.to : "");
    el("tiles").innerHTML = [
      tile("Open-Meteo calls", fmt(t.omCalls, 1), b && b.omCalls, cmpText(t.omCalls, b && b.omCalls, 1)),
      tile("… a day on average", fmt(t.perDay, 1) + " (" + fmt((100 * t.perDay) / LIMITS["open-meteo"].day, 1) + " % of 10,000)", b && b.perDay, cmpText(t.perDay, b && b.perDay, 1)),
      tile("Busiest day", busiest.busiest ? fmt(busiest.busiestValue) + " on " + busiest.busiest + " (" + fmt((100 * busiest.busiestValue) / LIMITS["open-meteo"].day) + " %)" : "–"),
      tile("Busiest hour (job runs)", hour ? fmt(hour.calls) + " at " + clock(hour.hour, true) + " (" + fmt((100 * hour.calls) / LIMITS["open-meteo"].hour) + " % of 5,000)" : "–"),
      tile("… for used places", t.omCalls ? fmt((100 * t.used) / t.omCalls) + " %" : "–", b && b.used, b ? "before " + (b.omCalls ? fmt((100 * b.used) / b.omCalls) + " %" : "–") : undefined),
      tile("Requests (all services)", fmt(t.requests), b && b.requests, cmpText(t.requests, b && b.requests)),
      tile("Failed", fmt(t.failed), b && b.failed, cmpText(t.failed, b && b.failed)),
    ].join("");
    const blocks = renderLimitBlocks(r);
    const latest = renderLatestReport();
    const grp = renderGroups(t.lines);
    const lines = renderLines(t.lines, b ? b.lines : null);
    const app = renderApp();
    const runs = renderRuns();
    view = { title, from: r.from, to: r.to, compare: b ? { from: before.from, to: before.to } : null, filters: { ...state.filters }, per: state.per,
      tiles: [...el("tiles").querySelectorAll(".tile")].map((x) => [x.querySelector("span").textContent, x.querySelector("b").textContent, x.querySelector(".cmp") ? x.querySelector(".cmp").textContent : ""]),
      blocks, latest, groups: grp, lines, app, runs };
    el("active").innerHTML = FILTERS.filter((k) => state.filters[k]).map((k) => '<button type="button" class="chip" data-k="' + k + '">' + esc(k + ": " + state.filters[k]) + " ×</button>").join("") +
      (FILTERS.some((k) => state.filters[k]) ? '<button type="button" class="chip clear" data-k="*">Clear all</button>' : "");
    for (const btn of el("active").querySelectorAll("button")) btn.onclick = () => {
      if (btn.dataset.k === "*") for (const k of FILTERS) state.filters[k] = "";
      else state.filters[btn.dataset.k] = "";
      fillFilterChoices(); render(); keepInAddress();
    };
  }

  function renderLimitBlocks(r) {
    const out = [];
    let html = "";
    for (const service of Object.keys(LIMITS)) {
      const values = dailyValues(data.budget, data.reports, service);
      const block = limitBlock(values, service, r.from, r.to, state.per);
      if (!block.known) continue;
      const pace = r.to === todayUtc && LIMITS[service].month ? monthPace(values, todayUtc, PERIOD_START_DAY[service] || 1) : null;
      const lim = LIMITS[service];
      const max = Math.max(1, ...block.bars.map((x) => (x.share === null ? 0 : x.share)));
      html += '<div class="blk"><div class="blk-t"><b>' + esc(block.name) + '</b><span class="muted">' +
        [lim.day ? fmt(lim.day) + " a day" : "", lim.month ? fmt(lim.month) + " a month" : "", lim.hour ? fmt(lim.hour) + " an hour" : ""].filter(Boolean).join(" · ") +
        " · resets " + esc(RESETS[service]) + "</span></div>" +
        block.bars.slice().reverse().slice(0, 62).map((x) => '<div class="d"><span>' + esc(x.key) + '</span><div class="track"><div class="fill' + (x.share >= 0.85 ? " alert" : x.share >= 0.7 ? " warn" : "") +
          '" style="width:' + (x.share === null ? 0 : Math.max(0.5, (100 * x.share) / Math.max(1, max))) + '%"></div><div class="mark" style="left:' + 100 / Math.max(1, max) + '%"></div></div><span class="n">' +
          (x.used === undefined ? "–" : fmt(x.used)) + '</span><span class="n">' + (x.share === null ? "" : fmt(100 * x.share) + " %") + "</span></div>").join("") +
        (pace ? '<div class="muted">' + (pace.month.length > 7 ? "This billing period (" + pace.month + ") so far " : "This month so far ") + fmt(pace.soFar) + " of " + fmt(lim.month) + " (" + fmt((100 * pace.soFar) / lim.month) + " %); at the pace of the last 7 days about " + fmt(pace.projected) + " at its end (" + fmt((100 * pace.projected) / lim.month) + " %).</div>" : "") +
        (state.per === "month" && !lim.month ? '<div class="muted">No monthly limit: the bar compares with 30 times the daily limit.</div>' : "") +
        (state.per === "day" && !lim.day ? '<div class="muted">No daily limit: the bar compares with a 30th of the monthly limit.</div>' : "") +
        "</div>";
      out.push({ ...block, pace });
    }
    el("blocks").innerHTML = html || '<p class="muted">No figures with a limit in this period.</p>';
    return out;
  }

  function renderLatestReport() {
    const rep = data.report_latest;
    const s = rep && rep.summary;
    if (!s) {
      el("latest-title").textContent = "Latest budget check";
      el("latest").innerHTML = '<tr><td class="muted">No budget check report up to this period yet (the Pi sends one after each daily check, 07:10).</td></tr>';
      el("notes").innerHTML = ""; el("report").textContent = "";
      return null;
    }
    el("latest-title").textContent = "Latest budget check (" + rep.day + ", " + clock(rep.time) + ", " + (s.level || "") + ")";
    const rows = (s.services || []).filter((x) => (state.per === "month") === (x.period === "month")).sort((a, b) => b.share - a.share);
    el("latest").innerHTML = "<tr><th>Service</th><th>Measured as</th><th class=n>Used</th><th class=n>Limit</th><th class=n>Share</th><th>Level</th></tr>" +
      (rows.length ? "" : '<tr><td class="muted" colspan="6">No ' + (state.per === "day" ? "daily" : "monthly") + " limits in this report.</td></tr>") +
      rows.map((x) => "<tr><td>" + esc(x.name || x.key) + "</td><td>" + measuredAs(x.period) + "</td><td class=n>" + fmt(x.used) + "</td><td class=n>" + fmt(x.limit) +
        "</td><td class=n>" + fmt(100 * x.share, 1) + ' %</td><td class="lvl-' + esc(x.level) + '">' + esc(x.level) + "</td></tr>").join("");
    el("notes").innerHTML = (s.notes || []).map((n) => '<li class="lvl-' + esc(n.level) + '">' + esc(n.text) + "</li>").join("");
    el("report").textContent = rep.markdown || "";
    return { day: rep.day, time: rep.time, level: s.level, rows, notes: s.notes || [], markdown: rep.markdown || "" };
  }

  function renderGroups(lines) {
    const g = groups(lines);
    el("groups").innerHTML = g.length
      ? "<tr><th>Group</th><th class=n>Open-Meteo calls</th><th class=n>Share</th><th class=barcell></th></tr>" +
        g.map((x) => "<tr><td>" + esc(x.name) + "</td><td class=n>" + fmt(x.calls, 1) + "</td><td class=n>" + fmt(100 * x.share) + ' %</td><td class="barcell" style="width:200px"><div class="bar ' +
          (x.key.startsWith("used") ? "u" : "o") + '" style="width:' + Math.max(1, 100 * x.share) + '%"></div></td></tr>').join("")
      : '<tr><td class="muted">No Open-Meteo calls with these filters.</td></tr>';
    return g;
  }

  function renderLines(lines, beforeLines) {
    const rows = sumLines(lines);
    const was = beforeLines ? sumLines(beforeLines) : null;
    const find = (r) => (was ? was.find((x) => x.service === r.service && x.category === r.category && x.part === r.part && x.job === r.job) : null);
    const calls = (r) => (r.service === "open-meteo" || r.calls ? fmt(r.calls, 1) : "–");
    el("lines").innerHTML = rows.length
      ? "<tr><th>Service</th><th>Category</th><th>Part</th><th>Job</th><th class=n>Calls</th>" + (was ? "<th class=n>Before</th><th class=n>Change</th>" : "") +
        "<th class=n>Requests</th><th class=n>MB in</th><th class=n>MB out</th><th class=n>Failed</th><th class=n>Points*</th><th>Variables</th></tr>" +
        rows.map((r) => {
          const w = find(r);
          return "<tr><td>" + esc(r.service) + "</td><td>" + esc(r.category) + "</td><td>" + esc(r.part) + "</td><td>" + esc(r.job) + "</td><td class=n>" + calls(r) + "</td>" +
            (was ? "<td class=n>" + (w ? calls(w) : "–") + "</td><td class=n>" + (r.service === "open-meteo" || r.calls ? change(r.calls, w ? w.calls : 0) : change(r.requests, w ? w.requests : 0)) + "</td>" : "") +
            "<td class=n>" + fmt(r.requests) + "</td><td class=n>" + mb(r.bytes_in) + "</td><td class=n>" + mb(r.bytes_out) + "</td><td class=n>" + fmt(r.failed) + (r.offline ? " (" + fmt(r.offline) + " offline)" : "") + "</td><td class=n>" + fmt(r.points) +
            '</td><td class="vars">' + esc(r.variables.split(",").join(", ")) + "</td></tr>";
        }).join("")
      : '<tr><td class="muted">No lines with these filters.</td></tr>';
    return rows.map((r) => ({ ...r, before: find(r) }));
  }

  function renderApp() {
    const app = sumLines(data.lines.filter((r) => r.job === "app")).sort((a, b) => b.requests - a.requests);
    el("app").innerHTML = app.length
      ? "<tr><th>Kind</th><th class=n>Requests</th></tr>" + app.map((r) => "<tr><td>" + esc(appKind(r)) + "</td><td class=n>" + fmt(r.requests) + "</td></tr>").join("")
      : '<tr><td class="muted">No app-side lines in this period (the budget check sends them for the day before).</td></tr>';
    return app;
  }

  function renderRuns() {
    const runs = data.runs || [];
    const fresh = (x) => (x ? fmt(x.fresh) + "/" + fmt(x.kept) + "/" + fmt(x.none) : "");
    const bad = runs.filter((x) => x.status !== "ok");
    el("runs-note").textContent = (runs.length ? fmt(runs.length) + " runs, " + fmt(bad.length) + " not ok. " : "No job runs in this period. ") +
      "Runs are kept 120 days; the page shows those of the last " + data.run_days + " days of the period.";
    const perDay = daysBetween(data.from, data.to) > 1;
    let rows;
    if (!perDay) {
      rows = runs.map((x) => ({ when: clock(x.start), job: x.job, min: fmt(x.seconds / 60, 1), status: x.status + ((x.summary.uploads || {}).failed ? ", " + x.summary.uploads.failed + " uploads failed" : ""), net: x.net,
        clubs: fresh(x.summary.clubs), lakes: fresh(x.summary.lakes), om: fmt((x.summary.calls || {})["open-meteo"] || 0, 1), failed: (x.failures || []).reduce((s, f) => s + f.failed, 0) }));
      el("runs").innerHTML = rows.length
        ? "<tr><th>Start</th><th>Job</th><th class=n>Minutes</th><th>Status</th><th>Network</th><th>Clubs fresh/kept/none</th><th>Lakes fresh/kept/none</th><th class=n>Open-Meteo calls</th><th class=n>Failed</th></tr>" +
          rows.map((x) => "<tr><td>" + esc(x.when) + "</td><td>" + esc(x.job) + "</td><td class=n>" + x.min + '</td><td class="lvl-' + (x.status === "ok" ? "ok" : "warn") + '">' + esc(x.status) +
            "</td><td>" + esc(x.net) + "</td><td>" + x.clubs + "</td><td>" + x.lakes + "</td><td class=n>" + x.om + "</td><td class=n>" + fmt(x.failed) + "</td></tr>").join("")
        : "";
    } else {
      const days = [...new Set(runs.map((x) => x.day))].sort().reverse();
      rows = days.map((d) => {
        const these = runs.filter((x) => x.day === d);
        return { day: d, runs: these.length, bad: these.filter((x) => x.status !== "ok").length, longest: fmt(Math.max(...these.map((x) => x.seconds)) / 60, 1),
          failed: these.reduce((s, x) => s + (x.failures || []).reduce((u, f) => u + f.failed, 0), 0) };
      });
      el("runs").innerHTML = rows.length
        ? "<tr><th>Day</th><th class=n>Runs</th><th class=n>Not ok</th><th class=n>Longest (min)</th><th class=n>Failed requests</th></tr>" +
          rows.map((x) => "<tr><td>" + x.day + "</td><td class=n>" + fmt(x.runs) + '</td><td class="n' + (x.bad ? " lvl-warn" : "") + '">' + fmt(x.bad) + "</td><td class=n>" + x.longest + "</td><td class=n>" + fmt(x.failed) + "</td></tr>").join("")
        : "";
    }
    const by = new Map();
    for (const x of runs) for (const f of x.failures || []) {
      if (state.filters.service && f.service !== state.filters.service) continue;
      const k = f.service + "|" + f.category;
      const m = by.get(k) || { service: f.service, category: f.category, failed: 0, runs: 0, reasons: {} };
      m.failed += f.failed; m.runs += 1;
      for (const [why, n] of Object.entries(f.reasons || {})) m.reasons[why] = (m.reasons[why] || 0) + n;
      by.set(k, m);
    }
    const fails = [...by.values()].sort((a, b) => b.failed - a.failed);
    const why = (m) => Object.entries(m).sort((a, b) => b[1] - a[1]).map(([k, n]) => k + " " + fmt(n)).join(", ");
    el("fails").innerHTML = fails.length
      ? "<tr><th>Service</th><th>Category</th><th class=n>Failed</th><th class=n>Runs</th><th>Why</th></tr>" +
        fails.map((f) => "<tr><td>" + esc(f.service) + "</td><td>" + esc(f.category) + "</td><td class=n>" + fmt(f.failed) + "</td><td class=n>" + fmt(f.runs) + '</td><td class="vars">' + esc(why(f.reasons)) + "</td></tr>").join("")
      : '<tr><td class="muted">No failed requests in these runs.</td></tr>';
    return { perDay, rows, fails: fails.map((f) => ({ ...f, why: why(f.reasons) })) };
  }

  // --- Clubs and lakes (decision 0076): loaded only when opened, for the same period.

  async function loadPlaces() {
    const r = range();
    el("places-status").textContent = "Loading clubs and lakes…";
    try {
      const [kind, id] = state.place.split("/");
      const ask = "/costs/places?from=" + r.from + "&to=" + r.to + (state.place ? "&kind=" + encodeURIComponent(kind) + "&id=" + encodeURIComponent(id || "") : "");
      const res = await fetch(ask, { credentials: "same-origin" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      places = await res.json();
      el("places-status").textContent = "";
      renderPlaces();
    } catch (e) {
      el("places-status").textContent = "Could not load the clubs and lakes: " + e.message;
    }
  }

  function renderPlaces() {
    if (!places) return;
    const rows = placeRows(places.places, { q: el("p-q").value, kind: el("p-kind").value, use: el("p-use").value });
    const t = placeTotals(rows);
    const n = (k) => fmt(k) + (k === 1 ? " place" : " places");
    const top = rows.slice(0, 50), most = top.length ? top[0].calls : 0;
    el("places-sum").textContent = rows.length
      ? n(rows.length) + ", " + fmt(t.calls, 1) + " calls (calculated share): " + n(t.nUsed) + " used, " + fmt(t.used, 1) +
        " calls; " + n(t.nUnused) + " unused, " + fmt(t.unused, 1) + " calls" + (rows.length > 50 ? ". The 50 with the most calls:" : ".")
      : (places.places.length ? "No place matches." : "No figures per place yet in this period: the Pi sends a day after it ended (UTC).");
    el("places").innerHTML = top.length
      ? "<tr><th>Place</th><th>Kind</th><th class=\"n\">Calls (share)</th><th class=\"n\">%</th><th class=\"barcell\"></th><th class=\"n\">Days used</th><th class=\"n\">App loads</th><th class=\"n\">Fresh loads</th></tr>" +
        top.map((p) => "<tr data-place=\"" + esc(p.kind + "/" + p.id) + "\" style=\"cursor:pointer\"><td><a href=\"#place\">" + esc(p.id) + "</a></td><td>" + p.kind + "</td><td class=\"n\">" + fmt(p.calls, 1) +
          "</td><td class=\"n\">" + fmt(p.share, 1) + "</td><td class=\"barcell\" style=\"width:120px\"><div class=\"bar " + (p.used > 0 ? "u" : "o") + "\" style=\"width:" + (most ? (100 * p.calls) / most : 0) + "%\"></div></td><td class=\"n\">" +
          fmt(p.used) + "</td><td class=\"n\">" + fmt(p.loads) + "</td><td class=\"n\">" + fmt(p.fresh) + "</td></tr>").join("")
      : "";
    for (const tr of el("places").querySelectorAll("tr[data-place]")) tr.onclick = (e) => { e.preventDefault(); state.place = tr.dataset.place; keepInAddress(); loadPlaces(); };
    placeView = { from: places.from, to: places.to, rows: top, totals: t, place: null };
    const box = el("place-one");
    if (!places.place) { box.innerHTML = ""; return; }
    const key = places.place.kind + "/" + places.place.id;
    const me = places.places.find((p) => p.kind + "/" + p.id === key) || { calls: 0, used: 0, loads: 0, fresh: 0, points: 0 };
    const series = places.series || [], peak = Math.max(0, ...series.map((r) => r.calls));
    placeView.place = { key, me, series, grain: places.grain };
    box.innerHTML = "<h3 id=\"place\">" + esc(key) + " <button type=\"button\" id=\"place-close\">close</button></h3><p class=\"muted\">" +
      fmt(me.calls, 1) + " calls (calculated share) in " + esc(places.from) + " to " + esc(places.to) + "; used on " + fmt(me.used) + " days; " + fmt(me.loads) + " app loads; loaded fresh " + fmt(me.fresh) + " times. Per " + (places.grain === "day" ? "day" : "month") + ":</p>" +
      (series.length ? "<div class=\"wrap\"><table><tr><th>" + (places.grain === "day" ? "Day" : "Month") + "</th><th class=\"n\">Calls (share)</th><th class=\"barcell\"></th><th class=\"n\">App loads</th><th class=\"n\">Fresh loads</th><th>Used</th></tr>" +
        series.map((r) => "<tr><td>" + esc(r.day) + "</td><td class=\"n\">" + fmt(r.calls, 1) + "</td><td class=\"barcell\" style=\"width:160px\"><div class=\"bar " + (r.used > 0 ? "u" : "o") + "\" style=\"width:" + (peak ? (100 * r.calls) / peak : 0) + "%\"></div></td><td class=\"n\">" + fmt(r.loads) + "</td><td class=\"n\">" + fmt(r.fresh) + "</td><td>" + (r.used > 0 ? (places.grain === "day" ? "yes" : fmt(r.used) + " days") : "") + "</td></tr>").join("") + "</table></div>"
        : "<p class=\"muted\">Nothing for this place in the period.</p>");
    el("place-close").onclick = () => { state.place = ""; keepInAddress(); loadPlaces(); };
  }

  function asMarkdown() {
    if (!view) return "";
    const v = view, out = [];
    const f = FILTERS.filter((k) => v.filters[k]).map((k) => k + " " + v.filters[k]).join(", ");
    out.push("# Row Frog costs, " + v.title + (v.compare ? ", compared with " + v.compare.from + " to " + v.compare.to : "") + (f ? ", filters: " + f : ""), "");
    out.push(v.tiles.map(([k, n, c]) => "- " + k + ": " + n + (c ? " (" + c + ")" : "")).join("\n"), "");
    out.push("## Limits over time (per " + v.per + ")", "");
    for (const b of v.blocks) {
      out.push("### " + b.name, "");
      out.push(mdTable([v.per === "day" ? "Day" : "Month", "Used", "Share"], b.bars.slice().reverse().filter((x) => x.used !== undefined).map((x) => [x.key, fmt(x.used), x.share === null ? "" : fmt(100 * x.share) + " %"])), "");
      if (b.pace) out.push((b.pace.month.length > 7 ? "This billing period (" + b.pace.month + ") so far " : "This month so far ") + fmt(b.pace.soFar) + "; at the pace of the last 7 days about " + fmt(b.pace.projected) + " at its end.", "");
    }
    if (v.latest) {
      out.push("## Latest budget check (" + v.latest.day + ", " + clock(v.latest.time) + ", " + v.latest.level + ")", "");
      out.push(mdTable(["Service", "Measured as", "Used", "Limit", "Share", "Level"], v.latest.rows.map((x) => [x.name || x.key, measuredAs(x.period), fmt(x.used), fmt(x.limit), fmt(100 * x.share, 1) + " %", x.level])), "");
      if (v.latest.notes.length) out.push(v.latest.notes.map((n) => "- " + n.level + ": " + n.text).join("\n"), "");
    }
    out.push("## Open-Meteo calls by group", "");
    out.push(v.groups.length ? mdTable(["Group", "Calls", "Share"], v.groups.map((g) => [g.name, fmt(g.calls, 1), fmt(100 * g.share) + " %"])) : "None.", "");
    out.push("## By category (points: the most on one day)", "");
    out.push(mdTable(["Service", "Category", "Part", "Job", "Calls"].concat(v.compare ? ["Before", "Change"] : []).concat(["Requests", "MB in", "MB out", "Failed", "Points", "Variables"]),
      v.lines.map((r) => [r.service, r.category, r.part, r.job, r.service === "open-meteo" || r.calls ? fmt(r.calls, 1) : "–"]
        .concat(v.compare ? (r.service === "open-meteo" || r.calls
          ? [r.before ? fmt(r.before.calls, 1) : "–", change(r.calls, r.before ? r.before.calls : 0)]
          : ["–", change(r.requests, r.before ? r.before.requests : 0) + " (requests)"]) : [])
        .concat([fmt(r.requests), mb(r.bytes_in), mb(r.bytes_out), fmt(r.failed), fmt(r.points), r.variables.split(",").join(", ")]))), "");
    out.push("## App side (requests to api.rowfrog.com by kind, and the Pi pages)", "");
    out.push(v.app.length ? mdTable(["Kind", "Requests"], v.app.map((r) => [appKind(r), fmt(r.requests)])) : "None.", "");
    out.push("## Job runs", "");
    if (!v.runs.rows.length) out.push("None.", "");
    else if (!v.runs.perDay) out.push(mdTable(["Start", "Job", "Minutes", "Status", "Network", "Clubs fresh/kept/none", "Lakes fresh/kept/none", "Open-Meteo calls", "Failed"], v.runs.rows.map((x) => [x.when, x.job, x.min, x.status, x.net, x.clubs, x.lakes, x.om, fmt(x.failed)])), "");
    else out.push(mdTable(["Day", "Runs", "Not ok", "Longest (min)", "Failed requests"], v.runs.rows.map((x) => [x.day, fmt(x.runs), fmt(x.bad), x.longest, fmt(x.failed)])), "");
    out.push("## Failed requests and why", "");
    out.push(v.runs.fails.length ? mdTable(["Service", "Category", "Failed", "Runs", "Why"], v.runs.fails.map((x) => [x.service, x.category, fmt(x.failed), fmt(x.runs), x.why])) : "None.", "");
    if (placeView) {
      const pv = placeView;
      out.push("## Clubs and lakes (" + pv.from + " to " + pv.to + ", calls are a calculated share)", "");
      out.push(pv.rows.length ? mdTable(["Place", "Kind", "Calls", "%", "Days used", "App loads", "Fresh loads"], pv.rows.map((p) => [p.id, p.kind, fmt(p.calls, 1), fmt(p.share, 1), fmt(p.used), fmt(p.loads), fmt(p.fresh)])) : "None.", "");
      if (pv.place) {
        out.push("### " + pv.place.key, "");
        out.push(pv.place.series.length ? mdTable([pv.place.grain === "day" ? "Day" : "Month", "Calls", "App loads", "Fresh loads", "Used"], pv.place.series.map((r) => [r.day, fmt(r.calls, 1), fmt(r.loads), fmt(r.fresh), r.used > 0 ? fmt(r.used) : ""])) : "None.", "");
      }
    }
    if (v.latest && v.latest.markdown) out.push("## The budget check's whole report", "", v.latest.markdown.trim(), "");
    return out.join("\n");
  }

  function csv() {
    if (!view) return "";
    const head = ["service", "category", "part", "job", "calls", "requests", "bytes_in", "bytes_out", "failed", "offline", "points", "variables"];
    const cell = (x) => { const s = String(x === undefined ? "" : x); return /[",\n]/.test(s) ? '"' + s.split('"').join('""') + '"' : s; };
    return [head.join(",")].concat(view.lines.map((r) => head.map((k) => cell(r[k])).join(","))).join("\n") + "\n";
  }

  function save(name, text, type) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  }

  function said(button, text) {
    const was = button.textContent;
    button.textContent = text;
    setTimeout(() => (button.textContent = was), 1800);
  }

  // Controls
  el("presets").innerHTML = PRESETS.map(([k, n]) => '<button type="button" data-p="' + k + '">' + n + "</button>").join("");
  const mark = () => {
    for (const b of el("presets").querySelectorAll("button")) b.classList.toggle("on", b.dataset.p === state.preset);
    for (const b of el("cmp").querySelectorAll("button")) b.classList.toggle("on", b.dataset.c === state.cmp);
    for (const b of el("per").querySelectorAll("button")) b.classList.toggle("on", b.dataset.v === state.per);
  };
  for (const b of el("presets").querySelectorAll("button")) b.onclick = () => { state.preset = b.dataset.p; mark(); load(); };
  for (const b of el("cmp").querySelectorAll("button")) b.onclick = () => { state.cmp = b.dataset.c; mark(); load(); };
  for (const b of el("per").querySelectorAll("button")) b.onclick = () => { state.per = b.dataset.v; mark(); if (data) render(); keepInAddress(); };
  el("from").onchange = el("to").onchange = () => { state.preset = ""; state.from = el("from").value; state.to = el("to").value; mark(); load(); };
  for (const k of FILTERS) el("f-" + k).onchange = () => { state.filters[k] = el("f-" + k).value; if (k === "service") state.filters.category = ""; fillFilterChoices(); render(); keepInAddress(); };
  el("copy").onclick = async () => {
    const text = asMarkdown();
    try {
      await navigator.clipboard.writeText(text);
      said(el("copy"), "Copied");
    } catch {
      const t = document.createElement("textarea");
      t.value = text; document.body.appendChild(t); t.select();
      const ok = document.execCommand("copy");
      t.remove();
      said(el("copy"), ok ? "Copied" : "Copy failed");
    }
  };
  const name = () => "rowfrog-costs-" + (view ? view.from + (view.to !== view.from ? "_" + view.to : "") : "");
  el("md").onclick = () => save(name() + ".md", asMarkdown(), "text/markdown");
  el("csv").onclick = () => save(name() + ".csv", csv(), "text/csv");
  el("json").onclick = () => save(name() + ".json", JSON.stringify({ data, before }, null, 1), "application/json");
  el("places-box").ontoggle = () => { if (el("places-box").open && !places) loadPlaces(); };
  for (const id of ["p-q", "p-kind", "p-use"]) el(id).oninput = renderPlaces;
  if (state.place) el("places-box").open = true;
  window.addEventListener("beforeprint", () => (el("full").open = true));
  mark();
  load();
}

const CSS = `
:root { --bg: #fbfbfa; --fg: #1d2421; --muted: #66706b; --line: #e3e6e4; --used: #2f7d5b; --other: #9aa7a1; --bar: #3b6f9e; --warn: #b5541c; --alert: #b3261e; --chip: #e9eeeb; }
@media (prefers-color-scheme: dark) { :root { --bg: #151917; --fg: #e8ece9; --muted: #9aa49f; --line: #2c3330; --used: #5fb48c; --other: #5f6b66; --bar: #6ea2d1; --warn: #e08a52; --alert: #f2827a; --chip: #232b27; color-scheme: dark; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
main { max-width: 1100px; margin: 0 auto; padding: 20px 16px 48px; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 17px; margin: 28px 0 8px; }
p.note, .muted { color: var(--muted); font-size: 13px; }
.controls { display: grid; gap: 8px; margin: 12px 0; }
.row { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; }
.lbl { color: var(--muted); font-size: 13px; min-width: 64px; }
select, input[type=date] { font: inherit; font-size: 13px; padding: 4px 6px; background: var(--bg); color: var(--fg); border: 1px solid var(--line); border-radius: 6px; }
button { font: inherit; font-size: 13px; padding: 4px 10px; background: var(--bg); color: var(--fg); border: 1px solid var(--line); border-radius: 6px; cursor: pointer; }
button.on { background: var(--fg); color: var(--bg); border-color: var(--fg); }
button:focus-visible, select:focus-visible, input:focus-visible { outline: 2px solid var(--bar); outline-offset: 1px; }
.group { display: inline-flex; flex-wrap: wrap; gap: 4px; }
.chip { background: var(--chip); border-color: var(--chip); border-radius: 999px; font-size: 12px; padding: 2px 10px; }
.actions { display: flex; flex-wrap: wrap; gap: 6px; margin-left: auto; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; }
.tile { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; display: grid; gap: 2px; align-content: start; }
.tile b { font-size: 18px; font-variant-numeric: tabular-nums; }
.tile .cmp { font-size: 12px; color: var(--muted); }
.wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
th { font-weight: 600; color: var(--muted); font-size: 13px; }
td.n, th.n { text-align: right; }
td.vars { white-space: normal; color: var(--muted); font-size: 12px; min-width: 200px; }
.bar { height: 10px; background: var(--bar); border-radius: 2px; } .bar.u { background: var(--used); } .bar.o { background: var(--other); }
.blocks { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; }
.blk { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; display: grid; gap: 4px; align-content: start; min-width: 0; }
.blk-t { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 2px 8px; margin-bottom: 4px; }
.blk-t .muted { font-size: 12px; }
.d { display: grid; grid-template-columns: 96px 1fr 78px 44px; gap: 8px; align-items: center; font-size: 13px; font-variant-numeric: tabular-nums; }
.d .n { text-align: right; }
.track { position: relative; height: 10px; background: var(--chip); border-radius: 2px; }
.fill { height: 10px; background: var(--bar); border-radius: 2px; } .fill.warn { background: var(--warn); } .fill.alert { background: var(--alert); }
.mark { position: absolute; top: -2px; bottom: -2px; width: 2px; background: var(--fg); opacity: .5; }
.err { color: var(--warn); }
.lvl-ok { color: var(--used); } .lvl-warn, .lvl-alert { color: var(--warn); font-weight: 600; }
details pre { white-space: pre-wrap; font-size: 12px; border: 1px solid var(--line); border-radius: 8px; padding: 10px; overflow-x: auto; }
@media print {
  .controls .actions, .controls button:not(.on), #active, td.barcell, th.barcell, select, input { display: none; }
  body { font-size: 11px; } main { max-width: none; padding: 0; }
  th, td { white-space: normal; padding: 3px 5px; }
  td.vars { min-width: 0; max-width: 220px; font-size: 9px; }
  .tiles { grid-template-columns: repeat(3, 1fr); } .blocks { grid-template-columns: 1fr 1fr; }
  h2 { break-after: avoid; } tr, .blk { break-inside: avoid; }
}
`;

const BODY = `
<main>
<h1>Row Frog: what the calls cost</h1>
<p class="note">From the usage counter (D1): one line per day, job, service, category and part, sent by each job run. Open-Meteo "calls" are Open-Meteo's own count (1 per point and 10 variables); other services have requests only. Days are UTC days (01:00 to 01:00 German time in winter, 02:00 to 02:00 in summer); clock times are German time with UTC in brackets.</p>
<div class="controls">
  <div class="row"><span class="lbl">Period</span><span id="presets" class="group"></span>
    <label class="muted">from <input id="from" type="date"></label><label class="muted">to <input id="to" type="date"></label></div>
  <div class="row"><span class="lbl">Compare</span><span id="cmp" class="group"><button type="button" data-c="">nothing</button><button type="button" data-c="previous">previous period</button><button type="button" data-c="year">same days a year before</button></span>
    <span class="lbl" style="min-width:0;margin-left:12px">Show per</span><span id="per" class="group"><button type="button" data-v="day">day</button><button type="button" data-v="month">month</button></span></div>
  <div class="row"><span class="lbl">Filters</span>
    <select id="f-service" aria-label="Service"></select><select id="f-category" aria-label="Category"></select><select id="f-job" aria-label="Job"></select>
    <select id="f-part" aria-label="Places"><option value="">used and unused</option><option value="used">used places</option><option value="other">unused places</option><option value="all">not split</option></select>
    <select id="f-kind" aria-label="Kind"><option value="">clubs, lakes and other</option><option value="clubs">clubs</option><option value="lakes">lakes</option><option value="other">checks and other</option></select>
    <span class="actions"><button id="copy" type="button">Copy as text</button><button id="md" type="button">Download .md</button><button id="csv" type="button">Download .csv</button><button id="json" type="button">Download .json</button></span></div>
  <div id="active" class="row"></div>
</div>
<div id="status" class="muted">Loading…</div>
<h2 id="period-title"></h2>
<section id="tiles" class="tiles"></section>
<h2>Limits over time</h2>
<p class="note">One block per free limit. The line marks the limit; orange from 70 %, red from 85 %. Open-Meteo and Copernicus from the jobs' own totals, Cloudflare from the daily budget check. Filters do not apply here: a limit counts everything.</p>
<div id="blocks" class="blocks"></div>
<h2 id="latest-title">Latest budget check</h2>
<div class="wrap"><table id="latest"></table></div>
<ul id="notes" class="muted"></ul>
<h2>Open-Meteo calls by group</h2>
<p class="note">Used: clubs and lakes people loaded recently; unused: the rest. Single clubs and lakes: see "Clubs and lakes" below.</p>
<div class="wrap"><table id="groups"></table></div>
<h2>By category</h2>
<p class="note">* Points: the most on one day in the period.</p>
<div class="wrap"><table id="lines"></table></div>
<details id="places-box"><summary><h2 style="display:inline">Clubs and lakes</h2></summary>
<p class="note">Each club's and lake's calculated share of the forecast run's Open-Meteo calls for club weather (club-48h, sleet: split by its share of the launch point) and lake views (split by grid points). One request carries many points, so this is a share, not a measurement. Outlook, UV, daily-mean and other-model calls are not split per place. The Pi sends each UTC day once after it ended, so today is not here yet. Click a place for its days.</p>
<div class="row"><input id="p-q" type="search" placeholder="Search a club or lake" aria-label="Search a club or lake" style="font:inherit;font-size:13px;padding:4px 6px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg)">
  <select id="p-kind" aria-label="Clubs or lakes"><option value="">clubs and lakes</option><option value="club">clubs</option><option value="lake">lakes</option></select>
  <select id="p-use" aria-label="Used or unused"><option value="">used and unused</option><option value="used">used</option><option value="unused">unused</option></select></div>
<p id="places-status" class="muted"></p>
<p id="places-sum" class="muted"></p>
<div id="place-one"></div>
<div class="wrap"><table id="places"></table></div>
</details>
<h2>App side (requests to api.rowfrog.com by kind, and the Pi pages)</h2>
<div class="wrap"><table id="app"></table></div>
<h2>Job runs</h2>
<p id="runs-note" class="muted"></p>
<div class="wrap"><table id="runs"></table></div>
<h2>Failed requests and why</h2>
<div class="wrap"><table id="fails"></table></div>
<details id="full"><summary><h2 style="display:inline">The budget check's whole report</h2></summary><pre id="report"></pre></details>
<p class="note">The address keeps the period, comparison and filters, so a view can be bookmarked. "Copy as text" puts this view, with the budget report, on the clipboard as Markdown; .csv has the category lines.</p>
</main>
`;

export const PAGE = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Row Frog costs</title>
<style>${CSS}</style>
</head>
<body>
${BODY}
<script>
// Bundlers that keep function names (wrangler's esbuild, keep_names) may add __name(...) calls inside
// the functions below; in the page it only has to give the function back.
const __name = (f) => f;
const LIMITS = ${JSON.stringify(LIMITS)};
const RESETS = ${JSON.stringify(RESETS)};
const PERIOD_START_DAY = ${JSON.stringify(PERIOD_START_DAY)};
const CLUB_CATEGORIES = ${JSON.stringify(CLUB_CATEGORIES)};
const LAKE_CATEGORIES = ${JSON.stringify(LAKE_CATEGORIES)};
${HELPERS.map(String).join("\n")}
(${String(main)})();
</script>
</body>
</html>`;
