# 0107. Fog: keep DWD's raw values to compute visibility ourselves (test)

- Date: 2026-12-12
- Status: accepted (owner, 12 Dec 2026, project thread: "Collect and test")
- Where: `backend/rowfrog/sources/fog_inputs.py`, `scripts/publish_static.py` (`build_ladder`, `_fog_inputs`).

## Why

DWD dropped its ICON visibility (VIS) after 30 Nov 2026 (decision 0106), but every field its own method used is still published. DWD's notice of 23 Apr 2024 describes the method: for each hydrometeor in the lowest layer β = a·Cᵇ (Kunkel 1984), VIS = −ln(0.02)/β; plus a humidity curve, revised on 18 Feb 2026 to a cubic through 5 km at 100 %, 20 km at 90 %, 40 km at 60 % and 90 km at 0 %. The notices leave out the constants a and b and how the parts are combined, but ICON is open source: `compute_field_visibility` in `src/atm_phy_nwp/mo_opt_nwp_diagnostics.f90` (read 12 Dec 2026 in a public GitHub copy of the ICON code) has them. Cloud water 144.7·C^0.88, ice 327.8·C, rain 2.24·C^0.75, snow 10·C dry and 6·C wet, graupel 4.0·C^0.75 (C in g/m³, each the largest of the lowest 3 layers); a night correction by sun angle; haze from the higher humidity of the lowest 2 layers, raised towards 10 km by wind shear above 4 m/s; the result is the smaller of the two. That copy's haze curve ends at 2 km at 100 %, older than the notice's 5 km. NOAA's RAP/HRRR (UPP `CALVIS_GSD.f`) and simple fog rules (Zhou and Du 2010) use the same fields plus low cloud and dew point.

DWD keeps its files for about a day, so a method can only be tested later if the inputs are kept now.

## Decision

For the ICON-D2-RUC and ICON-D2 runs at 00, 03, ... 21 UTC that the ladder serves (decision 0096), the publisher also downloads 18 fields through the run store: QC, QI, QR, QS and QG in layers 63-65, CLC in layer 65, PS and TD_2M. Once a run has them all, their values (with T_2M, RELHUM_2M, 10 m wind and CLCL from the ladder) at 20 DWD stations with hourly visibility and 5 lake middles go to `<state>/fog_inputs/inputs_YYYY-MM.jsonl.gz`, one line per run. The app does not change.

- Only the served run gets the fields, so the store's pruning never removes a run the ladder uses, and the ladder never waits for them.
- Cost estimated from DWD's file sizes (12 Dec 2026): about 7,300 files and 1.8 GB a day, +41 % files and +14 % bytes on the ladder's 6 Dec numbers. Every third RUC run is enough for the test and keeps the file count there. At most `RW_FOG_INPUTS_BUDGET_S` (default 120) seconds per publish run.
- The first run after the update downloads the served RUC and ICON-D2 runs again, because the store's cells grew by the 25 points.
- `RW_FOG_INPUTS=off` stops it; `RW_FOG_INPUTS_DIR` sets the folder.

On 29 Dec 2026 DWD's method, NOAA's version, a fog rule, the blend (0106) and ECMWF IFS are scored against the stations; the owner then picks. Research: "Computing visibility ourselves" (project doc, 12 Dec 2026).
