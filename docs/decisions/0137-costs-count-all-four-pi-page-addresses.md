# 0137. The Costs page counts all four Pi page addresses

- Date: 2026-12-25
- Status: accepted (owner, 25 Dec 2026, project chat: "Agreed, all four")
- Where: `backend/rowfrog/cloudflare_usage.py` (`MONITOR_HOSTS`, `MONITOR_KINDS`, `app_query`, `app_kinds`), `backend/rowfrog/call_costs.py` (`app_post`), `cloudflare/usage/src/costs-page.js` (`appKind`).
- Replaces: the single address `monitor.rowfrog.com` in decision 0098, which never went live.

## Decision

- The Pi pages get the addresses `monitors.rowfrog.com` (all Pis) and one per Pi: `monitors-rowfrog.rowfrog.com`, `monitors-raspiminga.rowfrog.com`, `monitors-raspiwoid.rowfrog.com`.
- The daily budget check counts every request to each of the four from Cloudflare's request analytics, as before for the one address: one kind per address, named by its first label (`monitors`, `monitors-rowfrog`, …).
- Each goes to the counter as service `monitor` with that label as category (category `page` is gone), never as `rowfrog-api`. The Costs page shows each line by its full address.

## Why

- With only the shared address counted, visits to a single Pi's own page would stay uncounted. Four addresses cost one small change and nothing per day: the counts come from the same analytics query.

## Effect

- None of the four addresses is live yet (25 Dec 2026), so the lines read 0 until the Pi project switches them on. The Worker needs a deploy for the Costs page part.
