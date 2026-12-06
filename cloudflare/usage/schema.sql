-- How often each club's forecast and each lake's view was loaded, per day (UTC).
-- Nothing about who loaded it is stored.
CREATE TABLE IF NOT EXISTS hits (
  day TEXT NOT NULL,
  kind TEXT NOT NULL,  -- 'club' or 'lake'
  id TEXT NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (day, kind, id)
);

-- Calls the backend's jobs made to outside services, per day (UTC), as the services count them.
CREATE TABLE IF NOT EXISTS budget (
  day TEXT NOT NULL,
  service TEXT NOT NULL,  -- 'open-meteo', 'copernicus'
  job TEXT NOT NULL,
  calls REAL NOT NULL,
  PRIMARY KEY (day, service, job)
);

-- The same calls by category (backend/rowfrog/call_log.py, decision 0069): per day, job, service,
-- category ('club-48h', 'sleet', 'radar', ...) and part ('used', 'other' or 'all').
-- Open-Meteo lines also have the points, Open-Meteo's count and the variables asked for.
CREATE TABLE IF NOT EXISTS calls (
  day TEXT NOT NULL,
  job TEXT NOT NULL,
  service TEXT NOT NULL,
  category TEXT NOT NULL,
  part TEXT NOT NULL,
  requests INTEGER NOT NULL,
  failed INTEGER NOT NULL,
  offline INTEGER NOT NULL,  -- failed while the Pi's network was down (the Pi's connection monitor)
  points INTEGER NOT NULL,
  calls REAL NOT NULL,
  variables TEXT NOT NULL,   -- comma-separated, the last run's
  bytes_in INTEGER NOT NULL DEFAULT 0,   -- received, as it crossed the network (decision 0098)
  bytes_out INTEGER NOT NULL DEFAULT 0,  -- sent (R2 uploads: the files' bytes)
  PRIMARY KEY (day, job, service, category, part)
);

-- The runs already added to calls, so a run sent again (its answer got lost) is not added twice.
CREATE TABLE IF NOT EXISTS call_runs (
  run TEXT PRIMARY KEY,
  day TEXT NOT NULL
);

-- The daily budget check's report (scripts/budget_check.py on the Pi), so the Costs page can show
-- the limits next to the calls: one row per day and kind ('budget'), sent again = replaced.
-- summary is budget-latest.json (limits.summary), markdown the whole report.
CREATE TABLE IF NOT EXISTS reports (
  day TEXT NOT NULL,
  kind TEXT NOT NULL,
  time TEXT NOT NULL,
  summary TEXT NOT NULL,
  markdown TEXT NOT NULL,
  PRIMARY KEY (day, kind)
);

-- Each job run as a whole (decision 0074), sent with its call lines (POST /calls, "info"):
-- when it started (UTC), how long it took, how it ended, the Pi's network state, the job's own
-- summary (JSON: the forecast run's clubs and lakes fresh/kept/none, forecasts, lake views ...)
-- and its failed requests by service and category with their reasons (JSON).
CREATE TABLE IF NOT EXISTS runs (
  run TEXT PRIMARY KEY,
  day TEXT NOT NULL,
  job TEXT NOT NULL,
  start TEXT NOT NULL,
  seconds INTEGER NOT NULL,
  status TEXT NOT NULL,
  net TEXT NOT NULL,
  summary TEXT NOT NULL,
  failures TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_day ON runs (day);

-- Monthly totals of the call lines (decision 0075), kept for good: the nightly job adds up the
-- current and the previous month from calls, so they stay after the day lines are deleted
-- (25 months). points: the most on one day; calls/requests/failed/offline: summed.
CREATE TABLE IF NOT EXISTS call_months (
  month TEXT NOT NULL,       -- YYYY-MM (UTC)
  job TEXT NOT NULL,
  service TEXT NOT NULL,
  category TEXT NOT NULL,
  part TEXT NOT NULL,
  requests INTEGER NOT NULL,
  failed INTEGER NOT NULL,
  offline INTEGER NOT NULL,
  points INTEGER NOT NULL,
  calls REAL NOT NULL,
  days INTEGER NOT NULL,     -- days with lines
  bytes_in INTEGER NOT NULL DEFAULT 0,   -- summed (decision 0098)
  bytes_out INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (month, job, service, category, part)
);

-- What each club and lake cost, per day (UTC), sent once by the Pi's forecast run after the day
-- ended (backend/rowfrog/place_log.py, decision 0076): used (loaded in the app that day, as the
-- run saw it), fresh (runs that loaded its weather new), points (its share of the launch points
-- or its grid points, added up over those runs) and calls (its calculated share of the run's
-- Open-Meteo calls for club weather or lake views; one request carries many points, so this is
-- a share, not a measurement). Kept 13 months, then in place_months.
CREATE TABLE IF NOT EXISTS places (
  day TEXT NOT NULL,
  kind TEXT NOT NULL,  -- 'club' or 'lake'
  id TEXT NOT NULL,
  used INTEGER NOT NULL,
  fresh INTEGER NOT NULL,
  points REAL NOT NULL,
  calls REAL NOT NULL,
  PRIMARY KEY (day, kind, id)
);

-- Monthly totals of places (decision 0076), kept for good; the nightly job adds up the current
-- and the previous month again. used: days the place was used.
CREATE TABLE IF NOT EXISTS place_months (
  month TEXT NOT NULL,  -- YYYY-MM (UTC)
  kind TEXT NOT NULL,
  id TEXT NOT NULL,
  used INTEGER NOT NULL,
  fresh INTEGER NOT NULL,
  points REAL NOT NULL,
  calls REAL NOT NULL,
  days INTEGER NOT NULL,
  PRIMARY KEY (month, kind, id)
);
