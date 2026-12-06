-- Decision 0098 (6 Dec 2026): call lines carry their bytes. schema.sql creates new databases with
-- these columns; an existing database gets them once, with this file, BEFORE the Worker that
-- writes them is deployed (the old Worker keeps working with the new columns: they default to 0):
--   npx wrangler d1 execute rowfrog-usage --remote --file cloudflare/usage/migrations/0098-call-bytes.sql
-- Run it once only: a second run fails with "duplicate column name" and changes nothing.
ALTER TABLE calls ADD COLUMN bytes_in INTEGER NOT NULL DEFAULT 0;
ALTER TABLE calls ADD COLUMN bytes_out INTEGER NOT NULL DEFAULT 0;
ALTER TABLE call_months ADD COLUMN bytes_in INTEGER NOT NULL DEFAULT 0;
ALTER TABLE call_months ADD COLUMN bytes_out INTEGER NOT NULL DEFAULT 0;
