"""Official DWD warnings: lake warnings and weather warnings for the place.

DWD runs a warning service for 23 inland lakes (Binnenseen), among them
Starnberger See, Ammersee, Chiemsee and Bodensee: strong-wind and storm
warnings shown by the flashing lights on the shore. Every other water (rivers,
canals, smaller lakes) is covered by DWD's ordinary weather warnings for the
municipality, which also apply on the lakes.

Both come from DWD's GeoServer as WFS layers:

- dwd:Warngebiete_Binnenseen: the lake warning areas (polygons, static),
- dwd:Warnungen_Binnenseen: active lake warnings, by WARNCELLID,
- dwd:Warnungen_Gemeinden: active weather warnings per municipality,
- dwd:Warngebiete_Gemeinden: the municipalities' warn cells (static), so the
  publishing job looks each club's cell up once and then reads the warnings
  of all its clubs in a few queries per run instead of one per club.

Warnings are CAP messages: EVENT (e.g. "STURMBÖEN"), SEVERITY (Minor,
Moderate, Severe, Extreme), HEADLINE, DESCRIPTION, INSTRUCTION, ONSET and
EXPIRES. Coordinate order in the answers depends on the requested CRS, so
geometry is normalised by value: in Germany latitude is 47-55 and longitude
6-15, so the order can be told apart safely.

The GeoServer texts are German. DWD publishes the same municipality warnings
in English as CAP files on opendata.dwd.de (one zip of all current warnings,
file identifiers ending .ENG instead of .DEU); fetch_english_texts reads them.
For a warning that has no English CAP (e.g. a lake warning), english_fallback
translates the event and headline from DWD's fixed wording; the description
then stays German only.

Data: Deutscher Wetterdienst, CC BY 4.0 (credit "Deutscher Wetterdienst").
"""

from __future__ import annotations

import io
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx

from .. import outage, timing

WFS_URL = "https://maps.dwd.de/geoserver/dwd/ows"
ENGLISH_CAP_URL = (
    "https://opendata.dwd.de/weather/alerts/cap/COMMUNEUNION_DWD_STAT/"
    "Z_CAP_C_EDZW_LATEST_PVW_STATUS_PREMIUMDWD_COMMUNEUNION_EN.zip"
)
# A launch point on the shore can sit just outside DWD's lake polygon.
LAKE_AREA_TOLERANCE_M = 1000.0
EARTH_RADIUS_M = 6_371_000.0

SEVERITIES = ["Minor", "Moderate", "Severe", "Extreme"]
# DWD's lake warning areas whose lakes really have flashing storm lights on the
# shore. DWD warns for 23 areas, but not all have lights (e.g. Alster, Müritz).
SHORE_LIGHTS_PATH = Path(__file__).resolve().parents[3] / "data" / "shore-lights.json"


@dataclass(frozen=True)
class LakeArea:
    warncell_id: int
    name: str
    rings: list[list[tuple[float, float]]]  # (lon, lat)


@dataclass(frozen=True)
class Warning:
    kind: str  # "lake" or "local"
    area: str
    event: str
    severity: str
    headline: str
    description: str
    instruction: str | None
    onset: datetime | None
    expires: datetime | None
    # CAP identifier without the language suffix (.DEU/.ENG), to find the English text.
    identifier: str = ""
    # Who issued it: "dwd", or "geosphere" for Austria (geosphere_warnings.py).
    source: str = "dwd"

    @property
    def level(self) -> int:
        """0 (Minor) to 3 (Extreme)."""
        return SEVERITIES.index(self.severity) if self.severity in SEVERITIES else 0

    def active_during(self, start: datetime, end: datetime) -> bool:
        return (self.onset is None or self.onset < end) and (self.expires is None or start < self.expires)


def _query(**params: str) -> dict[str, str]:
    q = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "outputFormat": "application/json"}
    q.update(params)
    return q


def _lonlat(pair: Iterable[float]) -> tuple[float, float]:
    a, b = list(pair)[:2]
    return (float(b), float(a)) if a > 30 else (float(a), float(b))


def _rings(geometry: dict | None) -> list[list[tuple[float, float]]]:
    if not geometry:
        return []
    if geometry["type"] == "Polygon":
        polygons = [geometry["coordinates"]]
    elif geometry["type"] == "MultiPolygon":
        polygons = geometry["coordinates"]
    else:
        return []
    return [[_lonlat(p) for p in ring] for polygon in polygons for ring in polygon]


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_lake_areas(geojson: dict) -> list[LakeArea]:
    return [
        LakeArea(int(f["properties"]["WARNCELLID"]), f["properties"]["NAME"], _rings(f.get("geometry")))
        for f in geojson.get("features", [])
    ]


def parse_warnings(geojson: dict, kind: str) -> list[tuple[int, Warning]]:
    """(WARNCELLID, warning) pairs. Only actual messages; tests and updates' cancels are dropped."""
    out = []
    for f in geojson.get("features", []):
        p = f["properties"]
        if p.get("STATUS", "Actual") != "Actual" or p.get("MSGTYPE") == "Cancel":
            continue
        out.append(
            (
                int(p.get("WARNCELLID") or 0),
                Warning(
                    kind=kind,
                    area=p.get("NAME") or p.get("AREADESC") or "",
                    event=p.get("EVENT") or "",
                    severity=p.get("SEVERITY") or "Minor",
                    headline=p.get("HEADLINE") or "",
                    description=p.get("DESCRIPTION") or "",
                    instruction=p.get("INSTRUCTION") or None,
                    onset=_time(p.get("ONSET") or p.get("EFFECTIVE")),
                    expires=_time(p.get("EXPIRES")),
                    identifier=_base_identifier(p.get("IDENTIFIER") or ""),
                ),
            )
        )
    return out


def _to_m(lon: float, lat: float, olon: float, olat: float) -> tuple[float, float]:
    return (
        math.radians(lon - olon) * EARTH_RADIUS_M * math.cos(math.radians(olat)),
        math.radians(lat - olat) * EARTH_RADIUS_M,
    )


def distance_to_area_m(lon: float, lat: float, rings: list[list[tuple[float, float]]]) -> float:
    """0 inside the area (even-odd rule), else the distance to its nearest edge."""
    inside = False
    best = math.inf
    for ring in rings:
        pts = [_to_m(x, y, lon, lat) for x, y in ring]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1], strict=True):
            if (y1 > 0) != (y2 > 0) and x1 + (0 - y1) * (x2 - x1) / (y2 - y1) > 0:
                inside = not inside
            ex, ey = x2 - x1, y2 - y1
            length2 = ex * ex + ey * ey
            t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(x1 * ex + y1 * ey) / length2))
            best = min(best, math.hypot(x1 + t * ex, y1 + t * ey))
    return 0.0 if inside else best


def lake_area_for(lon: float, lat: float, areas: list[LakeArea], tolerance_m: float = LAKE_AREA_TOLERANCE_M) -> LakeArea | None:
    """The DWD lake warning area the launch point lies in or next to, if any."""
    scored = [(distance_to_area_m(lon, lat, a.rings), a) for a in areas if a.rings]
    scored = [s for s in scored if s[0] <= tolerance_m]
    return min(scored, key=lambda s: s[0])[1] if scored else None


_shore_lights: dict[int, dict] | None = None


def _shore_light_areas() -> dict[int, dict]:
    global _shore_lights
    if _shore_lights is None:
        areas = json.loads(SHORE_LIGHTS_PATH.read_text(encoding="utf-8"))["areas"]
        _shore_lights = {int(a["warncellId"]): a for a in areas}
    return _shore_lights


def has_shore_lights(warncell_id: int) -> bool:
    """True where the lake warning is also shown by storm lights on the shore (data/shore-lights.json)."""
    return bool(_shore_light_areas().get(warncell_id, {}).get("lights", False))


def shore_lights_season(warncell_id: int) -> str | None:
    """When the shore lights run: "apr-oct" (1 April to 31 October, as on most Bavarian lakes),
    "all-year" (Lake Constance), or None where the lake has no lights or the season is not known."""
    area = _shore_light_areas().get(warncell_id, {})
    return area.get("season") if area.get("lights") else None


# DWD's GeoServer now and then drops a connection or answers 502/503 for a moment;
# one such hiccup would leave a club's warnings "unavailable" until the next run.
RETRY_DELAYS_S = (2.0, 5.0)


async def _get(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    """GET with a few quick retries on dropped connections, timeouts, "too many requests" and server errors.
    In the forecast run the outage rule (outage.py) takes over network errors and 5xx: no own retry then."""
    for delay in (*RETRY_DELAYS_S, None):
        try:
            resp = await client.get(url, **kwargs)
            if (resp.status_code < 500 and resp.status_code != 429) or delay is None \
                    or not outage.own_retry(status=resp.status_code):
                resp.raise_for_status()
                return resp
        except httpx.TransportError as e:
            if delay is None or not outage.own_retry(e):
                raise
        await timing.asleep("dwd retry", delay)
    raise AssertionError("unreachable")


async def _get_json(client: httpx.AsyncClient, url: str, **kwargs) -> dict:
    """_get for GeoServer's JSON, asked again when the answer is not JSON: under load
    GeoServer can answer 200 with an XML error report instead of features."""
    for delay in (*RETRY_DELAYS_S, None):
        resp = await _get(client, url, **kwargs)
        try:
            return resp.json()
        except ValueError:
            if delay is None:
                raise
        await timing.asleep("dwd retry", delay)
    raise AssertionError("unreachable")


async def fetch_lake_areas(client: httpx.AsyncClient) -> list[LakeArea]:
    # The polygons are detailed and DWD's server can take a minute; they rarely change and are cached.
    data = await _get_json(
        client,
        WFS_URL,
        params=_query(typeName="dwd:Warngebiete_Binnenseen", srsName="EPSG:4326", propertyName="WARNCELLID,NAME,SHAPE"),
        timeout=120,
    )
    return parse_lake_areas(data)


async def fetch_lake_warnings(client: httpx.AsyncClient) -> list[tuple[int, Warning]]:
    """All active lake warnings in Germany; there are only ever a few."""
    data = await _get_json(
        client,
        WFS_URL,
        params=_query(typeName="dwd:Warnungen_Binnenseen", propertyName=_PROPERTIES),
        timeout=30,
    )
    return parse_warnings(data, "lake")


async def fetch_warn_cell(client: httpx.AsyncClient, lon: float, lat: float) -> int | None:
    """The municipality warn cell the point lies in; None outside Germany. Cells rarely change."""
    data = await _get_json(
        client,
        WFS_URL,
        params=_query(
            typeName="dwd:Warngebiete_Gemeinden",
            propertyName="WARNCELLID",
            # The municipality polygons are in SHAPE here (THE_GEOM in the warnings layer).
            CQL_FILTER=f"INTERSECTS(SHAPE,POINT({lat} {lon}))",
        ),
        timeout=30,
    )
    features = data.get("features") or []
    return int(features[0]["properties"]["WARNCELLID"]) if features else None


# Points per shore line in an area query: the shore is simplified anyway.
SHORE_POINTS_PER_QUERY = 60

# Longest address of one area query. DWD's front end answers 400 ("Your browser sent an invalid
# request.", HAProxy's page) from 7,129 characters on; 6,497 worked (Pi log and lake cells, 26 Dec
# 2026, thread "Find the cause of DWD connection errors"). A round number below that, with room
# to spare, as the owner asked (26 Dec 2026). Longer shores are asked in several queries.
MAX_ADDRESS_CHARS = 5000


@dataclass(frozen=True)
class LakeCells:
    """The DWD warn cells a lake's warnings come from (decision 0130, owner 20 Dec 2026).

    `lake`: the cell the water itself lies in, when all of it lies in one (Starnberger See:
    "gemeindefreies Gebiet Starnberger See"); its warnings hold for the whole lake. `parts`: per
    part of the lake (Grid.zones), the cells of the shore towns it borders, `lake` left out."""

    lake: int | None
    parts: list[list[int]]

    def all(self) -> list[int]:
        return sorted({c for part in self.parts for c in part} | ({self.lake} if self.lake is not None else set()))


def _cells(geojson: dict) -> list[int]:
    return sorted({int(f["properties"]["WARNCELLID"]) for f in geojson.get("features") or []})


def _thin(points: list[tuple[float, float]], most: int) -> list[tuple[float, float]]:
    """At most `most` points, evenly picked, first and last kept."""
    if len(points) <= most:
        return points
    step = (len(points) - 1) / (most - 1)
    return [points[round(i * step)] for i in range(most)]


def _cell_params(cql: str) -> dict[str, str]:
    return _query(typeName="dwd:Warngebiete_Gemeinden", propertyName="WARNCELLID", CQL_FILTER=cql)


def address_chars(cql: str) -> int:
    """Length of the whole address of a warn cell query with this filter, as sent (encoded)."""
    return len(str(httpx.URL(WFS_URL, params=_cell_params(cql))))


def _points_cql(points: list[tuple[float, float]]) -> str:
    # GeoServer reads EPSG:4326 in latitude-longitude order in WFS 2.0 (as fetch_warn_cell).
    return "INTERSECTS(SHAPE,MULTIPOINT(" + ",".join(f"({lat} {lon})" for lon, lat in points) + "))"


def _lines_cql(lines: list[list[tuple[float, float]]]) -> str:
    return "INTERSECTS(SHAPE,MULTILINESTRING(" + ",".join(
        "(" + ",".join(f"{lat} {lon}" for lon, lat in line) + ")" for line in lines) + "))"


def _split_line(line: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """The line in consecutive pieces that each fit one query; neighbours share their end point."""
    if len(line) <= 2 or address_chars(_lines_cql([line])) <= MAX_ADDRESS_CHARS:
        return [line]
    middle = len(line) // 2
    return _split_line(line[: middle + 1]) + _split_line(line[middle:])


def _packed(items: list, cql_of) -> list[str]:
    """Filters for `items` in as few queries as fit MAX_ADDRESS_CHARS each, in order."""
    queries, group = [], []
    for item in items:
        if group and address_chars(cql_of([*group, item])) > MAX_ADDRESS_CHARS:
            queries.append(cql_of(group))
            group = []
        group.append(item)
    return [*queries, cql_of(group)] if group else queries


def water_queries(water: list[tuple[float, float]]) -> list[str]:
    """The filters that ask for the cells under the water points, each address within MAX_ADDRESS_CHARS."""
    return _packed(water, _points_cql)


def shore_queries(runs: list[list[tuple[float, float]]]) -> list[str]:
    """The filters that ask for the cells along one part's shore runs, each address within MAX_ADDRESS_CHARS."""
    lines = [_thin(run, SHORE_POINTS_PER_QUERY) for run in runs if len(run) >= 2]
    return _packed([piece for line in lines for piece in _split_line(line)], _lines_cql)


async def fetch_lake_cells(
    client: httpx.AsyncClient, water: list[tuple[float, float]], shores: list[list[list[tuple[float, float]]]]
) -> LakeCells:
    """The warn cells of a lake: `water` are (lon, lat) points on the water (the forecast points),
    `shores` per part of the lake the runs of its shore line, (lon, lat). One query for the water,
    one per part, more where an address would be too long (MAX_ADDRESS_CHARS). Cells rarely change:
    the caller keeps the answer."""

    async def cells_of(queries: list[str]) -> list[int]:
        found: set[int] = set()
        for cql in queries:
            found.update(_cells(await _get_json(client, WFS_URL, params=_cell_params(cql), timeout=30)))
        return sorted(found)

    on_water = await cells_of(water_queries(water))
    lake = on_water[0] if len(on_water) == 1 else None
    parts = [[c for c in await cells_of(shore_queries(runs)) if c != lake] for runs in shores]
    return LakeCells(lake, parts)


# Cells per query: keeps the address well under the length web servers accept.
CELLS_PER_QUERY = 150


async def fetch_local_warnings_for_cells(client: httpx.AsyncClient, cells: Iterable[int]) -> dict[int, list[Warning]]:
    """Weather warnings for many municipality cells, a few queries in all; every cell asked for gets a list."""
    ordered = sorted(set(cells))
    out: dict[int, list[Warning]] = {cell: [] for cell in ordered}
    for i in range(0, len(ordered), CELLS_PER_QUERY):
        chunk = ordered[i : i + CELLS_PER_QUERY]
        data = await _get_json(
            client,
            WFS_URL,
            params=_query(
                typeName="dwd:Warnungen_Gemeinden",
                propertyName=_PROPERTIES.replace("AREADESC", "NAME"),
                CQL_FILTER=f"WARNCELLID IN ({','.join(map(str, chunk))})",
            ),
            timeout=60,
        )
        for cell, w in parse_warnings(data, "local"):
            out.setdefault(cell, []).append(w)
    return out


async def fetch_local_warnings(client: httpx.AsyncClient, lon: float, lat: float) -> list[Warning]:
    """Weather warnings for the municipality the point lies in."""
    # GeoServer reads EPSG:4326 points in latitude-longitude order in WFS 2.0.
    data = await _get_json(
        client,
        WFS_URL,
        params=_query(
            typeName="dwd:Warnungen_Gemeinden",
            propertyName=_PROPERTIES.replace("AREADESC", "NAME"),
            CQL_FILTER=f"INTERSECTS(THE_GEOM,POINT({lat} {lon}))",
        ),
        timeout=30,
    )
    return [w for _, w in parse_warnings(data, "local")]


_PROPERTIES = "AREADESC,IDENTIFIER,WARNCELLID,STATUS,MSGTYPE,EVENT,SEVERITY,HEADLINE,DESCRIPTION,INSTRUCTION,EFFECTIVE,ONSET,EXPIRES"


@dataclass(frozen=True)
class EnglishText:
    event: str
    headline: str
    description: str | None
    instruction: str | None
    # True when the text is DWD's own English warning, False when only the
    # event and headline were translated here.
    official: bool


def _base_identifier(identifier: str) -> str:
    return re.sub(r"\.(DEU|ENG)$", "", identifier)


_CAP = "{urn:oasis:names:tc:emergency:cap:1.2}"


def parse_english_cap(data: bytes) -> dict[str, EnglishText]:
    """English texts by identifier (without .ENG) from DWD's zip of CAP files."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            root = ET.fromstring(z.read(name))
            info = root.find(f"{_CAP}info")
            if info is None:
                continue

            def text(tag: str) -> str | None:
                el = info.find(f"{_CAP}{tag}")  # noqa: B023
                return el.text.strip() if el is not None and el.text else None

            out[_base_identifier(root.findtext(f"{_CAP}identifier", ""))] = EnglishText(
                event=text("event") or "",
                headline=text("headline") or "",
                description=text("description"),
                instruction=text("instruction"),
                official=True,
            )
    return out


async def fetch_english_texts(client: httpx.AsyncClient) -> dict[str, EnglishText]:
    resp = await _get(client, ENGLISH_CAP_URL, timeout=30)
    return parse_english_cap(resp.content)


# DWD's event names and their English names as DWD's English warnings use them.
EVENTS_EN = {
    "WINDBÖEN": "wind gusts",
    "STURMBÖEN": "gale-force gusts",
    "SCHWERE STURMBÖEN": "storm-force gusts",
    "ORKANARTIGE BÖEN": "violent storm-force gusts",
    "ORKANBÖEN": "hurricane-force gusts",
    "EXTREME ORKANBÖEN": "extreme hurricane-force gusts",
    "STARKWIND": "strong wind",
    "STURM": "gale",
    "SCHWERER STURM": "storm",
    "ORKAN": "hurricane",
    "GEWITTER": "thunderstorms",
    "STARKES GEWITTER": "strong thunderstorms",
    "SCHWERES GEWITTER": "severe thunderstorms",
    "STARKREGEN": "heavy rain",
    "HEFTIGER STARKREGEN": "very heavy rain",
    "EXTREM HEFTIGER STARKREGEN": "extremely heavy rain",
    "DAUERREGEN": "persistent rain",
    "ERGIEBIGER DAUERREGEN": "heavy persistent rain",
    "SCHNEEFALL": "snowfall",
    "STARKER SCHNEEFALL": "heavy snowfall",
    "SCHNEEVERWEHUNG": "snow drifts",
    "NEBEL": "fog",
    "FROST": "frost",
    "STRENGER FROST": "severe frost",
    "GLÄTTE": "slippery roads",
    "GLATTEIS": "black ice",
    "HAGEL": "hail",
    "HITZE": "heat",
    "STARKE HITZE": "extreme heat",
    "UV-INDEX": "UV index",
    "TAUWETTER": "thaw",
}


def english_fallback(w: Warning) -> EnglishText:
    """Event and headline in English from DWD's fixed wording; the description stays German."""
    event = EVENTS_EN.get(w.event.upper(), w.event.lower())
    headline = w.headline
    for german, english in (
        ("Amtliche EXTREME UNWETTERWARNUNG vor", "Official EXTREME SEVERE WEATHER WARNING of"),
        ("Amtliche UNWETTERWARNUNG vor", "Official SEVERE WEATHER WARNING of"),
        ("Amtliche WARNUNG vor", "Official WARNING of"),
    ):
        if headline.startswith(german):
            headline = f"{english} {event.upper()}"
            break
    else:
        headline = f"Official warning: {event}"
    return EnglishText(event=event, headline=headline, description=None, instruction=None, official=False)
