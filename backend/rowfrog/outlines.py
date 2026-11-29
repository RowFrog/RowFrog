"""Lake (and river section) outlines used for the fetch calculation.

Outlines live in data/outlines/<lake-id>.geojson and are downloaded from
OpenStreetMap with scripts/fetch_lake_outline.py (ODbL, credit
"© OpenStreetMap contributors"). Without an outline, waves are not computed.
"""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "data" / "outlines"

Rings = list[list[tuple[float, float]]]


def rings_from_geojson(geojson: dict) -> Rings:
    """All rings (shore and islands) of the first Polygon or MultiPolygon found."""
    geom = geojson
    if geom.get("type") == "FeatureCollection":
        geom = geom["features"][0]["geometry"]
    elif geom.get("type") == "Feature":
        geom = geom["geometry"]
    if geom["type"] == "Polygon":
        polygons = [geom["coordinates"]]
    elif geom["type"] == "MultiPolygon":
        polygons = geom["coordinates"]
    else:
        raise ValueError(f"unsupported geometry {geom['type']}")
    rings: Rings = []
    for polygon in polygons:
        for ring in polygon:
            pts = [(float(x), float(y)) for x, y, *_ in ring]
            if pts and pts[0] == pts[-1]:
                pts = pts[:-1]
            rings.append(pts)
    return rings


def flow(lake_id: str, directory: Path = DEFAULT_DIR) -> list[list[tuple[float, float]]]:
    """A river section's river line, pointing downstream (the outline's "flow" feature), as lines of (lon, lat)."""
    path = directory / f"{lake_id}.geojson"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    for f in data.get("features", []) if data.get("type") == "FeatureCollection" else []:
        if (f.get("properties") or {}).get("role") == "flow":
            g = f["geometry"]
            lines = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"] if g["type"] == "MultiLineString" else []
            return [[(float(x), float(y)) for x, y, *_ in line] for line in lines]
    return []


# Parsed outlines by file, with the file's size and change time: a publishing run asks for the same
# outline many times (2,616 calls for about 380 lakes in an all-clubs run), and reading and parsing
# the GeoJSON each time was about 8 % of the run's CPU. A changed file is read again.
_PARSED: dict[Path, tuple[tuple[int, int], Rings]] = {}


def load(lake_id: str, directory: Path = DEFAULT_DIR) -> Rings | None:
    path = directory / f"{lake_id}.geojson"
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    stamp = (st.st_size, st.st_mtime_ns)
    kept = _PARSED.get(path)
    if kept is None or kept[0] != stamp:
        kept = _PARSED[path] = (stamp, rings_from_geojson(json.loads(path.read_text(encoding="utf-8"))))
    # A fresh list each time, so a caller that changes its rings can't change anyone else's.
    return [list(ring) for ring in kept[1]]
