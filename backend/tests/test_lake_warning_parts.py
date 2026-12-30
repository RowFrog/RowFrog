"""Lake view warnings per part of the lake (decision 0130, owner 20 Dec 2026): the water's own DWD
warn cell for the whole lake, the shore towns' cells per part; offline (DWD answers are mocked)."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx

from rowfrog import api, lake_view
from rowfrog.score import Light
from rowfrog.sources import dwd_warnings
from rowfrog.sources.dwd_warnings import Warning

from .test_lake_view import START, hour
from .test_waves import LAKE

LAKE_CELL, NORTH_TOWN, SOUTH_TOWN = 809188451, 809188139, 809190152


def fog(severity="Minor"):
    return Warning(kind="local", area="Test", event="NEBEL", severity=severity, headline="Amtliche WARNUNG vor NEBEL",
                   description="", instruction=None, onset=START - timedelta(hours=1), expires=START + timedelta(hours=2))


def frost():
    return Warning(kind="local", area="Test", event="FROST", severity="Minor", headline="Amtliche WARNUNG vor FROST",
                   description="", instruction=None, onset=START - timedelta(hours=1), expires=START + timedelta(hours=2))


def grid():
    return lake_view.build_grid(LAKE, target_cells=200)


def test_shore_runs_give_every_part_its_own_piece_of_shore():
    g = grid()
    runs = lake_view.shore_runs(g)
    assert len(runs) == len(g.zones) == 3
    assert all(runs[z] for z in range(3)), "each part borders some shore"
    lats = [[lat for run in runs[z] for _, lat in run] for z in range(3)]
    # North first: its shore lies north of the south part's.
    assert sum(lats[0]) / len(lats[0]) > sum(lats[2]) / len(lats[2])
    assert all(len(run) >= 2 for part in runs for run in part)


def test_fetch_lake_cells_takes_the_water_cell_for_the_whole_lake_and_shore_towns_per_part():
    asked = []

    def dwd(request: httpx.Request) -> httpx.Response:
        cql = parse_qs(urlparse(str(request.url)).query)["CQL_FILTER"][0]
        asked.append(cql)
        if "MULTIPOINT" in cql:
            cells = [LAKE_CELL]
        elif len(asked) == 2:
            cells = [LAKE_CELL, NORTH_TOWN]
        else:
            cells = [SOUTH_TOWN]
        return httpx.Response(200, json={"features": [{"properties": {"WARNCELLID": c}} for c in cells]})

    water = [(11.31, 47.9), (11.32, 47.95)]
    shores = [[[(11.30, 47.99), (11.33, 47.99)]], [[(11.28, 47.9), (11.28, 47.92)]]]

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(dwd)) as client:
            return await dwd_warnings.fetch_lake_cells(client, water, shores)

    found = asyncio.run(go())
    assert found == dwd_warnings.LakeCells(LAKE_CELL, [[NORTH_TOWN], [SOUTH_TOWN]])
    assert found.all() == sorted([LAKE_CELL, NORTH_TOWN, SOUTH_TOWN])
    # Latitude first, as GeoServer reads EPSG:4326 in WFS 2.0.
    assert asked[0] == "INTERSECTS(SHAPE,MULTIPOINT((47.9 11.31),(47.95 11.32)))"
    assert asked[1] == "INTERSECTS(SHAPE,MULTILINESTRING((47.99 11.3,47.99 11.33)))"


def test_water_in_several_cells_has_no_cell_of_its_own():
    def dwd(request):
        return httpx.Response(200, json={"features": [{"properties": {"WARNCELLID": c}} for c in (NORTH_TOWN, SOUTH_TOWN)]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(dwd)) as client:
            return await dwd_warnings.fetch_lake_cells(client, [(11.3, 47.9)], [[]])

    assert asyncio.run(go()) == dwd_warnings.LakeCells(None, [[]])


def test_a_warning_in_the_north_towns_only_counts_for_the_north():
    g = grid()
    weather = [[hour(speed=1.0, gust=2.0)] for _ in g.samples]
    (h,) = lake_view.lake_hours(g, weather, lake_view.LakeWarnings([], [[fog()], [], []]))
    assert h.lake_wide == [], "not 'Ganzer See'"
    assert h.zone_wide == [[("weather_warning", Light.AMBER)], [], []]
    assert h.zone_warning_topic == ["fog", None, None]


def test_a_warning_in_every_part_is_a_warning_for_the_whole_lake():
    g = grid()
    weather = [[hour(speed=1.0, gust=2.0)] for _ in g.samples]
    (h,) = lake_view.lake_hours(g, weather, lake_view.LakeWarnings([], [[fog()], [fog()], [fog("Moderate")]]))
    assert ("weather_warning", Light.AMBER) in h.lake_wide and h.warning_topic == "fog"
    # The south's orange warning is stricter than the whole lake's yellow one, so it stays for the south.
    assert h.zone_wide == [[], [], [("weather_warning", Light.RED)]]


def test_a_warning_moved_to_the_whole_lake_is_listed_before_sun_down():
    # 28 Dec 2026 shots: the website read "Whole lake: Sun down, Wind warning" with a sun icon, as the
    # warning every part had was added after the night's daylight reason.
    g = grid()
    night = START + timedelta(hours=10)
    gusts = Warning(kind="local", area="Test", event="WINDBÖEN", severity="Moderate", headline="Amtliche WARNUNG vor WINDBÖEN",
                    description="", instruction=None, onset=START, expires=night + timedelta(hours=2))
    weather = [[hour(speed=1.0, gust=2.0, at=night)] for _ in g.samples]
    (h,) = lake_view.lake_hours(g, weather, lake_view.LakeWarnings([], [[gusts], [gusts], [gusts]]))
    assert h.lake_wide == [("weather_warning", Light.RED), ("daylight", Light.RED)] and h.warning_topic == "wind"


def test_the_lake_cells_warning_holds_for_the_whole_lake_and_frost_counts_nowhere():
    g = grid()
    weather = [[hour(speed=1.0, gust=2.0)] for _ in g.samples]
    (h,) = lake_view.lake_hours(g, weather, lake_view.LakeWarnings([fog()], [[fog()], [frost()], []]))
    assert ("weather_warning", Light.AMBER) in h.lake_wide
    assert h.zone_wide == [] and h.zone_warning_topic == [], "the north's warning is no stricter than the lake's"


def test_lake_warnings_use_the_lakes_own_cells_when_the_run_found_them(monkeypatch):
    g = grid()
    storm = Warning(kind="lake", area="See", event="STURM", severity="Severe", headline="", description="",
                    instruction=None, onset=None, expires=None)
    monkeypatch.setattr(api.prepared, "lake_cell_warnings", {"test-see": ([fog()], [[], [frost()], []])})
    whole, parts = api.lake_warnings("test-see", g, [], [storm, fog()])
    assert whole == [storm, fog()], "DWD's lake warning plus the water's own cell, not the first club's town"
    assert parts == [[], [frost()], []]


def test_without_lake_cells_each_clubs_warnings_count_for_its_part(monkeypatch):
    g = grid()
    south = min(g.points, key=lambda p: p[1])
    north = max(g.points, key=lambda p: p[1])
    first = api.locations.Club(**{**_club_fields(), "id": "n", "launch_point": api.locations.Point(north[1], north[0])})
    second = api.locations.Club(**{**_club_fields(), "id": "s", "launch_point": api.locations.Point(south[1], south[0])})
    monkeypatch.setattr(api.prepared, "lake_cell_warnings", {})
    monkeypatch.setattr(api.prepared, "local_warnings", {"s": [frost()]})
    whole, parts = api.lake_warnings("test-see", g, [first, second], [fog()])
    assert whole == []
    assert parts == [[fog()], [], [frost()]]


def _club_fields() -> dict:
    club = next(iter(api.locations.load().clubs.values()))
    return {f: getattr(club, f) for f in club.__dataclass_fields__}


def test_the_lake_view_file_lists_part_warnings_only_in_hours_that_have_one():
    g = grid()
    weather = [[hour(at=START + timedelta(hours=h)) for h in range(4)] for _ in g.samples]
    body, problem = api.lake_view_json(("starnberger-see", g, weather, [], 8.0, START, None, [[fog()], [], []]))
    assert problem is None
    first, *rest = body["hours"]
    assert first["zoneWide"][0]["light"] == "amber"
    assert first["zoneWide"][0]["reasons"][0]["condition"] == "weather_warning"
    assert first["zoneWide"][0]["reasons"][0]["topic"] == "fog"
    assert first["zoneWide"][1] == {"light": "green", "reasons": []}
    assert all("zoneWide" not in h for h in rest[2:]), "the warning ends after two hours"


def test_warned_parts_are_at_least_as_bad_as_their_warning():
    g = grid()
    weather = [[hour(speed=1.0, gust=2.0)] for _ in g.samples]
    (h,) = lake_view.lake_hours(g, weather, lake_view.LakeWarnings([], [[fog()], [], [fog("Moderate")]]))
    assert h.zone_lights == [Light.AMBER, Light.GREEN, Light.RED]
    for i, light in enumerate(h.lights):
        assert light == [Light.AMBER, Light.GREEN, Light.RED][g.zone_of[i]]
    (whole,) = lake_view.lake_hours(g, weather, [fog()])
    assert set(whole.lights) == {Light.AMBER}, "a yellow warning for the whole lake: every cell at least amber"


def test_the_lakes_own_warn_area_shows_on_its_shore_clubs_pages(monkeypatch):
    """Owner, 20 Dec 2026: a warning for "gemeindefreies Gebiet Starnberger See" shows on the pages of
    the clubs on its shore too, and counts for their light; a lake whose cells are unknown adds nothing."""
    from rowfrog import locations

    club = locations.load().clubs["mrc-1880"]
    lake_fog = replace(fog(), area="gemeindefreies Gebiet Starnberger See")

    async def no_area(client, c):
        return None

    async def own_town(client, c):
        return [], {}

    async def no_english(client):
        return {}

    monkeypatch.setattr(api, "_lake_area", no_area)
    monkeypatch.setattr(api, "_local_warnings", own_town)
    monkeypatch.setattr(api, "_english_texts", no_english)
    api.run.warnings.pop(club.id, None)
    api.prepared.lake_cell_warnings.pop(club.lake_id, None)
    assert api._lake_cell_warnings(club) == []
    api.prepared.lake_cell_warnings[club.lake_id] = ([lake_fog], [[], [], []])
    try:
        block, current = asyncio.run(api._warnings(httpx.AsyncClient(), club, START))
        assert [i["area"] for i in block["items"]] == ["gemeindefreies Gebiet Starnberger See"]
        assert current == [lake_fog]
    finally:
        api.prepared.lake_cell_warnings.pop(club.lake_id, None)
        api.run.warnings.pop(club.id, None)
        api.prepared.last_warnings.pop(club.id, None)


def _lake_queries(lake_id):
    from rowfrog import outlines

    g = api.lake_grid(lake_id, outlines.load(lake_id))
    return dwd_warnings.water_queries(g.samples), [dwd_warnings.shore_queries(runs) for runs in lake_view.shore_runs(g)]


def test_long_shores_are_asked_in_addresses_dwd_accepts():
    # 26 Dec 2026: DWD's front end answered 400 to every lake whose longest address had 7,129
    # characters or more (Aussenalster 7,129 in 33 runs); river-rhein-ingelheim is the longest (12,936).
    for lake_id in ("aussenalster", "river-rhein-ingelheim", "bodensee"):
        water, parts = _lake_queries(lake_id)
        queries = water + [q for part in parts for q in part]
        assert max(dwd_warnings.address_chars(q) for q in queries) <= dwd_warnings.MAX_ADDRESS_CHARS == 5000
    assert len(_lake_queries("river-rhein-ingelheim")[1][0]) > 1 or any(
        len(p) > 1 for p in _lake_queries("river-rhein-ingelheim")[1]), "its long shore takes more than one query"


def _long_shore():
    """Three shore runs of 60 points with long decimals: about 7,000 characters in one query, as the Aussenalster."""
    return [[(10.0 + r + i * 0.000123456789, 53.5 + i * 0.0000987654321) for i in range(60)] for r in range(3)]


def test_a_shore_split_over_queries_keeps_every_point_and_joins_its_pieces():
    runs = _long_shore()
    queries = dwd_warnings.shore_queries(runs)
    assert len(queries) > 1
    assert all(dwd_warnings.address_chars(q) <= dwd_warnings.MAX_ADDRESS_CHARS for q in queries)
    sent = " ".join(queries)
    for run in runs:
        thinned = dwd_warnings._thin(run, dwd_warnings.SHORE_POINTS_PER_QUERY)
        assert all(f"{lat} {lon}" in sent for lon, lat in thinned), "no point of the shore is dropped"


def test_cells_from_a_split_shore_are_joined():
    asked = []

    def dwd(request: httpx.Request) -> httpx.Response:
        asked.append(len(str(request.url)))
        cells = [LAKE_CELL] if len(asked) == 1 else [NORTH_TOWN] if len(asked) == 2 else [SOUTH_TOWN, NORTH_TOWN]
        return httpx.Response(200, json={"features": [{"properties": {"WARNCELLID": c}} for c in cells]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(dwd)) as client:
            return await dwd_warnings.fetch_lake_cells(client, [(10.0, 53.5)], [_long_shore()])

    found = asyncio.run(go())
    assert found == dwd_warnings.LakeCells(LAKE_CELL, [[NORTH_TOWN, SOUTH_TOWN]])
    assert len(asked) >= 3 and max(asked) <= dwd_warnings.MAX_ADDRESS_CHARS
