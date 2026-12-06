"""How many helpers and threads a run uses, from the cores this process may use.

Pi run study 5 (6 Dec 2026, decision 0099) simulated machines with 2, 4 and 8 cores, each
Python thread held to one Raspberry Pi core. On all three, cores - 1 helper processes was
within 3 % of the fastest all-clubs run (2 cores: 1, i.e. none; 4: 3; 8: 7); more helpers than
cores was always slower. Decoding DWD files gained up to 2 threads on 2 cores and up to 4 threads
from 4 cores up; 8 threads on 8 cores were 1 % faster than 4 for 14 MB more memory.
"""

from __future__ import annotations

import os

# Decoding threads stop paying off here (study 5, 8 cores: 4 threads 223 s, 8 threads 221 s).
DECODE_THREADS_AT_MOST = 4


def usable() -> int:
    """Cores this process may use (respects CPU affinity), at least 1."""
    return os.process_cpu_count() or 1


def helpers() -> int:
    """Helper processes for club builds, lake views and map steps: one core stays with the main
    thread, which loads the inputs and downloads meanwhile. 1 means no helpers."""
    return max(1, usable() - 1)


def decode_threads() -> int:
    """Threads that decode DWD files at once."""
    return max(1, min(usable(), DECODE_THREADS_AT_MOST))
