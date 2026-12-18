# 0122. The iOS info jobs run on Apple Silicon, with Intel as the fallback

- Date: 2026-12-18
- Status: accepted (owner's pick, 18 Dec 2026, plan row 26)
- Where: `.github/workflows/ci.yml` (jobs `ios-info`, `ios-no-runner`, `ios-intel`), `scripts/ios_fallback_legs.py`

## Decision

- The Xcode 26 and iOS 18 info jobs run on Apple Silicon (`macos-26`, `macos-15`) instead of Intel.
- When GitHub has no arm64 runner for one of them, it cancels the job after 15 minutes ("The job was not acquired by Runner of type hosted"). The job `ios-no-runner` then finds it (cancelled, no runner name) and `ios-intel` runs the same steps on the Intel image it used before (`macos-26-intel`, `macos-15-intel`), with the same limits.
- Each fallback prints a warning, and the owner is asked before a merge, as for a red job. A given-up Apple Silicon job followed by a green Intel twin is not counted as green on its own.
- The deciding job (newest Xcode) is unchanged: no Intel image has Xcode 27.
- The probe (`apple-silicon-probe.yml`, `runner_probe_report.py`) moved to `scripts/probes/`.

## Why

The probe (7-18 Dec 2026, `runner_probe_report.py` on main 1b00058, runs since 10 Dec after the 9 Dec compile fix):

| Job | Runner | Runs | Green | Red | No runner | Wait median / longest (min) | Duration median / longest (min) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Xcode 26 | Apple Silicon | 11 | 8 | 1 | 2 | 0.1 / 21.1 | 18.3 / 21.8 |
| Xcode 26 | Intel | 50 | 35 | 5 | 1 | 0.1 / 25.1 | 32.0 / 45.1 |
| iOS 18 | Apple Silicon | 11 | 10 | 1 | 0 | 0.1 / 10.1 | 14.7 / 20.4 |
| iOS 18 | Intel | 50 | 40 | 3 | 1 | 0.1 / 37.1 | 28.1 / 50.6 |

Apple Silicon takes about half the time and moves Xcode 26 away from its job limit (it hit 60 min on Intel on 11 Dec). The two Apple Silicon runs without a runner (16 and 17 Dec) are what the fallback covers.

## Turned down

- Move both without a fallback: a missing runner would leave the info job cancelled.
- Split (iOS 18 only): keeps Xcode 26 on Intel near its limit.
- Keep both on Intel.
- Count a given-up Apple Silicon job plus a green Intel twin as green: the owner wants to be asked each time.
- A shorter wait than GitHub's 15 minutes: it would need an extra job that watches the queue.
