"""How many helpers and threads a run uses, from the cores this process may use.

Pi run study 5 (6 Dec 2026, decision 0099) simulated machines with 2, 4 and 8 cores, each
Python thread held to one Raspberry Pi core. With 4 and 8 cores, as many helper processes as
cores was within 4 % of the fastest all-clubs run (4 cores: 181 / 216 s, old setup / ladder;
8 cores: 159 / 204 s against the best 154 / 196 s). With 2 cores, helpers did not pay: none was
as fast as 2 for all clubs and faster for 100 clubs (115 vs 130 s) and maps (33 steps 35.5 vs
59.9 s). More helpers than cores was always slower. Decoding DWD files gained up to 2 threads on 2 cores and up to 4 threads
from 4 cores up; 8 threads on 8 cores were 1 % faster than 4 for 14 MB more memory.
"""

from __future__ import annotations

import os

# Decoding threads stop paying off here (study 5, 8 cores: 4 threads 223 s, 8 threads 221 s).
DECODE_THREADS_AT_MOST = 4


def usable() -> int:
    """Cores this process may use (respects CPU affinity), at least 1."""
    return os.process_cpu_count() or 1


# With this many cores or fewer, the work runs in the main process (no helpers).
NO_HELPERS_UP_TO = 2


def helpers() -> int:
    """Helper processes for club builds, lake views and map steps: one per core, none on a machine
    with 2 cores or fewer. 1 means no helpers."""
    n = usable()
    return 1 if n <= NO_HELPERS_UP_TO else n


def decode_threads() -> int:
    """Threads that decode DWD files at once."""
    return max(1, min(usable(), DECODE_THREADS_AT_MOST))
