"""Lakes and clubs, loaded from data/locations.json and data/catalogs/.

locations.json holds the clubs whose launch points were confirmed by hand.
New lakes and clubs are added by editing that file; no code change is needed.
The catalogs make more clubs findable in the app's search, one file per
country and source, named <country>-<source>.json: de-drv from the German
Rowing Association's club list (scripts/import_drv.py), at-oerv from the
Austrian federation's (scripts/import_oerv.py), ch-swissrowing from Swiss
Rowing's (scripts/import_swissrowing.py) and <country>-osm from OpenStreetMap
(scripts/discover_clubs.py for Bavaria, scripts/import_osm_clubs.py for
whole countries). Their launch points count as unconfirmed. locations.json
always wins, then the catalogs in CATALOGS order (a federation's list before
OpenStreetMap); a catalog club with the same id as an earlier club, or within
DUPLICATE_M of a club from an earlier file, is left out as the same club.
Every lake and club has a country (ISO 3166 code, lower case); the app loads
the clubs of one country at a time.

River and canal clubs row on a stretch of their river, not the whole river:
data/river-sections.json (scripts/build_river_sections.py) lists the
sections, and each becomes a water of its own (kind "river", with `section`)
that its clubs move to, with its outline in data/outlines/<section-id>.geojson.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_PATH = DATA_DIR / "locations.json"
CATALOG_DIR = DATA_DIR / "catalogs"
CATALOGS = ("de-drv", "de-osm", "at-oerv", "at-osm", "ch-swissrowing", "ch-osm")
DEFAULT_CATALOG_PATHS = tuple(CATALOG_DIR / f"{name}.json" for name in CATALOGS)
# Launch points and clubhouses the owner checked by hand (see scripts/club_import.py).
HAND_CHECKED_PATH = CATALOG_DIR / "hand-checked.json"
# Each club's own place in OpenStreetMap, where the map draws its name (scripts/osm_club_places.py).
MAP_PLACES_PATH = CATALOG_DIR / "osm-places.json"
# Country names for the app's country list, in English and German.
COUNTRIES = {
    "de": ("Germany", "Deutschland"),
    "at": ("Austria", "Österreich"),
    "ch": ("Switzerland", "Schweiz"),
}
# Mean depths for lakes from the catalogs, which do not carry one; used by the ice estimate.
DEPTHS_PATH = DATA_DIR / "lake-depths.json"
SECTIONS_PATH = DATA_DIR / "river-sections.json"
DUPLICATE_M = 300.0


@dataclass(frozen=True)
class Point:
    lat: float
    lon: float


@dataclass(frozen=True)
class Lake:
    id: str
    name: str
    center: Point
    area_km2: float | None
    length_km: float | None
    gkd_water_temperature_station: str | None
    storm_warning_service: bool
    # "lake" or, for catalog waters, "river" or "unknown".
    kind: str = "lake"
    mean_depth_m: float | None = None
    country: str = "de"
    # Where the water temperature station is and what GKD calls it, for the app's map.
    gkd_station_name: str | None = None
    gkd_station_point: Point | None = None
    # River sections only: the river's water it was cut from, the place it is
    # named after, "river" or "canal", its length and where it ends each way.
    section: RiverSection | None = None


@dataclass(frozen=True)
class SectionEnd:
    km: float  # from the clubs
    end: str  # "weir/lock", "river", "harbour", "mouth", "line end", "km sign" or "cap"
    what: str  # e.g. "weir Offenbach", "Main joins", "river km 42"
    at: Point


@dataclass(frozen=True)
class RiverSection:
    water: str
    place: str
    waterway: str
    length_km: float
    up: SectionEnd | None
    down: SectionEnd | None
    # West, south, east, north: the satellite pictures' box, about 10 km around the clubs.
    picture_box: tuple[float, float, float, float]


@dataclass(frozen=True)
class Club:
    id: str
    name: str
    short_name: str
    lake_id: str
    address: str
    website: str | None
    launch_point: Point
    launch_point_verified: bool
    source: str | None = None
    abbreviation: str | None = None
    country: str = "de"
    # The state or canton, where the source names one (e.g. "Wien", "Zürich").
    region: str | None = None
    # A launch point of its own: confirmed by the club or checked by hand. Without
    # one the launch point is only the club's address or OpenStreetMap place.
    launch_point_set: bool = False
    # Where the clubhouse is, when known apart from the launch point; the maps
    # show it once zoomed in far enough.
    clubhouse: Point | None = None
    # The club's own place in OpenStreetMap and the name the map shows there; the
    # website's pin moves onto it once zoomed in (as the app does with Apple Maps).
    map_place: Point | None = None
    map_place_name: str | None = None
    map_place_osm: str | None = None


@dataclass(frozen=True)
class Locations:
    lakes: dict[str, Lake]
    clubs: dict[str, Club]

    def clubs_on(self, lake_id: str, country: str | None = None) -> list[Club]:
        return [c for c in self.clubs.values() if c.lake_id == lake_id and country in (None, c.country)]

    def countries(self) -> list[str]:
        """Countries with clubs, in the order of COUNTRIES, then any others."""
        found = {c.country for c in self.clubs.values()}
        return [c for c in COUNTRIES if c in found] + sorted(found - set(COUNTRIES))


def _distance_m(a: Point, b: Point) -> float:
    dy = math.radians(b.lat - a.lat) * 6_371_000
    dx = math.radians(b.lon - a.lon) * 6_371_000 * math.cos(math.radians(a.lat))
    return math.hypot(dx, dy)


class _Nearby:
    """Launch points sorted into bands of latitude, so a duplicate check looks only at the
    points in its own band and the two next to it, not at every club (review of 29 Nov 2026).
    Two points closer than a band's height differ by at most one band, and the distance is
    then worked out as before, so the same clubs count as duplicates."""

    BAND_DEG = math.degrees(DUPLICATE_M / 6_371_000) * 1.01  # a little higher, so rounding never matters

    def __init__(self, points):
        self._bands: dict[int, list[Point]] = {}
        for p in points:
            self._bands.setdefault(math.floor(p.lat / self.BAND_DEG), []).append(p)

    def any_within(self, point: Point, metres: float) -> bool:
        assert metres <= DUPLICATE_M, "the bands are only as high as DUPLICATE_M"
        band = math.floor(point.lat / self.BAND_DEG)
        return any(_distance_m(point, o) < metres for b in (band - 1, band, band + 1) for o in self._bands.get(b, ()))


def _parse(raw: dict, lakes: dict[str, Lake], clubs: dict[str, Club], source: str | None = None, country: str = "de") -> None:
    # Clubs in one file can share a boathouse or a town; only earlier files count as duplicates.
    earlier = _Nearby(c.launch_point for c in clubs.values()) if source is not None else None
    for l in raw.get("lakes", []):
        lakes.setdefault(
            l["id"],
            Lake(
                id=l["id"],
                name=l["name"],
                center=Point(**l["center"]),
                area_km2=l.get("areaKm2"),
                length_km=l.get("lengthKm"),
                gkd_water_temperature_station=l.get("gkdWaterTemperatureStation"),
                storm_warning_service=l.get("stormWarningService", False),
                kind=l.get("kind", "lake"),
                mean_depth_m=l.get("meanDepthM"),
                country=l.get("country", country),
                gkd_station_name=(l.get("gkdStationPlace") or {}).get("name"),
                gkd_station_point=Point(lat=l["gkdStationPlace"]["lat"], lon=l["gkdStationPlace"]["lon"])
                if "lat" in (l.get("gkdStationPlace") or {})
                else None,
            ),
        )
    for c in raw.get("clubs", []):
        if c["id"] in clubs:
            continue
        if c["lakeId"] not in lakes:
            raise ValueError(f"club {c['id']} refers to unknown lake {c['lakeId']}")
        lp = c["launchPoint"]
        point = Point(lat=lp["lat"], lon=lp["lon"])
        if earlier is not None and earlier.any_within(point, DUPLICATE_M):
            continue
        clubs[c["id"]] = Club(
            id=c["id"],
            name=c["name"],
            short_name=c.get("shortName") or c["name"],
            lake_id=c["lakeId"],
            address=c.get("address", ""),
            website=c.get("website"),
            launch_point=point,
            launch_point_verified=lp.get("verified", False),
            launch_point_set=lp.get("verified", False),
            clubhouse=Point(**c["clubhouse"]) if c.get("clubhouse") else None,
            source=c.get("source", source),
            abbreviation=c.get("abbreviation"),
            country=c.get("country", country),
            region=c.get("region"),
        )


def load(
    path: Path = DEFAULT_PATH,
    catalog_paths: Sequence[Path] = DEFAULT_CATALOG_PATHS,
    sections_path: Path | None = SECTIONS_PATH,
    hand_checked_path: Path | None = HAND_CHECKED_PATH,
    map_places_path: Path | None = MAP_PLACES_PATH,
) -> Locations:
    lakes: dict[str, Lake] = {}
    clubs: dict[str, Club] = {}
    _parse(json.loads(path.read_text(encoding="utf-8")), lakes, clubs)
    for catalog_path in catalog_paths:
        if catalog_path.exists():
            _add_catalog(catalog_path, lakes, clubs)
    if hand_checked_path is not None:
        _apply_hand_checked(clubs, hand_checked_path)
    if map_places_path is not None:
        _apply_map_places(clubs, map_places_path)
    if sections_path is not None:
        _apply_sections(lakes, clubs, sections_path)
    if DEPTHS_PATH.exists():
        _apply_depths(lakes, DEPTHS_PATH)
    return Locations(lakes=lakes, clubs=clubs)


def _add_catalog(catalog_path: Path, lakes: dict[str, Lake], clubs: dict[str, Club]) -> None:
    """Adds the clubs of one catalog (not verified), and their waters unless every club there was a duplicate."""
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    for c in catalog.get("clubs", []):
        c.setdefault("launchPoint", {})["verified"] = False
    # Drop waters whose clubs all turned out to be duplicates.
    before = set(lakes)
    # "at-oerv.json" -> country "at", source "oerv"; other names count as OpenStreetMap.
    country, _, name = catalog_path.stem.partition("-")
    if not name or len(country) != 2:
        country, name = "de", "osm"
    _parse(catalog, lakes, clubs, source=name, country=country)
    used = {c.lake_id for c in clubs.values()}
    for lake_id in set(lakes) - before - used:
        del lakes[lake_id]


def _apply_depths(lakes: dict[str, Lake], path: Path) -> None:
    """Mean depths from the depths file, for lakes that have none of their own."""
    depths = json.loads(path.read_text(encoding="utf-8"))["meanDepthM"]
    for lake_id, depth in depths.items():
        if lake_id in lakes and lakes[lake_id].mean_depth_m is None:
            lakes[lake_id] = dataclasses.replace(lakes[lake_id], mean_depth_m=depth)


def _apply_hand_checked(clubs: dict[str, Club], path: Path) -> None:
    """Marks the launch points the owner checked by hand as set, with the
    clubhouse ("club", the boathouse) checked next to them. The import already
    moved the launch points there; this adds what the catalogs don't keep.
    "sameAs" takes another club's (a school crew at a club's boathouse)."""
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = {club_id: entry for country, checked in data.items() if isinstance(checked, dict) and len(country) == 2
               for club_id, entry in checked.items()}
    for club_id, entry in entries.items():
        club = clubs.get(club_id)
        if club is None:
            continue
        house = (entries.get(entry["sameAs"], {}) if "sameAs" in entry else entry).get("club")
        clubs[club_id] = dataclasses.replace(
            club, launch_point_set=True, clubhouse=Point(lat=house[0], lon=house[1]) if house else club.clubhouse
        )


def _apply_map_places(clubs: dict[str, Club], path: Path) -> None:
    """Adds each club's own place in OpenStreetMap (data/catalogs/osm-places.json)."""
    if not path.exists():
        return
    for club_id, place in json.loads(path.read_text(encoding="utf-8")).get("places", {}).items():
        club = clubs.get(club_id)
        if club is not None:
            clubs[club_id] = dataclasses.replace(
                club,
                map_place=Point(lat=place["at"][0], lon=place["at"][1]),
                map_place_name=place.get("name"),
                map_place_osm=place.get("osm"),
            )


def _end(raw: dict | None) -> SectionEnd | None:
    if not raw:
        return None
    return SectionEnd(km=raw["km"], end=raw["end"], what=raw.get("what", ""), at=Point(lat=raw["at"][0], lon=raw["at"][1]))


def _apply_sections(lakes: dict[str, Lake], clubs: dict[str, Club], path: Path) -> None:
    """Moves river clubs onto their sections and drops the whole-river waters left without clubs."""
    if not path.exists():
        return
    rivers = set()
    for s in json.loads(path.read_text(encoding="utf-8"))["sections"]:
        river = lakes.get(s["water"])
        mine = [c for c in s["clubs"] if c in clubs and clubs[c].lake_id == s["water"]]
        if river is None or not mine:
            continue  # the club moved to another water since the sections were built
        rivers.add(river.id)
        lakes[s["id"]] = dataclasses.replace(
            river,
            id=s["id"],
            center=Point(**s["center"]),
            section=RiverSection(
                water=river.id,
                place=s["place"],
                waterway=s.get("waterway", "river"),
                length_km=s["lengthKm"],
                up=_end(s.get("up")),
                down=_end(s.get("down")),
                picture_box=tuple(s["pictureBox"]),
            ),
        )
        for c in mine:
            clubs[c] = dataclasses.replace(clubs[c], lake_id=s["id"])
    used = {c.lake_id for c in clubs.values()}
    for lake_id in rivers - used:
        del lakes[lake_id]
