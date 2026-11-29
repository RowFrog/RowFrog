// The Costs page (decision 0069): what each kind of outside call costs, from the
// call lines in D1 (table calls, written once per job run) and the daily totals
// (table budget). Served by the usage counter at api.rowfrog.com/costs, behind
// Cloudflare Access: only a request that carries a valid Access token for this
// application gets the page or its data. Until the Worker knows the Access
// application (secrets ACCESS_TEAM, e.g. "rowfrog.cloudflareaccess.com", and
// ACCESS_AUD, the application's audience tag) the page does not exist (404).
//
//   GET /costs              the page
//   GET /costs/data?days=35 its data: {days, calls: [...], budget: [...], reports: [...]}
//                           (reports: the daily budget check's, with the limits; POST /reports)
//
// Neither path is a /v1 route, so opening the page never counts as use.

const KEEP_DAYS = 120;

export function isCostsPath(pathname) {
  return pathname === "/costs" || pathname === "/costs/" || pathname === "/costs/data";
}

// A stored report with its summary as data again.
export function withSummary(row) {
  let summary = null;
  try {
    summary = JSON.parse(row.summary);
  } catch {}
  return { ...row, summary };
}

export async function costs(request, env, url) {
  if (!env.ACCESS_TEAM || !env.ACCESS_AUD) {
    return new Response("not found", { status: 404, headers: { "content-type": "text/plain" } });
  }
  if (request.method !== "GET") {
    return new Response("method not allowed", { status: 405 });
  }
  if (!(await accessOk(request, env))) {
    return new Response("sign-in needed", { status: 403, headers: { "content-type": "text/plain", "cache-control": "no-store" } });
  }
  if (url.pathname === "/costs/data") {
    const n = Math.min(Math.max(parseInt(url.searchParams.get("days") || "", 10) || 35, 1), KEEP_DAYS);
    const since = new Date(Date.now() - (n - 1) * 86400000).toISOString().slice(0, 10);
    const [calls, budget, reports] = await Promise.all([
      env.DB.prepare(
        "SELECT day, job, service, category, part, requests, failed, offline, points, calls, variables FROM calls WHERE day >= ? ORDER BY day"
      ).bind(since).all(),
      env.DB.prepare("SELECT day, service, job, calls FROM budget WHERE day >= ? ORDER BY day").bind(since).all(),
      env.DB.prepare("SELECT day, kind, time, summary, markdown FROM reports WHERE day >= ? ORDER BY day").bind(since).all(),
    ]);
    const body = { days: n, calls: calls.results, budget: budget.results, reports: reports.results.map(withSummary) };
    return new Response(JSON.stringify(body), {
      headers: { "content-type": "application/json", "cache-control": "no-store" },
    });
  }
  return new Response(PAGE, {
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
      "content-security-policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'",
    },
  });
}

// --- Cloudflare Access: the token in Cf-Access-Jwt-Assertion, checked against the team's keys.

let keys = { at: 0, byKid: {} };
const KEYS_FOR_MS = 3600 * 1000;

function b64url(text) {
  const s = text.replace(/-/g, "+").replace(/_/g, "/");
  const bin = atob(s + "===".slice((s.length + 3) % 4));
  return Uint8Array.from(bin, (c) => c.charCodeAt(0));
}

async function teamKeys(team, force = false) {
  if (!force && Date.now() - keys.at < KEYS_FOR_MS) return keys.byKid;
  const response = await fetch(`https://${team}/cdn-cgi/access/certs`);
  if (!response.ok) return keys.byKid;
  const body = await response.json();
  const byKid = {};
  for (const jwk of body.keys || []) {
    byKid[jwk.kid] = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  }
  keys = { at: Date.now(), byKid };
  return byKid;
}

export function resetAccessKeys() {
  keys = { at: 0, byKid: {} };
}

export async function accessOk(request, env, now = Date.now()) {
  const token = request.headers.get("cf-access-jwt-assertion") || "";
  const parts = token.split(".");
  if (parts.length !== 3) return false;
  let header, claims;
  try {
    header = JSON.parse(new TextDecoder().decode(b64url(parts[0])));
    claims = JSON.parse(new TextDecoder().decode(b64url(parts[1])));
  } catch {
    return false;
  }
  if (header.alg !== "RS256" || !header.kid) return false;
  let byKid = await teamKeys(env.ACCESS_TEAM);
  if (!byKid[header.kid]) byKid = await teamKeys(env.ACCESS_TEAM, true); // keys rotate
  const key = byKid[header.kid];
  if (!key) return false;
  const signed = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
  let valid = false;
  try {
    valid = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64url(parts[2]), signed);
  } catch {
    return false;
  }
  if (!valid) return false;
  const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  const seconds = now / 1000;
  return (
    audiences.includes(env.ACCESS_AUD) &&
    claims.iss === `https://${env.ACCESS_TEAM}` &&
    typeof claims.exp === "number" &&
    claims.exp > seconds &&
    (typeof claims.nbf !== "number" || claims.nbf <= seconds + 60)
  );
}

// --- The page: plain HTML, one script, no outside files.

const PAGE = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Row Frog costs</title>
<style>
:root { --bg: #fbfbfa; --fg: #1d2421; --muted: #66706b; --line: #e3e6e4; --used: #2f7d5b; --other: #9aa7a1; --bar: #3b6f9e; --warn: #b5541c; }
@media (prefers-color-scheme: dark) { :root { --bg: #151917; --fg: #e8ece9; --muted: #9aa49f; --line: #2c3330; --used: #5fb48c; --other: #5f6b66; --bar: #6ea2d1; --warn: #e08a52; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
main { max-width: 1100px; margin: 0 auto; padding: 20px 16px 48px; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 17px; margin: 28px 0 8px; }
p.note, .muted { color: var(--muted); font-size: 13px; }
.controls { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; margin: 12px 0; }
select { font: inherit; padding: 4px 6px; background: var(--bg); color: var(--fg); border: 1px solid var(--line); border-radius: 6px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; }
.tile { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.tile b { display: block; font-size: 20px; font-variant-numeric: tabular-nums; }
.wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
th { font-weight: 600; color: var(--muted); font-size: 13px; }
td.n, th.n { text-align: right; }
td.vars { white-space: normal; color: var(--muted); font-size: 12px; min-width: 200px; }
.bar { height: 10px; background: var(--bar); border-radius: 2px; }
.split { display: flex; height: 10px; border-radius: 2px; overflow: hidden; min-width: 2px; }
.split .u { background: var(--used); } .split .o { background: var(--other); }
.legend span { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin: 0 4px 0 10px; vertical-align: -1px; }
.err { color: var(--warn); }
button { font: inherit; font-size: 13px; padding: 4px 10px; background: var(--bg); color: var(--fg); border: 1px solid var(--line); border-radius: 6px; cursor: pointer; }
.switch { display: inline-flex; } .switch button { border-radius: 0; } .switch button:first-child { border-radius: 6px 0 0 6px; } .switch button:last-child { border-radius: 0 6px 6px 0; border-left: 0; }
.switch button.on { background: var(--fg); color: var(--bg); border-color: var(--fg); }
.actions { display: flex; flex-wrap: wrap; gap: 6px; margin-left: auto; }
.lvl-ok { color: var(--used); } .lvl-warn, .lvl-alert { color: var(--warn); font-weight: 600; }
details pre { white-space: pre-wrap; font-size: 12px; border: 1px solid var(--line); border-radius: 8px; padding: 10px; overflow-x: auto; }
@media print {
  .controls .actions, .controls .switch, .controls select, .legend, td.barcell, th.barcell { display: none; }
  body { font-size: 11px; } main { max-width: none; padding: 0; }
  th, td { white-space: normal; padding: 3px 5px; }
  td.vars { min-width: 0; max-width: 220px; font-size: 9px; }
  .tiles { grid-template-columns: repeat(3, 1fr); }
  h2 { break-after: avoid; } tr { break-inside: avoid; }
}
</style>
</head>
<body>
<main>
<h1>Row Frog: what the calls cost</h1>
<p class="note">From the usage counter (D1): one line per day, job, service, category and part, sent by each job run. Open-Meteo "calls" are Open-Meteo's own count (1 per point and 10 variables); other services have requests only. Days are UTC.</p>
<div class="controls">
  <span class="switch" role="group" aria-label="Period"><button id="span-day" type="button" class="on">Day</button><button id="span-month" type="button">Month</button></span>
  <label><span id="day-label">Day</span> <select id="day"></select></label>
  <label>Service <select id="service"><option value="">all</option></select></label>
  <span class="legend muted"><span style="background:var(--used)"></span>used<span style="background:var(--other)"></span>other</span>
  <span class="actions">
    <button id="copy" type="button">Copy as text</button>
    <button id="md" type="button">Download .md</button>
    <button id="json" type="button">Download .json</button>
  </span>
</div>
<div id="status" class="muted">Loading…</div>
<section id="tiles" class="tiles"></section>
<h2 id="limits-title">Limits (daily budget check)</h2>
<div class="wrap"><table id="limits"></table></div>
<ul id="notes" class="muted"></ul>
<h2 id="lines-title">By category on the chosen day</h2>
<div class="wrap"><table id="lines"></table></div>
<h2 id="days-title">Open-Meteo per day</h2>
<div class="wrap"><table id="days"></table></div>
<h2>App side (requests to api.rowfrog.com by kind)</h2>
<div class="wrap"><table id="app"></table></div>
<details id="full"><summary><h2 style="display:inline">The budget check's whole report</h2></summary><pre id="report"></pre></details>
<p class="note">Totals per service and job (budget table) stay the basis of the daily limits check; this page only splits them. "Copy as text" puts this view, with the budget report, on the clipboard as Markdown.</p>
</main>
<script>
const fmt = (n, d = 0) => Number(n || 0).toLocaleString("en", { maximumFractionDigits: d, minimumFractionDigits: d });
const el = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
let data = { calls: [], budget: [], reports: [] };
let view = null; // what render() shows, for the export
let span = "day"; // "day" or "month": what the chosen key in the Day/Month select means
const OM_FREE = { day: 10000, month: 300000 }; // Open-Meteo's free limits (backend/rowfrog/limits.py)
const inSpan = (d, key) => (span === "day" ? d === key : d.slice(0, 7) === key);
const nextDay = (d) => new Date(Date.parse(d + "T00:00:00Z") + 86400000).toISOString().slice(0, 10);
const lastDayOf = (month) => new Date(Date.UTC(+month.slice(0, 4), +month.slice(5, 7), 0)).toISOString().slice(0, 10);

// Month view: one line per service, category, part and job, summed over the month's days
// (points: the most on one day; variables: all that occurred).
function merged(lines) {
  if (span === "day") return lines.slice();
  const by = new Map();
  for (const r of lines) {
    const k = [r.service, r.category, r.part, r.job].join("|");
    const m = by.get(k) || { ...r, calls: 0, requests: 0, failed: 0, offline: 0, points: 0, vars: new Set(), days: new Set() };
    m.calls += r.calls || 0; m.requests += r.requests || 0; m.failed += r.failed || 0; m.offline += r.offline || 0;
    m.points = Math.max(m.points, r.points || 0);
    for (const v of (r.variables || "").split(",")) if (v) m.vars.add(v);
    m.days.add(r.day);
    by.set(k, m);
  }
  return [...by.values()].map((m) => ({ ...m, variables: [...m.vars].sort().join(","), days: m.days.size }));
}

// Calls for a line: Open-Meteo counts its own calls; other services have requests only ("–").
const callsText = (r) => (r.service === "open-meteo" || r.calls ? fmt(r.calls, 1) : "–");

// The budget check that ran the morning after the chosen day (its "Calls by category" covers that day),
// else the latest one before it.
function reportFor(key) {
  const next = nextDay(span === "day" ? key : lastDayOf(key));
  const budget = (data.reports || []).filter((r) => r.kind === "budget" && r.day <= next).sort((a, b) => a.day.localeCompare(b.day));
  return budget.length ? budget[budget.length - 1] : null;
}

// Daily limits are measured on the busiest of the last 7 full days, monthly ones as projected to the month's end.
const periodText = (p) => (p === "day" ? "busiest day, last 7" : p === "month" ? "month, projected" : p);

function renderLimits(report) {
  const s = report && report.summary;
  const what = span === "day" ? "Daily limits" : "Monthly limits";
  el("limits-title").textContent = report ? what + " (budget check of " + report.day + ", " + report.time.slice(11, 16) + " UTC" + (s && s.level ? ", " + s.level : "") + ")" : what + " (daily budget check)";
  if (!s) {
    el("limits").innerHTML = '<tr><td class="muted">No budget check report for this day yet (the Pi sends one after each daily check).</td></tr>';
    el("notes").innerHTML = "";
    el("report").textContent = "";
    return [];
  }
  const rows = (s.services || []).filter((r) => r.period === span).sort((a, b) => b.share - a.share);
  el("limits").innerHTML = "<tr><th>Service</th><th>Period</th><th class=n>Used</th><th class=n>Limit</th><th class=n>Share</th><th class=barcell></th><th>Level</th></tr>" +
    (rows.length ? "" : '<tr><td class="muted" colspan="7">No ' + (span === "day" ? "daily" : "monthly") + " limits in this report.</td></tr>") +
    rows.map((r) => "<tr><td>" + esc(r.name || r.key) + "</td><td>" + esc(periodText(r.period)) + "</td><td class=n>" + fmt(r.used) + "</td><td class=n>" + fmt(r.limit) +
      "</td><td class=n>" + fmt(100 * r.share, 1) + ' %</td><td class="barcell" style="width:160px"><div class="bar" style="width:' + Math.min(100, Math.max(1, 100 * r.share)) +
      '%"></div></td><td class="lvl-' + esc(r.level) + '">' + esc(r.level) + "</td></tr>").join("");
  el("notes").innerHTML = (s.notes || []).map((n) => '<li class="lvl-' + esc(n.level) + '">' + esc(n.text) + "</li>").join("");
  el("report").textContent = report.markdown || "";
  return rows;
}

function render() {
  const day = el("day").value, service = el("service").value; // day: YYYY-MM-DD, or YYYY-MM in the month view
  const report = reportFor(day);
  const limits = renderLimits(report);
  const rows = merged(data.calls.filter((r) => inSpan(r.day, day) && r.job !== "app" && (!service || r.service === service)));
  const om = data.calls.filter((r) => inSpan(r.day, day) && r.service === "open-meteo");
  const counted = new Set(data.calls.filter((r) => inSpan(r.day, day)).map((r) => r.day)).size;
  const omCalls = om.reduce((s, r) => s + r.calls, 0);
  const usedCalls = om.filter((r) => r.part === "used").reduce((s, r) => s + r.calls, 0);
  const requests = rows.reduce((s, r) => s + r.requests, 0), failed = rows.reduce((s, r) => s + r.failed, 0);
  const total = data.budget.filter((r) => inSpan(r.day, day) && r.service === "open-meteo").reduce((s, r) => s + r.calls, 0);
  const tiles = [
    ["Open-Meteo calls", fmt(omCalls, 1)],
    ["… of the free " + span, fmt((100 * omCalls) / OM_FREE[span], 1) + " %"],
    ["… for used places", omCalls ? fmt((100 * usedCalls) / omCalls) + " %" : "–"],
    ["Requests (all services)", fmt(requests)],
    ["Failed", fmt(failed)],
    ["Budget total (Open-Meteo)", fmt(total, 1)],
  ];
  if (span === "month") tiles.push(["Days with lines", fmt(counted)], ["Open-Meteo a day (average)", counted ? fmt(omCalls / counted, 1) : "–"]);
  el("lines-title").textContent = span === "day" ? "By category on the chosen day" : "By category in the chosen month (summed; points: most on one day)";
  el("days-title").textContent = span === "day" ? "Open-Meteo per day (last 35 days)" : "Open-Meteo per day in the chosen month";
  el("tiles").innerHTML = tiles.map(([k, v]) => '<div class="tile"><span class="muted">' + k + "</span><b>" + v + "</b></div>").join("");
  const max = Math.max(1, ...rows.map((r) => r.calls || r.requests / 100));
  rows.sort((a, b) => a.service.localeCompare(b.service) || b.calls - a.calls || b.requests - a.requests);
  el("lines").innerHTML = "<tr><th>Service</th><th>Category</th><th>Part</th><th>Job</th><th class=n>Calls</th><th class=n>Requests</th><th class=n>Failed</th><th class=n>Points</th><th class=barcell></th><th>Variables</th></tr>" +
    rows.map((r) => "<tr><td>" + esc(r.service) + "</td><td>" + esc(r.category) + "</td><td>" + esc(r.part) + "</td><td>" + esc(r.job) +
      "</td><td class=n>" + callsText(r) + "</td><td class=n>" + fmt(r.requests) + "</td><td class=n>" + fmt(r.failed) + (r.offline ? " (" + fmt(r.offline) + " offline)" : "") +
      "</td><td class=n>" + fmt(r.points) + '</td><td class="barcell" style="width:120px"><div class="bar" style="width:' + Math.max(1, (100 * (r.calls || r.requests / 100)) / max) + '%"></div></td><td class="vars">' +
      esc((r.variables || "").replaceAll(",", ", ")) + "</td></tr>").join("");
  const days = [...new Set(data.calls.map((r) => r.day))].filter((d) => (span === "day" ? true : inSpan(d, day))).sort().reverse().slice(0, span === "day" ? 35 : 31);
  const perDay = days.map((d) => {
    const lines = data.calls.filter((r) => r.day === d && r.service === "open-meteo");
    const used = lines.filter((r) => r.part === "used").reduce((s, r) => s + r.calls, 0);
    const other = lines.filter((r) => r.part !== "used").reduce((s, r) => s + r.calls, 0);
    const cats = {};
    for (const r of lines) cats[r.category] = (cats[r.category] || 0) + r.calls;
    const best = Object.entries(cats).sort((a, b) => b[1] - a[1]).slice(0, 3);
    const top = best.map(([c, n]) => esc(c) + " " + fmt(n)).join(", ");
    const topText = best.map(([c, n]) => c + " " + fmt(n)).join(", ");
    return { d, used, other, top, topText };
  });
  const dayMax = Math.max(1, ...perDay.map((x) => x.used + x.other));
  el("days").innerHTML = "<tr><th>Day</th><th class=n>Calls</th><th class=n>Used</th><th class=barcell></th><th>Top categories</th></tr>" +
    perDay.map((x) => "<tr><td>" + x.d + "</td><td class=n>" + fmt(x.used + x.other, 1) + "</td><td class=n>" + ((x.used + x.other) ? fmt((100 * x.used) / (x.used + x.other)) + " %" : "–") +
      '</td><td class="barcell" style="width:220px"><div class="split" style="width:' + Math.max(1, (100 * (x.used + x.other)) / dayMax) + '%"><div class="u" style="flex:' + x.used + '"></div><div class="o" style="flex:' + x.other + '"></div></div></td><td class="muted">' + x.top + "</td></tr>").join("");
  const app = merged(data.calls.filter((r) => r.job === "app" && inSpan(r.day, day))).sort((a, b) => b.requests - a.requests);
  view = { span, day, service, tiles, limits, notes: (report && report.summary && report.summary.notes) || [], report, rows, perDay, app };
  el("app").innerHTML = app.length
    ? "<tr><th>Kind</th><th class=n>Requests</th></tr>" + app.map((r) => "<tr><td>" + esc(r.category) + "</td><td class=n>" + fmt(r.requests) + "</td></tr>").join("")
    : '<tr><td class="muted">No app-side lines for this ' + span + ' (the budget check sends them for the day before).</td></tr>';
}

// --- Export: the view as Markdown (to paste into a chat) or the raw data.

function cell(v) {
  return String(v ?? "").replace(/\\|/g, "\\\\|").replace(/\\n/g, " ");
}

function mdTable(head, rows) {
  return ["| " + head.join(" | ") + " |", "|" + head.map(() => "---").join("|") + "|", ...rows.map((r) => "| " + r.map(cell).join(" | ") + " |")].join("\\n");
}

function asMarkdown() {
  if (!view) return "";
  const v = view, out = [];
  out.push("# Row Frog costs, " + (v.span === "day" ? "day " : "month ") + v.day + " (UTC)" + (v.service ? ", service " + v.service : ""), "");
  out.push(v.tiles.map(([k, n]) => "- " + k + ": " + n).join("\\n"), "");
  if (v.report && v.report.summary) {
    out.push("## " + (v.span === "day" ? "Daily" : "Monthly") + " limits (budget check of " + v.report.day + ", " + v.report.time.slice(11, 16) + " UTC, " + (v.report.summary.level || "") + ")", "");
    out.push(mdTable(["Service", "Period", "Used", "Limit", "Share", "Level"],
      v.limits.map((r) => [r.name || r.key, periodText(r.period), fmt(r.used), fmt(r.limit), fmt(100 * r.share, 1) + " %", r.level])), "");
    if (v.notes.length) out.push(v.notes.map((n) => "- " + n.level + ": " + n.text).join("\\n"), "");
  } else {
    out.push("## Limits", "", "No budget check report for this " + v.span + " yet.", "");
  }
  out.push(v.span === "day" ? "## By category" : "## By category (month, summed; points: most on one day)", "");
  out.push(mdTable(["Service", "Category", "Part", "Job", "Calls", "Requests", "Failed", "Offline", "Points", "Variables"],
    v.rows.map((r) => [r.service, r.category, r.part, r.job, callsText(r), fmt(r.requests), fmt(r.failed), fmt(r.offline), fmt(r.points), (r.variables || "").replaceAll(",", ", ")])), "");
  out.push("## Open-Meteo per day", "");
  out.push(mdTable(["Day", "Calls", "Used", "Top categories"],
    v.perDay.map((x) => [x.d, fmt(x.used + x.other, 1), (x.used + x.other) ? fmt((100 * x.used) / (x.used + x.other)) + " %" : "–", x.topText])), "");
  out.push("## App side (requests to api.rowfrog.com by kind)", "");
  out.push(v.app.length ? mdTable(["Kind", "Requests"], v.app.map((r) => [r.category, fmt(r.requests)])) : "No app-side lines for this " + v.span + ".", "");
  if (v.report && v.report.markdown) out.push("## The budget check's whole report", "", v.report.markdown.trim(), "");
  return out.join("\\n");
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

el("copy").onclick = async () => {
  const text = asMarkdown();
  try {
    await navigator.clipboard.writeText(text);
    said(el("copy"), "Copied");
  } catch {
    const t = document.createElement("textarea");
    t.value = text;
    document.body.appendChild(t);
    t.select();
    const ok = document.execCommand("copy");
    t.remove();
    said(el("copy"), ok ? "Copied" : "Copy failed");
  }
};
el("md").onclick = () => save("rowfrog-costs-" + (view ? view.day : "") + ".md", asMarkdown(), "text/markdown");
el("json").onclick = () => save("rowfrog-costs-" + (view ? view.day : "") + ".json", JSON.stringify(data, null, 1), "application/json");
window.addEventListener("beforeprint", () => (el("full").open = true));

// The Day/Month select: days with lines, or the months they fall in (newest first).
function fillKeys(keep) {
  const days = [...new Set(data.calls.map((r) => r.day))].sort().reverse();
  const keys = span === "day" ? days : [...new Set(days.map((d) => d.slice(0, 7)))];
  el("day").innerHTML = keys.map((k) => "<option>" + k + "</option>").join("");
  if (keep && keys.includes(keep)) el("day").value = keep;
  el("day-label").textContent = span === "day" ? "Day" : "Month";
}

function setSpan(to) {
  if (to === span) return;
  const was = el("day").value;
  span = to;
  el("span-day").classList.toggle("on", span === "day");
  el("span-month").classList.toggle("on", span === "month");
  // Keep the place: a day goes to its month; a month goes to its newest day with lines.
  const days = [...new Set(data.calls.map((r) => r.day))].sort().reverse();
  fillKeys(span === "month" ? was.slice(0, 7) : days.find((d) => d.slice(0, 7) === was));
  if (days.length) render();
}

fetch("/costs/data?days=62", { credentials: "same-origin" })
  .then((r) => (r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status))))
  .then((body) => {
    data = body;
    const days = [...new Set(body.calls.map((r) => r.day))].sort().reverse();
    fillKeys();
    const services = [...new Set(body.calls.filter((r) => r.job !== "app").map((r) => r.service))].sort();
    el("service").innerHTML += services.map((s) => "<option>" + esc(s) + "</option>").join("");
    el("status").textContent = days.length ? "" : "No call lines yet.";
    if (days.length) render();
    el("day").onchange = el("service").onchange = render;
    el("span-day").onclick = () => setSpan("day");
    el("span-month").onclick = () => setSpan("month");
  })
  .catch((e) => { el("status").className = "err"; el("status").textContent = "Could not load the data: " + e.message; });
</script>
</body>
</html>`;
