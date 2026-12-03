# 0088. The app runs on Python 3.15.2

- Date: 2026-12-03
- Status: decided (owner, thread "Run recurring background tasks", monthly dependency check, 3 Dec 2026 11:50 CET (10:50 UTC): "Yes, go ahead"). Follows [0067](0067-app-python-3-14-10.md).
- Where: `.python-version`; used by GitHub (setup-python, and uv on the Mac runners), the Pi (the Pi's script folder and `run-publish.sh`, uv) and the Mac (update.sh, uv).

## Why

0067 left 3.15.2 for its own review. Since then:

- **Every system offers it.** uv 0.13.10 (`.uv-version`) offers CPython 3.15.2 for Linux x86_64, Linux aarch64 and macOS arm64; that is the uv on GitHub, the Pi and the Mac (MacPorts). GitHub's setup-python manifest has 3.15.2.
- **Every package has wheels.** Every package in `backend/uv.lock` has cp315 (or abi3 / pure Python) wheels for the three platforms. The last one missing, PyYAML 6.0.3, has them from 6.0.4 (Dependabot #758, merged first).
- **The tests pass.** The backend tests pass on 3.15.2 with the locked packages and all extras (559 passed, 1 skipped, Linux x86_64, 3 Dec 2026).

## Decision

- `.python-version` is 3.15.2. As in 0058 and 0067, `requires-python` stays `>=3.12` and ruff's target stays py312, because the Pi runs `source_status.py` and its issue job on Debian's own Python 3.13.
- The Pi needs no change first: its push gate and forecast run install the Python named in `.python-version` with uv, as 3.14.10 came in on 28 Nov. The Pi's uv lists 3.15.2 for Linux aarch64 (read-only check, 3 Dec 2026). Only the Pi project's default for a fresh card still names 3.14.10.

## Turned down

- **Staying on 3.14.10:** possible, but all three systems and every package are ready now, and the owner asked for the step.
- **3.16:** it is still an alpha.
