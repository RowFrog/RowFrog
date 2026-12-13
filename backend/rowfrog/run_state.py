"""What the API keeps between calls inside one process: answers it already has,
stations that failed or were turned away, and the counts for the run's log lines.

The publishing job is a new process for every run, so this lives for one run;
the API server keeps it for its whole life. Everything sits on one RunState
(`api.run`), so a test or the next run starts clean with `api.run = RunState()`
or one of its fields cleared, instead of a dozen module-wide variables."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from .sources import dwd_warnings, meteoalarm

WATER_NETWORK_NAMES = {"gkd": "GKD", "pegelonline": "PEGELONLINE", "bafu": "BAFU"}


class WaterCounts:
    """What one network's water temperature stations did in a run, for the
    publishing job's log line (water_lines). _water fills it; it starts empty
    with every run (each run is a new process) and reset_water_counts() empties it."""

    def __init__(self) -> None:
        self.asked: set[str] = set()  # stations _water was called for
        self.requests: dict[str, int] = {}  # station -> requests sent to the network
        self.readings: dict[str, datetime] = {}  # station -> time of the reading it gave this run
        self.kept: set[str] = set()  # the last good reading stood in
        self.failed: set[str] = set()  # asked and no new reading (error, firewall or quiet)
        self.paused: set[str] = set()  # not asked: GKD's firewall turned it away earlier
        self.after_failure: set[str] = set()  # not asked: it failed earlier in the run

    def line(self, network: str) -> str:
        requests = sum(self.requests.values())
        most = max(self.requests.values(), default=0)
        times = sorted(self.readings.values())
        span = f" (newest {_utc_short(times[-1])}, oldest {_utc_short(times[0])})" if times else ""
        return (
            f"{WATER_NETWORK_NAMES.get(network, network)}: {len(self.asked)} stations asked, {requests} requests"
            f" (at most {most} per station), {len(self.readings)} with a value{span},"
            f" {len(self.kept)} of them the last good reading, {len(self.failed)} failed,"
            f" {len(self.paused)} skipped (firewall pause), {len(self.after_failure)} skipped (recent failure)"
        )


def _utc_short(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%d %b %H:%M UTC")


def _fresh_water_counts() -> dict[str, WaterCounts]:
    return {n: WaterCounts() for n in WATER_NETWORK_NAMES}


@dataclass
class RunState:
    """Kept answers carry the monotonic time they were fetched: (time, answer)."""

    # Club weather, water and outlook per club id, and model weather per model key.
    forecasts: dict[str, tuple[float, tuple]] = field(default_factory=dict)
    # River gauge readings per gauge (level, discharge, speed), shared by the clubs near it.
    gauges: dict[str, tuple[float, tuple]] = field(default_factory=dict)
    # A water station's answer per station key, shared by the clubs and lake view that read it.
    water: dict[str, tuple[float, tuple]] = field(default_factory=dict)
    # GKD pages its firewall turned away: station key -> monotonic time until which it is not asked again.
    gkd_rejected_until: dict[str, float] = field(default_factory=dict)
    # Stations (water temperature, lake level, river gauge) whose last ask failed:
    # key -> monotonic time of that ask. A failed station is not asked again by the
    # next club or lake view of the same run; the kept reading stands in.
    failed_at: dict[str, float] = field(default_factory=dict)
    # Per water network, what its stations did this run (the publishing job's log line).
    water_counts: dict[str, WaterCounts] = field(default_factory=_fresh_water_counts)
    # Warnings per club id.
    warnings: dict[str, tuple[float, tuple]] = field(default_factory=dict)
    # All active lake warnings: one answer serves every lake club for a few minutes.
    lake_warnings: tuple[float, list[tuple[int, dwd_warnings.Warning]]] | None = None
    english: tuple[float, dict[str, dwd_warnings.EnglishText]] | None = None
    lake_areas: tuple[float, list[dwd_warnings.LakeArea]] | None = None
    # What this run did with the lake warning areas, for the run log (None: kept copy used, nothing asked).
    lake_areas_note: str | None = None
    # All running Swiss warnings from MeteoAlarm: one answer serves every Swiss club for a few minutes.
    swiss_alerts: tuple[float, list[meteoalarm.Alert]] | None = None
    # Lakes in a row that got no daily temperatures, and when asking for them starts again.
    air_days_failed: int = 0
    air_days_paused_until: float = 0.0
    # Lake view weather and water per lake id.
    lake_views: dict[str, tuple[float, tuple]] = field(default_factory=dict)
    # Nearby water per (club, lake weather, ...) key: see api._nearby.
    nearby: dict[tuple, tuple[list, dict]] = field(default_factory=dict)

    def reset_water_counts(self) -> None:
        self.water_counts.clear()
        self.water_counts.update(_fresh_water_counts())
