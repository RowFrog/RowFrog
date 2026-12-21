"""The credit lines name only the sources a club's or lake's own data came from (owner, 21 Dec 2026)."""

from types import SimpleNamespace

from rowfrog import club_forecast as cf
from rowfrog.club_forecast import PlaceSources, place_credits


def test_a_hamburg_club_without_a_station_gets_no_bavarian_water_credit():
    lines = place_credits(PlaceSources(country="de", water_kind="lake", has_outline=True))
    assert lines == [cf.WEATHER_CREDIT["open-meteo"], cf.WARNING_CREDIT["de"], cf.OUTLINE_CREDIT["lake"]]
    assert not any("Gewässerkundlicher Dienst Bayern" in line for line in lines)


def test_the_water_credit_follows_the_station_network():
    for network in ("gkd", "pegelonline", "bafu"):
        lines = place_credits(PlaceSources(country="de", water_kind="river", has_outline=True, water_network=network))
        assert lines[-1] == cf.WATER_STATION_CREDIT[network]
    assert place_credits(PlaceSources(country="de", water_kind="lake", has_outline=False, water_network="unknown")) == [
        cf.WEATHER_CREDIT["open-meteo"], cf.WARNING_CREDIT["de"],
    ]


def test_warnings_are_credited_to_the_country_service_only():
    austria = place_credits(PlaceSources(country="at", water_kind="lake", has_outline=True))
    swiss = place_credits(PlaceSources(country="ch", water_kind="lake", has_outline=True))
    assert cf.WARNING_CREDIT["de"] not in austria + swiss
    assert cf.WARNING_CREDIT["at"] in austria and cf.WARNING_CREDIT["ch"] in swiss
    assert not any(line.startswith("Warnings:") for line in place_credits(PlaceSources("fr", "lake", True)))


def test_rivers_have_river_outlines():
    assert cf.OUTLINE_CREDIT["river"] in place_credits(PlaceSources(country="de", water_kind="river", has_outline=True))


def test_ladder_weather_is_dwd_itself_with_visibility_and_uv_from_open_meteo():
    lines = place_credits(PlaceSources(
        country="de", water_kind="lake", has_outline=True, weather_from_dwd=True, visibility_blend=True, has_outlook=True,
    ))
    assert lines[:3] == [cf.WEATHER_CREDIT["dwd"], cf.VISIBILITY_CREDIT, cf.UV_CREDIT]
    no_outlook = place_credits(PlaceSources(country="de", water_kind="lake", has_outline=True, weather_from_dwd=True))
    assert cf.UV_CREDIT not in no_outlook
    open_meteo = place_credits(PlaceSources(country="de", water_kind="lake", has_outline=True, has_outlook=True))
    assert cf.UV_CREDIT not in open_meteo, "Open-Meteo's outlook brings its UV with the weather credit"


def test_lake_level_credit_matches_the_level_attribution():
    from rowfrog import lake_level

    assert cf.LAKE_LEVEL_CREDIT == "Lake level: " + lake_level.ATTRIBUTION


def _inputs(**kw):
    base = dict(outlook=None, station=None, water=None, estimate=None, ice_estimate=None, weather_from_dwd=False)
    return SimpleNamespace(**{**base, **kw})


def test_club_credits_add_the_measured_station_and_the_picked_model(monkeypatch):
    monkeypatch.setattr(cf.fog_blend, "ifs_on", lambda: True)
    club = SimpleNamespace(country="de")
    lake = SimpleNamespace(kind="lake")
    station = SimpleNamespace(network="gkd")
    measured = cf._club_credits(club, lake, _inputs(station=station, water=object()), None, True)
    assert measured == [
        cf.WEATHER_CREDIT["open-meteo"], cf.VISIBILITY_CREDIT, cf.WARNING_CREDIT["de"], cf.OUTLINE_CREDIT["lake"],
        cf.WATER_STATION_CREDIT["gkd"],
    ]
    # A station without a reading is not credited.
    assert cf.WATER_STATION_CREDIT["gkd"] not in cf._club_credits(club, lake, _inputs(station=station), None, True)
    picked = SimpleNamespace(credit="Weather: ECMWF and Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0")
    river = cf._club_credits(club, SimpleNamespace(kind="river"), _inputs(weather_from_dwd=True), picked, True)
    assert river[0] == picked.credit and cf.OUTLINE_CREDIT["river"] in river
