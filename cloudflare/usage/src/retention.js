// How long the usage counter keeps what (decision 0075).
//
// Day lines (calls), daily totals (budget), budget reports and club/lake loads (hits) are kept
// 25 months, so a month can be compared with the same month a year before, and this winter with
// the last. Monthly totals of the call lines (call_months) are kept for good. Job runs and the
// marks of runs already added (call_runs) are kept KEEP_DAYS (120 days, index.js).
// What each club and lake cost per day (places, decision 0076) is kept 13 months, its monthly
// totals (place_months) for good.

export const DETAIL_DAYS = 25 * 31;
export const PLACE_DAYS = 13 * 31;

// The current and the previous month's totals made again from the day lines (a late outbox
// line can still change last month). Reads about two months of lines, writes one row per line kind.
export function monthTotals(env, now = Date.now()) {
  const first = new Date(now);
  first.setUTCDate(1);
  first.setUTCMonth(first.getUTCMonth() - 1);
  const since = first.toISOString().slice(0, 10);
  return [
    // About 1,000 places a month: about 2,000 rows written a night (both months).
    env.DB.prepare(
      "INSERT OR REPLACE INTO place_months (month, kind, id, used, fresh, points, calls, days) " +
        "SELECT substr(day, 1, 7), kind, id, SUM(used), SUM(fresh), SUM(points), SUM(calls), COUNT(*) " +
        "FROM places WHERE day >= ? GROUP BY substr(day, 1, 7), kind, id"
    ).bind(since),
    env.DB.prepare(
      "INSERT OR REPLACE INTO call_months (month, job, service, category, part, requests, failed, offline, points, calls, days, bytes_in, bytes_out) " +
        "SELECT substr(day, 1, 7), job, service, category, part, SUM(requests), SUM(failed), SUM(offline), MAX(points), SUM(calls), COUNT(*), SUM(bytes_in), SUM(bytes_out) " +
        "FROM calls WHERE day >= ? GROUP BY substr(day, 1, 7), job, service, category, part"
    ).bind(since),
  ];
}

