"""The duplicate check looks only at launch points in nearby bands of latitude (review of
29 Nov 2026); it must find exactly what checking every club found."""

import random

from rowfrog import locations
from rowfrog.locations import DUPLICATE_M, Point, _distance_m, _Nearby


def test_nearby_finds_the_same_as_checking_every_point():
    rng = random.Random(1)
    # Dense enough that many pairs are around 300 m apart, also across band edges.
    points = [Point(lat=47.9 + rng.random() * 0.04, lon=11.3 + rng.random() * 0.04) for _ in range(600)]
    earlier, later = points[:300], points[300:]
    nearby = _Nearby(earlier)
    found = 0
    for p in later:
        for metres in (10.0, 150.0, 299.9, DUPLICATE_M):
            expected = any(_distance_m(p, o) < metres for o in earlier)
            assert nearby.any_within(p, metres) == expected
            found += expected
    assert found > 0


def test_a_point_just_across_a_band_edge_is_still_found():
    edge = 5000 * _Nearby.BAND_DEG  # a band boundary
    a = Point(lat=edge - 0.0001, lon=11.0)
    b = Point(lat=edge + 0.0001, lon=11.0)  # about 22 m north, in the next band
    assert _Nearby([a]).any_within(b, DUPLICATE_M)


def test_the_catalog_still_loads_every_club_once():
    catalog = locations.load()
    assert len(catalog.clubs) == len(set(catalog.clubs))
    assert all(c.lake_id in catalog.lakes for c in catalog.clubs.values())
