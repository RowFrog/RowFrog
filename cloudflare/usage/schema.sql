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
