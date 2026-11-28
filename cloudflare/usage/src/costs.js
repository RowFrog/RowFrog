// The Costs page (decision 0069): what each kind of outside call costs, from the
// call lines in D1 (table calls, written once per job run) and the daily totals
// (table budget). Served by the usage counter at api.rowfrog.com/costs, behind
// Cloudflare Access: only a request that carries a valid Access token for this
// application gets the page or its data. Until the Worker knows the Access
// application (secrets ACCESS_TEAM, e.g. "rowfrog.cloudflareaccess.com", and
// ACCESS_AUD, the application's audience tag) the page does not exist (404).
//
//   GET /costs              the page
//   GET /costs/data?days=35 its data: {days, calls: [...], budget: [...]}
//
// Neither path is a /v1 route, so opening the page never counts as use.

const KEEP_DAYS = 120;

export function isCostsPath(pathname) {
  return pathname === "/costs" || pathname === "/costs/" || pathname === "/costs/data";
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
    const [calls, budget] = await Promise.all([
      env.DB.prepare(
        "SELECT day, job, service, category, part, requests, failed, offline, points, calls, variables FROM calls WHERE day >= ? ORDER BY day"
      ).bind(since).all(),
      env.DB.prepare("SELECT day, service, job, calls FROM budget WHERE day >= ? ORDER BY day").bind(since).all(),
    ]);
    return new Response(JSON.stringify({ days: n, calls: calls.results, budget: budget.results }), {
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
</style>
</head>
<body>
<main>
<h1>Row Frog: what the calls cost</h1>
<p class="note">From the usage counter (D1): one line per day, job, service, category and part, sent by each job run. Open-Meteo "calls" are Open-Meteo's own count (1 per point and 10 variables); other services have requests only. Days are UTC.</p>
<div class="controls">
  <label>Day <select id="day"></select></label>
  <label>Service <select id="service"><option value="">all</option></select></label>
  <span class="legend muted"><span style="background:var(--used)"></span>used<span style="background:var(--other)"></span>other</span>
</div>
<div id="status" class="muted">Loading…</div>
<section id="tiles" class="tiles"></section>
<h2>By category on the chosen day</h2>
<div class="wrap"><table id="lines"></table></div>
<h2>Open-Meteo per day</h2>
<div class="wrap"><table id="days"></table></div>
<h2>App side (requests to api.rowfrog.com by kind)</h2>
<div class="wrap"><table id="app"></table></div>
<p class="note">Totals per service and job (budget table) stay the basis of the daily limits check; this page only splits them.</p>
</main>
<script>
const fmt = (n, d = 0) => Number(n || 0).toLocaleString("en", { maximumFractionDigits: d, minimumFractionDigits: d });
const el = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
let data = { calls: [], budget: [] };

function render() {
  const day = el("day").value, service = el("service").value;
  const rows = data.calls.filter((r) => r.day === day && r.job !== "app" && (!service || r.service === service));
  const om = data.calls.filter((r) => r.day === day && r.service === "open-meteo");
  const omCalls = om.reduce((s, r) => s + r.calls, 0);
  const usedCalls = om.filter((r) => r.part === "used").reduce((s, r) => s + r.calls, 0);
  const requests = rows.reduce((s, r) => s + r.requests, 0), failed = rows.reduce((s, r) => s + r.failed, 0);
  const total = data.budget.filter((r) => r.day === day && r.service === "open-meteo").reduce((s, r) => s + r.calls, 0);
  el("tiles").innerHTML = [
    ["Open-Meteo calls", fmt(omCalls, 1)],
    ["… of the free day", fmt(omCalls / 100, 1) + " %"],
    ["… for used places", omCalls ? fmt((100 * usedCalls) / omCalls) + " %" : "–"],
    ["Requests (all services)", fmt(requests)],
    ["Failed", fmt(failed)],
    ["Budget total (Open-Meteo)", fmt(total, 1)],
  ].map(([k, v]) => '<div class="tile"><span class="muted">' + k + "</span><b>" + v + "</b></div>").join("");
  const max = Math.max(1, ...rows.map((r) => r.calls || r.requests / 100));
  rows.sort((a, b) => a.service.localeCompare(b.service) || b.calls - a.calls || b.requests - a.requests);
  el("lines").innerHTML = "<tr><th>Service</th><th>Category</th><th>Part</th><th>Job</th><th class=n>Calls</th><th class=n>Requests</th><th class=n>Failed</th><th class=n>Points</th><th></th><th>Variables</th></tr>" +
    rows.map((r) => "<tr><td>" + esc(r.service) + "</td><td>" + esc(r.category) + "</td><td>" + esc(r.part) + "</td><td>" + esc(r.job) +
      "</td><td class=n>" + fmt(r.calls, 1) + "</td><td class=n>" + fmt(r.requests) + "</td><td class=n>" + fmt(r.failed) + (r.offline ? " (" + fmt(r.offline) + " offline)" : "") +
      "</td><td class=n>" + fmt(r.points) + '</td><td style="width:120px"><div class="bar" style="width:' + Math.max(1, (100 * (r.calls || r.requests / 100)) / max) + '%"></div></td><td class="vars">' +
      esc((r.variables || "").replaceAll(",", ", ")) + "</td></tr>").join("");
  const days = [...new Set(data.calls.map((r) => r.day))].sort().reverse();
  const perDay = days.map((d) => {
    const lines = data.calls.filter((r) => r.day === d && r.service === "open-meteo");
    const used = lines.filter((r) => r.part === "used").reduce((s, r) => s + r.calls, 0);
    const other = lines.filter((r) => r.part !== "used").reduce((s, r) => s + r.calls, 0);
    const cats = {};
    for (const r of lines) cats[r.category] = (cats[r.category] || 0) + r.calls;
    const top = Object.entries(cats).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([c, n]) => esc(c) + " " + fmt(n)).join(", ");
    return { d, used, other, top };
  });
  const dayMax = Math.max(1, ...perDay.map((x) => x.used + x.other));
  el("days").innerHTML = "<tr><th>Day</th><th class=n>Calls</th><th class=n>Used</th><th></th><th>Top categories</th></tr>" +
    perDay.map((x) => "<tr><td>" + x.d + "</td><td class=n>" + fmt(x.used + x.other, 1) + "</td><td class=n>" + ((x.used + x.other) ? fmt((100 * x.used) / (x.used + x.other)) + " %" : "–") +
      '</td><td style="width:220px"><div class="split" style="width:' + Math.max(1, (100 * (x.used + x.other)) / dayMax) + '%"><div class="u" style="flex:' + x.used + '"></div><div class="o" style="flex:' + x.other + '"></div></div></td><td class="muted">' + x.top + "</td></tr>").join("");
  const app = data.calls.filter((r) => r.job === "app" && r.day === day).sort((a, b) => b.requests - a.requests);
  el("app").innerHTML = app.length
    ? "<tr><th>Kind</th><th class=n>Requests</th></tr>" + app.map((r) => "<tr><td>" + esc(r.category) + "</td><td class=n>" + fmt(r.requests) + "</td></tr>").join("")
    : '<tr><td class="muted">No app-side lines for this day (the budget check sends them for the day before).</td></tr>';
}

fetch("/costs/data?days=35", { credentials: "same-origin" })
  .then((r) => (r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status))))
  .then((body) => {
    data = body;
    const days = [...new Set(body.calls.map((r) => r.day))].sort().reverse();
    el("day").innerHTML = days.map((d) => "<option>" + d + "</option>").join("");
    const services = [...new Set(body.calls.filter((r) => r.job !== "app").map((r) => r.service))].sort();
    el("service").innerHTML += services.map((s) => "<option>" + esc(s) + "</option>").join("");
    el("status").textContent = days.length ? "" : "No call lines yet.";
    if (days.length) render();
    el("day").onchange = el("service").onchange = render;
  })
  .catch((e) => { el("status").className = "err"; el("status").textContent = "Could not load the data: " + e.message; });
</script>
</body>
</html>`;
