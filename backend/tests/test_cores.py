"""Helper and thread counts from the usable cores (decision 0099)."""

import pytest

from rowfrog import cores


@pytest.mark.parametrize("usable, helpers, threads", [(None, 1, 1), (1, 1, 1), (2, 1, 2), (4, 3, 4), (8, 7, 4), (16, 15, 4)])
def test_counts_follow_the_cores(monkeypatch, usable, helpers, threads):
    monkeypatch.setattr(cores.os, "process_cpu_count", lambda: usable)
    assert cores.usable() == (usable or 1)
    assert cores.helpers() == helpers
    assert cores.decode_threads() == threads
