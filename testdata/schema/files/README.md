# Files RowFrog and the Pi's own jobs pass to each other

One JSON Schema per file and one sample (`samples/`). The side that **writes** a file owns its schema and sample, and its own tests check what it writes against the schema. The side that **reads** it tests its reader against the sample at a pinned RowFrog commit. Agreed with the Pi project on 29 Nov 2026 (optimization map, rank 9).

| File | Written by | Read by | Schema |
|---|---|---|---|
| `sources-status.json` | RowFrog (`backend/rowfrog/source_status.py`) | the Pi's connection monitor and the Pi's script folder | `sources-status.schema.json` |
| `services-state.json` | the Pi's connection monitor | RowFrog (`backend/rowfrog/call_log.py` `net_state`/`services_state`, `backend/rowfrog/outage.py`) | to come from the Pi project as a PR: `services-state.schema.json` and `samples/services-state.json` |

Rules (as for `/v1`, `testdata/schema/v1`): adding a field is fine; removing, renaming or retyping one needs a new `version`. `backend/tests/test_file_schemas.py` checks every sample against its schema, RowFrog's writer against `sources-status.schema.json`, and RowFrog's readers against `samples/services-state.json` once it is here. The checker knows only `type`, `enum`, `required`, `properties`, `items` and `additionalProperties`.
