# 0086. Two supported hooks for offline runs: RW_TRANSPORT and RW_FROZEN_NOW

- Date: 2026-11-30
- Status: decided (owner, optimization map thread, 29 Nov 2026 23:57 CET (22:57 UTC): "About 1-4: Go." on rank 14: hooks, then the harness into the Pi's script folder, then the calibration tool, then the runs on the three Pis)
- Where: `backend/rowfrog/offline.py`, `scripts/publish_static.py` (calls `offline.install()` after its imports), `backend/tests/test_offline_hooks.py`, `docs/handbook.md`.

## Decision

- `RW_TRANSPORT=<module or file.py>:<function>`: every request any httpx client makes is answered by that function (an `httpx.Request` in, an `httpx.Response` or a coroutine of one out). Nothing reaches the network. Retry pauses (`asyncio.sleep`) and the Open-Meteo pacing are skipped; an async handler can still take as long as a real answer with `offline.real_sleep`. The answers go through the same counting as real ones (call log, sources status).
- `RW_FROZEN_NOW=<ISO time with offset>`: `datetime.now()` in every RowFrog module and in the publisher returns that time, so two runs build the very same files.
- Refused together with `PUBLISH_UPLOAD`: a run on sample data never uploads.
- The publisher installs them at import, so its "spawn" workers have them too. Unset, nothing changes.
- These two are the contract with the Pi simulator (the Pi project's harness): it names only them, and the test keeps them working.

## Why

The simulator of 22 Nov 2026 patched RowFrog's internals: httpx's client constructors, the `datetime` name in two modules, `open_meteo._pace`, `asyncio.sleep`. Any of those names can change without anyone noticing, and the simulator then breaks or, worse, measures something else. The Pi project wants to build on the simulator (re-measuring each Pi several times), so the hooks belong to RowFrog, with a test.

## Turned down

- Leaving the patches in the harness and listing them in the Pi side's contract: they still break unseen.
- A clock function every module calls instead of `datetime.now()`: touches dozens of call sites for the same result.
