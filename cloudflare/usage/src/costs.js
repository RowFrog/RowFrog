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
//   The page itself is in costs-page.js.
//
// Neither path is a /v1 route, so opening the page never counts as use.

import { PAGE } from "./costs-page.js";
import { DETAIL_DAYS } from "./retention.js";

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
    return new Response(JSON.stringify(await costsData(env, url)), {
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
      "SELECT day, job, service, category, part, requests, failed, offline, points, calls, variables FROM calls WHERE day >= ? AND day <= ? ORDER BY day"
    ).bind(lineFrom, to)
    : env.DB.prepare(
      "SELECT substr(day, 1, 7) AS day, job, service, category, part, SUM(requests) AS requests, SUM(failed) AS failed, SUM(offline) AS offline, " +
        "MAX(points) AS points, SUM(calls) AS calls, MAX(variables) AS variables FROM calls WHERE day >= ? AND day <= ? GROUP BY substr(day, 1, 7), job, service, category, part ORDER BY 1"
    ).bind(lineFrom, to);
  const [lines, months, budget, reports, latest, runs] = await Promise.all([
    lineQuery.all(),
    // Monthly totals for the months in the period whose day lines are already deleted.
    env.DB.prepare(
      "SELECT month AS day, job, service, category, part, requests, failed, offline, points, calls, '' AS variables FROM call_months WHERE month >= ? AND month <= ? AND month <= ? ORDER BY month"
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
