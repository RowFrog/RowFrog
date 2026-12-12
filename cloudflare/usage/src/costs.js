// The Costs page (decision 0069): what each kind of outside call costs, from the
// call lines in D1 (table calls, written once per job run) and the daily totals
// (table budget). Served by the usage counter at api.rowfrog.com/costs, behind
// Cloudflare Access: only a request that carries a valid Access token for this
// application gets the page or its data. Until the Worker knows the Access
// application (secrets ACCESS_TEAM, e.g. "rowfrog.cloudflareaccess.com", and
// ACCESS_AUD, the application's audience tag) the page does not exist (404).
//
//   GET /costs              the page
//   GET /costs/data?from=YYYY-MM-DD&to=YYYY-MM-DD (or ?days=35: the last days) its data:
//       {from, to, grain, lines, budget, reports, report_latest, runs, run_days}
//       lines: the call lines per day, or per month (grain "month") for periods over 93 days,
//              from call_months for months whose day lines are gone (decision 0075);
//       budget: the jobs' daily totals; reports: the budget check's summaries (no text);
//       report_latest: the newest report up to the day after `to`, with its text;
//       runs: the job runs of the last RUN_DAYS days of the period (decision 0074).
//   GET /costs/places?from=YYYY-MM-DD&to=YYYY-MM-DD[&kind=club|lake&id=…] what each club and lake
//       cost (decision 0076), loaded only when the page's "Clubs and lakes" part is opened:
//       {from, to, grain, places: [{kind, id, used, fresh, points, calls, days, loads}], series}
//       per place over the period (used: days it was used; loads: real app loads from hits);
//       with kind and id also that place's series per day (or per month, grain "month").
//       Periods over 93 days add up per month; months whose day rows are gone (13 months)
//       come from place_months.
//   The page itself is in costs-page.js.
//
// Neither path is a /v1 route, so opening the page never counts as use.

import { PAGE } from "./costs-page.js";
import { DETAIL_DAYS, PLACE_DAYS } from "./retention.js";

const RUN_DAYS = 14; // runs on the page: about 50 a day with their summaries
const DAY_LINES_MAX = 93; // longer periods get the call lines added up per month (fewer rows to send)
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

// A stored run with its summary and failures as data again.
export function runRow(row) {
  const parse = (text, empty) => {
    try {
      return JSON.parse(text);
    } catch {
      return empty;
    }
  };
  return { ...row, summary: parse(row.summary, {}), failures: parse(row.failures, []) };
}

export function isCostsPath(pathname) {
  return pathname === "/costs" || pathname === "/costs/" || pathname === "/costs/data" || pathname === "/costs/places";
}

// A stored report with its summary as data again.
export function withSummary(row) {
  let summary = null;
  try {
    summary = JSON.parse(row.summary);
  } catch {
    // Older reports have no summary or not as JSON: they show without one.
  }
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
  if (url.pathname === "/costs/data" || url.pathname === "/costs/places") {
    const data = url.pathname === "/costs/data" ? await costsData(env, url) : await placesData(env, url);
    return new Response(JSON.stringify(data), {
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

function utcDay(offset = 0) {
  return new Date(Date.now() + offset * 86400000).toISOString().slice(0, 10);
}

function shift(day, n) {
  return new Date(Date.parse(day + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10);
}

// The period asked for: from/to (oldest DETAIL_DAYS back for day lines; monthly totals reach further), or ?days.
export function period(url, today = utcDay()) {
  let from = url.searchParams.get("from") || "", to = url.searchParams.get("to") || "";
  if (!ISO_DAY.test(to)) to = today;
  if (!ISO_DAY.test(from)) {
    const n = Math.min(Math.max(parseInt(url.searchParams.get("days") || "", 10) || 35, 1), DETAIL_DAYS);
    from = shift(to, -(n - 1));
  }
  if (from > to) [from, to] = [to, from];
  const oldest = shift(today, -10 * 366);
  return { from: from < oldest ? oldest : from, to };
}

async function costsData(env, url) {
  const { from, to } = period(url);
  const days = Math.round((Date.parse(to) - Date.parse(from)) / 86400000) + 1;
  const grain = days > DAY_LINES_MAX ? "month" : "day";
  const runsFrom = shift(to, -(RUN_DAYS - 1)) > from ? shift(to, -(RUN_DAYS - 1)) : from;
  // The month in which day lines start to be deleted, and older ones, come from call_months whole.
  const cut = utcDay(-DETAIL_DAYS).slice(0, 7);
  const firstDetail = new Date(Date.UTC(Number(cut.slice(0, 4)), Number(cut.slice(5, 7)), 1)).toISOString().slice(0, 10);
  const lineFrom = from > firstDetail ? from : firstDetail;
  const lineQuery = grain === "day"
    ? env.DB.prepare(
      "SELECT day, job, service, category, part, requests, failed, offline, points, calls, variables, bytes_in, bytes_out FROM calls WHERE day >= ? AND day <= ? ORDER BY day"
    ).bind(lineFrom, to)
    : env.DB.prepare(
      "SELECT substr(day, 1, 7) AS day, job, service, category, part, SUM(requests) AS requests, SUM(failed) AS failed, SUM(offline) AS offline, " +
        "MAX(points) AS points, SUM(calls) AS calls, MAX(variables) AS variables, SUM(bytes_in) AS bytes_in, SUM(bytes_out) AS bytes_out FROM calls WHERE day >= ? AND day <= ? GROUP BY substr(day, 1, 7), job, service, category, part ORDER BY 1"
    ).bind(lineFrom, to);
  const [lines, months, budget, reports, latest, runs] = await Promise.all([
    lineQuery.all(),
    // Monthly totals for the months in the period whose day lines are already deleted.
    env.DB.prepare(
      "SELECT month AS day, job, service, category, part, requests, failed, offline, points, calls, '' AS variables, bytes_in, bytes_out FROM call_months WHERE month >= ? AND month <= ? AND month <= ? ORDER BY month"
    ).bind(from.slice(0, 7), to.slice(0, 7), cut).all(),
    env.DB.prepare("SELECT day, service, job, calls FROM budget WHERE day >= ? AND day <= ? ORDER BY day").bind(from, to).all(),
    env.DB.prepare("SELECT day, kind, time, summary FROM reports WHERE day >= ? AND day <= ? ORDER BY day").bind(from, shift(to, 1)).all(),
    env.DB.prepare("SELECT day, kind, time, summary, markdown FROM reports WHERE kind = 'budget' AND day <= ? ORDER BY day DESC LIMIT 1").bind(shift(to, 1)).first(),
    env.DB.prepare("SELECT run, day, job, start, seconds, status, net, summary, failures FROM runs WHERE day >= ? AND day <= ? ORDER BY start DESC").bind(runsFrom, to).all(),
  ]);
  const old = months.results || [];
  return {
    from, to, grain: old.length && grain === "day" ? "mixed" : grain,
    lines: [...old, ...lines.results],
    budget: budget.results,
    reports: reports.results.map(withSummary),
    report_latest: latest ? withSummary(latest) : null,
    runs: runs.results.map(runRow),
    run_days: Math.round((Date.parse(to) - Date.parse(runsFrom)) / 86400000) + 1,
  };
}

// The first day of the month after the one in which day rows start to be deleted: from there on
// all day rows are there; older months come from the monthly totals whole.
function firstWholeMonth(keepDays) {
  const cut = utcDay(-keepDays).slice(0, 7);
  return { cut, first: new Date(Date.UTC(Number(cut.slice(0, 4)), Number(cut.slice(5, 7)), 1)).toISOString().slice(0, 10) };
}

const PLACE_ID = /^[a-z0-9][a-z0-9-]{0,79}$/;

export async function placesData(env, url) {
  const { from, to } = period(url);
  const days = Math.round((Date.parse(to) - Date.parse(from)) / 86400000) + 1;
  const { cut, first } = firstWholeMonth(PLACE_DAYS);
  const rowFrom = from > first ? from : first;
  const kind = url.searchParams.get("kind") || "", id = url.searchParams.get("id") || "";
  const one = (kind === "club" || kind === "lake") && PLACE_ID.test(id);
  // Totals per place: day rows plus the monthly totals of months whose day rows are gone.
  const totals = env.DB.prepare(
    "SELECT kind, id, SUM(used) AS used, SUM(fresh) AS fresh, SUM(points) AS points, SUM(calls) AS calls, SUM(days) AS days FROM (" +
      "SELECT kind, id, used, fresh, points, calls, 1 AS days FROM places WHERE day >= ? AND day <= ? " +
      "UNION ALL SELECT kind, id, used, fresh, points, calls, days FROM place_months WHERE month >= ? AND month <= ? AND month <= ?" +
      ") GROUP BY kind, id ORDER BY calls DESC"
  ).bind(rowFrom, to, from.slice(0, 7), to.slice(0, 7), cut);
  const loads = env.DB.prepare("SELECT kind, id, SUM(n) AS n FROM hits WHERE day >= ? AND day <= ? GROUP BY kind, id").bind(from, to);
  const grain = days > 93 ? "month" : "day";
  const queries = [totals.all(), loads.all()];
  if (one) {
    const key = grain === "day" ? "day" : "substr(day, 1, 7)";
    queries.push(
      env.DB.prepare(
        `SELECT ${key} AS day, SUM(used) AS used, SUM(fresh) AS fresh, SUM(points) AS points, SUM(calls) AS calls FROM places ` +
          `WHERE kind = ? AND id = ? AND day >= ? AND day <= ? GROUP BY ${key} ORDER BY 1`
      ).bind(kind, id, rowFrom, to).all(),
      env.DB.prepare(
        "SELECT month AS day, used, fresh, points, calls FROM place_months WHERE kind = ? AND id = ? AND month >= ? AND month <= ? AND month <= ? ORDER BY month"
      ).bind(kind, id, from.slice(0, 7), to.slice(0, 7), cut).all(),
      env.DB.prepare(
        `SELECT ${grain === "day" ? "day" : "substr(day, 1, 7)"} AS day, SUM(n) AS n FROM hits WHERE kind = ? AND id = ? AND day >= ? AND day <= ? GROUP BY 1`
      ).bind(kind, id, from, to).all()
    );
  }
  const [t, l, rows, months, hits] = await Promise.all(queries);
  const loadOf = new Map(l.results.map((r) => [`${r.kind}/${r.id}`, r.n]));
  const places = t.results.map((r) => ({ ...r, loads: loadOf.get(`${r.kind}/${r.id}`) || 0 }));
  // Places loaded in the app but never loaded fresh by a run in the period still show up.
  const listed = new Set(places.map((p) => `${p.kind}/${p.id}`));
  for (const r of l.results) {
    if (!listed.has(`${r.kind}/${r.id}`)) places.push({ kind: r.kind, id: r.id, used: 0, fresh: 0, points: 0, calls: 0, days: 0, loads: r.n });
  }
  const out = { from, to, grain: months && months.results.length && grain === "day" ? "mixed" : grain, places };
  if (one) {
    const hitOf = new Map(hits.results.map((r) => [r.day, r.n]));
    const series = [...months.results, ...rows.results].map((r) => ({ ...r, loads: hitOf.get(r.day) || 0 }));
    const have = new Set(series.map((r) => r.day));
    for (const [d, n] of hitOf) if (!have.has(d)) series.push({ day: d, used: 0, fresh: 0, points: 0, calls: 0, loads: n });
    out.place = { kind, id };
    out.series = series.sort((a, b) => (a.day < b.day ? -1 : 1));
  }
  return out;
}
