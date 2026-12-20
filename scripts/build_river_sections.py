#!/usr/bin/env python3
"""Builds the river sections of the river and canal clubs (data/river-sections.json
and an outline per section in data/outlines/<section-id>.geojson).

A section is the stretch of river a club rows on. Clubs on the same water
within CLUSTER_KM of each other share one. The rule (owner's choices of
2026-10-27 and 2026-10-28, proposal page "River sections", round 3):
  1. Rivers with weirs or locks: to the next weir or lock each way, up to
     REACH_KM (25 km) each way.
  2. Open sides (no weir or lock within REACH_KM) end at the first of these
     between MIN_KM and OPEN_KM away: the river's mouth, a big river joining
     or branching off (BIG_KM of named line around the club, about 80 km
     long in all), a big harbour (BIG_HARBOUR_KM2).
  3. Otherwise CAP_UP_KM upstream and CAP_DOWN_KM downstream (CAP_CANAL_KM
     each way on canals), moved to a river km sign within KM_SIGN_M.
data/river-section-overrides.json adds the owner's hand checks: extra waters
that belong to a stretch ("include") and the side a club rows on where a weir
or lock sits right at its boathouse ("direction"), and a lake on the stretch
whose clubs stay lake clubs but share the section's outline ("alsoLake"), and
clubs that join the section of their water that reaches them ("join"), and how
far a club rows on a water by its own rowing rules, through weirs and locks
("ends": {water: {"up"/"down" or a compass way: km}}).

The outline is the river's water area (OpenStreetMap riverbanks, river and
canal areas, and the lakes a river flows through) along the walked stretch,
cut square at its ends; where the map has no water area, a band of the
river's width around its line. The section's own harbour is added for clubs
that row out of one, and so is the water a launch point lies in (a marina,
side arm or oxbow up to 1 km² off the river line). The second feature of each outline is the river line,
pointing downstream, for the current in the route planner.

Runs in the "River sections" workflow on the Geofabrik extracts of Germany,
Austria and Switzerland (scripts/osm_extract.py):
    build_river_sections.py lines.osm.pbf water.geojsonseq [--only ID,ID]
Data © OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import shapely
from shapely import STRtree, line_merge
from shapely.geometry import LineString, MultiLineString, Point, Polygon, mapping
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
from osm_extract import Extract  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "river-sections.json"
OUTLINES = ROOT / "data" / "outlines"
OVERRIDES = ROOT / "data" / "river-section-overrides.json"
CATALOGS = ("locations.json", "catalogs/de-drv.json", "catalogs/de-osm.json", "catalogs/at-oerv.json",
            "catalogs/at-osm.json", "catalogs/ch-swissrowing.json", "catalogs/ch-osm.json")

CLUSTER_KM = 3.0
# A club whose launch point lies further than this outside its group's section (beyond a weir or lock the
# others don't cross) leaves the group: it joins another section of its water that reaches it, else gets its own.
OUTSIDE_M = 500.0
REACH_KM = 25.0
MIN_KM, OPEN_KM = 3.0, 15.0
BIG_KM, BIG_HARBOUR_KM2 = 40, 0.1
CAP_UP_KM, CAP_DOWN_KM, CAP_CANAL_KM = 12.0, 8.0, 10.0
KM_SIGN_M = 1000.0
# A weir, mouth or line end on a side arm: the walk goes on past it this far along another arm of the same name.
BYPASS_M = 1000.0
WATERWAY_KINDS = ("river", "canal", "stream", "ditch", "drain", "weir", "dam", "lock_gate")
VERBOSE = False
# A side shorter than this that ends where the river joins another named water walks on into that water.
JOIN_ON_KM = 1.0
# Search box for the big rivers joining (their length is counted in it).
QUERY_KM = 80.0
GAP_M = 40.0  # line ends this close to another line of the same river are joined
BARRIERS = ("weir", "dam", "lock_gate", "waterfall")
# Widest water kept around the river line, and the band where the map has no water area.
MAX_HALF_WIDTH_M = 800.0
BAND_M = {"river": 20.0, "canal": 30.0}
OWN_HARBOUR_M = 300.0  # a harbour this close to a club's launch point belongs to its section
# The water a club launches on belongs to its section, whatever the map calls it
# (a marina tagged as river, a side arm, an oxbow, a pond beside the river), up
# to this size, where the river line does not run through it (that water is cut
# to the stretch as usual); the launch point audit (November 2026) found 13 clubs in such waters.
LAUNCH_WATER_M = 25.0
LAUNCH_WATER_MAX_M2 = 1e6
INCLUDE_NEAR_KM = 3.0
SIMPLIFY_M = 3.0
PICTURE_HALF_KM = 5.0  # satellite pictures of a river: about 10 km around the club
COMPASS = {"north": 0, "northeast": 45, "east": 90, "southeast": 135, "south": 180, "southwest": 225, "west": 270, "northwest": 315}


def km(a, b) -> float:
    return math.hypot((a[0] - b[0]) * 110.574, (a[1] - b[1]) * 111.32 * math.cos(math.radians(a[0])))


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.replace("ß", "ss")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def same_water(osm_name: str, water: str) -> bool:
    """"Elbeseitenkanal" is the Elbe-Seitenkanal, "Vieux Rhin / Rhein" the Rhein."""
    key = slug(water).replace("-", "")
    return any(slug(part).replace("-", "") == key for part in [osm_name, *osm_name.split("/")] if part.strip())


def town(address: str) -> str:
    last = address.split(",")[-1].strip()
    return " ".join(w for w in last.split() if not w.isdigit()) or last


def groups() -> list[dict]:
    """River and canal clubs, in groups on the same water within CLUSTER_KM."""
    seen, clubs = set(), []
    for name in CATALOGS:
        path = ROOT / "data" / name
        if not path.exists():
            continue
        d = json.loads(path.read_text(encoding="utf-8"))
        lakes = {l["id"]: l for l in d.get("lakes", [])}
        for c in d["clubs"]:
            lake = lakes.get(c["lakeId"], {})
            if c["id"] in seen or not (lake.get("kind") == "river" or c["lakeId"].startswith("river-")):
                continue
            seen.add(c["id"])
            lp = c["launchPoint"]
            clubs.append({"id": c["id"], "lakeId": c["lakeId"], "water": lake.get("name", c["lakeId"]),
                          "country": c.get("country") or lake.get("country") or name.split("/")[-1][:2],
                          "town": town(c.get("address", "")), "at": (lp["lat"], lp["lon"])})
    out = []
    for c in clubs:
        for g in out:
            if g["lakeId"] == c["lakeId"] and any(km(p, c["at"]) < CLUSTER_KM for p in g["points"]):
                g["clubs"].append(c["id"])
                g["points"].append(c["at"])
                g["towns"].append(c["town"])
                break
        else:
            out.append({"lakeId": c["lakeId"], "water": c["water"], "country": c["country"], "clubs": [c["id"]],
                        "points": [c["at"]], "towns": [c["town"]]})
    for g in out:
        g["at"] = (sum(p[0] for p in g["points"]) / len(g["points"]), sum(p[1] for p in g["points"]) / len(g["points"]))
    return out


def subgroup(g: dict, idx: list[int]) -> dict:
    """The clubs of a group at the given positions, as a group of their own."""
    points = [g["points"][i] for i in idx]
    return {**{k: v for k, v in g.items() if k != "left"}, "clubs": [g["clubs"][i] for i in idx], "points": points,
            "towns": [g["towns"][i] for i in idx],
            "at": (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))}


def outside_m(shape, at: tuple[float, float]) -> float:
    """How far a launch point (lat, lon) lies outside an outline in degrees, in metres."""
    frame = Frame(*at)
    return frame.to_m(shape).distance(Point(0, 0))


class Frame:
    """Metres east and north of a point, and back."""

    def __init__(self, lat: float, lon: float):
        self.lat0, self.lon0, self.k = lat, lon, math.cos(math.radians(lat))

    def m(self, lon: float, lat: float) -> tuple[float, float]:
        return ((lon - self.lon0) * 111_320 * self.k, (lat - self.lat0) * 110_574)

    def deg(self, x: float, y: float) -> tuple[float, float]:
        return (self.lon0 + x / (111_320 * self.k), self.lat0 + y / 110_574)

    def to_m(self, geom):
        return shapely.transform(geom, lambda a: (a - (self.lon0, self.lat0)) * (111_320 * self.k, 110_574))

    def to_deg(self, geom):
        return shapely.transform(geom, lambda a: a / (111_320 * self.k, 110_574) + (self.lon0, self.lat0))


def _lock_names(els: list[dict]) -> dict[int, str]:
    """Lock chambers, with the lock's name where the map has one ("lock Kleinmachnow")."""
    return {e["id"]: f"lock {re.sub(r'^(Schleuse|Écluse de|Écluse du|Écluse)\s+', '', e['tags'].get('lock_name', ''))}".strip()
            for e in els if e["type"] == "way" and e.get("tags", {}).get("lock") == "yes"}


class River:
    """The walkable graph of one named river or canal near a club."""

    def __init__(self, frame: Frame, ways: list[dict], name: str, els: list[dict], continues: set[int] = frozenset()):
        self.frame, self.name = frame, name
        self.coords, self.graph, self.way_of = {}, {}, {}
        self.kind = Counter()
        # The named lines, and the unnamed pieces of the same fairway between them (osm_extract).
        river = [w for w in ways if w["tags"].get("name", "") == name or w["id"] in continues]
        self._add_lines(river, _lock_names(els))
        self._join_gaps()
        # Where other lines meet it, and which rivers join or branch off there.
        self.other_nodes, self.side_rivers = {}, {}
        self._note_other_lines(ways, river)
        # Weirs, dams, locks and waterfalls.
        self.barrier_nodes, self.shapes = {}, []
        self._add_barriers(els)
        self.tree = STRtree([s for _, s in self.shapes]) if self.shapes else None

    def _add_lines(self, river: list[dict], lock_ways: dict[int, str]) -> None:
        for w in river:
            self.kind[w["tags"]["waterway"]] += len(w["nodes"])
            for nid, p in zip(w["nodes"], w["geometry"], strict=False):
                self.coords[nid] = self.frame.m(p["lon"], p["lat"])
                self.way_of.setdefault(nid, set()).add(w["id"])
            lock = lock_ways.get(w["id"], "")
            for a, b in zip(w["nodes"], w["nodes"][1:], strict=False):
                d = math.dist(self.coords[a], self.coords[b])
                self.graph.setdefault(a, []).append((b, d, True, lock))
                self.graph.setdefault(b, []).append((a, d, False, lock))

    def _join_gaps(self) -> None:
        """Join gaps: a line end close to another node of the same river."""
        coords, way_of = self.coords, self.way_of
        cells: dict[tuple[int, int], list[int]] = {}
        for n in self.graph:
            cells.setdefault((int(coords[n][0] // GAP_M), int(coords[n][1] // GAP_M)), []).append(n)
        for n in [n for n, e in self.graph.items() if len(e) == 1]:
            x, y = coords[n]
            near = [m for i in (-1, 0, 1) for j in (-1, 0, 1) for m in cells.get((int(x // GAP_M) + i, int(y // GAP_M) + j), [])]
            best = min(((m, math.dist(coords[n], coords[m])) for m in near if not (way_of[m] & way_of[n])),
                       key=lambda t: t[1], default=None)
            if best and best[1] < GAP_M:
                m, d = best
                down = self.graph[n][0][2] is False
                self.graph[n].append((m, d, down, False))
                self.graph[m].append((n, d, not down, False))

    def _note_other_lines(self, ways: list[dict], river: list[dict]) -> None:
        for w in ways:
            if w in river:
                continue
            for nid in w["nodes"]:
                self.other_nodes[nid] = w["tags"].get("name", "") or w["tags"]["waterway"]
            if w["tags"].get("name") and w["tags"]["name"] != self.name:
                for nid, how in ((w["nodes"][-1], "joins"), (w["nodes"][0], "branches off")):
                    if nid in self.coords:
                        self.side_rivers.setdefault(nid, []).append((w["tags"]["name"], how))

    def _add_barriers(self, els: list[dict]) -> None:
        frame = self.frame
        for e in els:
            tags = e.get("tags", {})
            kind = tags.get("waterway")
            if kind not in BARRIERS:
                continue
            label = f"{kind} {tags.get('name', '')}".strip()
            if e["type"] == "node":
                self.barrier_nodes[e["id"]] = label
                self.shapes.append((label, Point(frame.m(e["lon"], e["lat"]))))
            elif e.get("geometry"):
                self.shapes.append((label, LineString([frame.m(p["lon"], p["lat"]) for p in e["geometry"]])))
                for nid in e.get("nodes", []):
                    self.barrier_nodes.setdefault(nid, label)

    @property
    def is_canal(self) -> bool:
        return self.kind["canal"] > self.kind["river"]

    def nearest(self, x: float, y: float) -> int | None:
        return min(self.coords, key=lambda n: math.dist(self.coords[n], (x, y)), default=None)

    def starts_near(self, start: int, within_m: float = 300.0) -> list[int]:
        """The start, and the nearest node of each other line of the river within reach of it
        (a side arm and the main arm side by side at the boathouse)."""
        out, seen = [start], set(self.way_of.get(start, ()))
        for n in sorted(self.coords, key=lambda n: math.dist(self.coords[n], self.coords[start])):
            if math.dist(self.coords[n], self.coords[start]) > within_m:
                break
            ways = self.way_of.get(n, set())
            if ways and not ways & seen:
                out.append(n)
                seen |= ways
        return out

    def crosses(self, a: int, b: int) -> str | None:
        if b in self.barrier_nodes:
            return self.barrier_nodes[b]
        if self.tree is None:
            return None
        seg = LineString([self.coords[a], self.coords[b]])
        for i in self.tree.query(seg, predicate="dwithin", distance=25):
            label, shape = self.shapes[i]
            if shape.geom_type == "Point" or seg.intersects(shape):
                return label
        return None

    def walk(self, start: int, downstream: bool, ignore_barriers_m: float = 0.0, reach_m: float = REACH_KM * 1000) -> dict:
        """Dijkstra along the river one way, up to REACH_KM: distances, the tree
        of edges taken, where it stops (weir, lock, mouth, line end) and what it passes."""
        dist, prev, heap, stops, events, seen = {start: 0.0}, {}, [(0.0, start)], [], [], set()
        while heap:
            d, n = heapq.heappop(heap)
            if d > dist.get(n, math.inf):
                continue
            for other, how in self.side_rivers.get(n, ()):
                if (other, how) not in seen:
                    seen.add((other, how))
                    events.append((d, "river", f"{other} {how}", other))
            moves = [x for x in self.graph.get(n, []) if x[2] == downstream]
            if not moves:
                stops.append((d, "mouth" if n in self.other_nodes else "line end", self.other_nodes.get(n, "")))
            for m, w, _, lock in moves:
                label = lock or self.crosses(n, m)
                if label and d >= ignore_barriers_m:
                    stops.append((d + w / 2, "barrier", label))
                    continue
                nd = d + w
                if nd > reach_m:
                    continue
                if nd < dist.get(m, math.inf):
                    dist[m] = nd
                    prev[m] = n
                    heapq.heappush(heap, (nd, m))
        stops.sort()
        return {"dist": dist, "prev": prev, "stops": stops, "events": events, "downstream": downstream}

    def bearing(self, walk: dict, along_m: float = 1000.0) -> float | None:
        """Compass bearing from the start to the walk's point about along_m away."""
        if len(walk["dist"]) < 2:
            return None
        start = next(n for n, d in walk["dist"].items() if d == 0)
        n = min(walk["dist"], key=lambda k: abs(walk["dist"][k] - along_m))
        (x0, y0), (x1, y1) = self.coords[start], self.coords[n]
        return math.degrees(math.atan2(x1 - x0, y1 - y0)) % 360

    def lines(self, walk: dict, limit_m: float) -> list[LineString]:
        """The walked edges up to limit_m, each pointing downstream."""
        out = []
        for m, n in walk["prev"].items():
            d0, d1 = walk["dist"][n], walk["dist"][m]
            if d0 >= limit_m:
                continue
            a, b = self.coords[n], self.coords[m]
            if d1 > limit_m:
                t = (limit_m - d0) / max(d1 - d0, 1e-9)
                b = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            if a != b:
                out.append(LineString([a, b] if walk["downstream"] else [b, a]))
        return out


class Marks(NamedTuple):
    """What can end a side short of its cap: the big rivers joining (km long), harbours along it, river km signs."""

    lengths: dict
    harbours: list
    km_signs: list


def side_limit(river: River, walk: dict, marks: Marks, cap_km: float) -> tuple[float, str, str]:
    """Where one side of the section ends: (km, kind, what)."""
    reach = max(walk["dist"].values()) / 1000
    # Stops on side arms do not end the side while the main arm goes on.
    stops = [st for st in walk["stops"] if st[0] + BYPASS_M >= reach * 1000]
    end = _barrier_end(stops) or _hard_end(walk, stops, marks)
    if end:
        return end
    end = next(((d, kind, label) for d, kind, label in stops if kind in ("mouth", "line end")), None)
    if end and end[0] / 1000 < cap_km:
        return round(end[0] / 1000, 2), end[1], end[2]
    cap = min(cap_km, reach)
    return _km_sign_end(river, walk, marks.km_signs, cap) or (round(cap, 2), "cap", "")


def _barrier_end(stops: list) -> tuple[float, str, str] | None:
    barrier = next(((d, label) for d, kind, label in stops if kind == "barrier"), None)
    if barrier and " " not in barrier[1]:
        # A bare "lock_gate" or "weir" (e.g. on the lock canal beside a weir): the named weir or lock of the same step instead.
        barrier = next(((d, label) for d, kind, label in stops if kind == "barrier" and " " in label and d <= barrier[0] + 500), barrier)
    if barrier and barrier[0] <= REACH_KM * 1000:
        return round(barrier[0] / 1000, 2), "weir/lock", barrier[1]
    return None


def _hard_end(walk: dict, stops: list, marks: Marks) -> tuple[float, str, str] | None:
    """The nearest big river joining, big harbour or mouth between MIN_KM and OPEN_KM."""
    lo, hi = MIN_KM * 1000, OPEN_KM * 1000
    hard = [(d / 1000, "river", label) for d, _kind, label, other in walk["events"]
            if lo <= d <= hi and (marks.lengths.get(other) or 0) >= BIG_KM]
    hard += [(d / 1000, "harbour", label) for d, label, area in marks.harbours if lo <= d <= hi and area >= BIG_HARBOUR_KM2]
    hard += [(d / 1000, "mouth", f"joins {label}") for d, kind, label in stops if kind == "mouth" and lo <= d <= hi]
    if not hard:
        return None
    d, kind, label = min(hard)
    return round(d, 2), kind, label


def _km_sign_end(river: River, walk: dict, km_signs: list, cap: float) -> tuple[float, str, str] | None:
    """Round to a river km sign near the cap."""
    if not km_signs:
        return None
    signs = []
    nodes = list(walk["dist"])
    tree = STRtree([Point(river.coords[n]) for n in nodes])
    for label, xy in km_signs:
        i = tree.query_nearest(Point(xy), max_distance=150)
        if len(i):
            d = walk["dist"][nodes[i[0]]]
            if abs(d - cap * 1000) <= KM_SIGN_M:
                signs.append((abs(d - cap * 1000), d, label))
    if not signs:
        return None
    _, d, label = min(signs)
    return round(d / 1000, 2), "km sign", f"river km {label}"


def harbours_along(river: River, walk: dict, harbour_polys: list) -> list[tuple[float, str, float]]:
    """(distance, name, km²) of the harbours within 150 m of the walked river."""
    out = []
    if not harbour_polys:
        return out
    nodes = list(walk["dist"])
    tree = STRtree([Point(river.coords[n]) for n in nodes])
    for name, poly in harbour_polys:
        near = tree.query(poly, predicate="dwithin", distance=150)
        if len(near):
            out.append((min(walk["dist"][nodes[i]] for i in near), f"harbour {name}", round(poly.area / 1e6, 3)))
    return out


class Stretch(NamedTuple):
    """The walked stretch: its center lines, whether it is a canal, the waters the overrides include,
    and the section's whole river line (past the stretch's ends too)."""

    center_lines: list[LineString]
    canal: bool
    include_areas: list[str]
    river_lines: list[LineString] | None = None


class _Near(NamedTuple):
    touch: object
    corridor: object
    own_river: object
    clubs_m: list[tuple[float, float]]
    include_areas: list[str]


def outline(frame: Frame, stretch: Stretch, areas: list[tuple[dict, object]], clubs_m: list[tuple[float, float]]):
    """The section's water: map areas along the river line, cut square at its
    ends, plus a band where the map has none, plus the club's own harbour and
    the water its launch point lies in."""
    center_lines = stretch.center_lines
    merged = line_merge(MultiLineString(center_lines), directed=True) if len(center_lines) > 1 else center_lines[0]
    corridor = merged.buffer(MAX_HALF_WIDTH_M, cap_style="flat", join_style="round")
    touch = merged.buffer(5)
    w, s, e, n = frame.to_deg(corridor).bounds
    # The launch waters are looked for around the clubs too, as they can lie off the
    # stretch; everything else only along the stretch, as before.
    lw, ls, le, ln = _launch_box(frame, (w, s, e, n), clubs_m)
    # The section's own river past the stretch's ends: a piece of the river there
    # (beyond a weir) is never a launch water, or it pulls in clubs that row elsewhere.
    # A water the overrides include still is (the Staabe above the Königs Wusterhausen lock).
    beyond = unary_union(stretch.river_lines).difference(corridor) if stretch.river_lines else None
    own_river = beyond.buffer(5) if beyond is not None and not beyond.is_empty else None
    near = _Near(touch, corridor, own_river, clubs_m, stretch.include_areas)
    found = {"keep": [], "own": [], "launch": [], "": []}
    for tags, geom in areas:
        gw, gs, ge, gn = geom.bounds
        if gw > le or ge < lw or gs > ln or gn < ls:
            continue
        g = frame.to_m(geom).buffer(0)
        if _is_launch_water(tags, g, near):
            found["launch"].append(g)
        elif not (gw > e or ge < w or gs > n or gn < s):
            found[_area_role(tags, g, near)].append(g)
    keep = found["keep"]
    water = unary_union(keep).intersection(corridor) if keep else Polygon()
    # Only the pieces the river line runs through (no side arms cut off by the corridor).
    pieces = [p for p in getattr(water, "geoms", [water]) if not p.is_empty and p.intersects(touch)]
    band = merged.buffer(BAND_M["canal" if stretch.canal else "river"] / 2, cap_style="flat")
    core = unary_union(pieces + [band] + found["own"]).buffer(0)
    shape = unary_union([core] + found["launch"]).buffer(0)
    # The core (without the launch waters) decides whether a club lies on the stretch: a piece of the
    # river beyond a weir must not pull a club in.
    return shape.simplify(SIMPLIFY_M, preserve_topology=True), merged, core.simplify(SIMPLIFY_M, preserve_topology=True)


def _launch_box(frame: Frame, box: tuple[float, float, float, float], clubs_m: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    lw, ls, le, ln = box
    for p in clubs_m:
        lon, lat = frame.deg(*p)
        lw, ls, le, ln = min(lw, lon - 0.01), min(ls, lat - 0.01), max(le, lon + 0.01), max(ln, lat + 0.01)
    return lw, ls, le, ln


def _is_launch_water(tags: dict, g, near: _Near) -> bool:
    """A small water a club's launch point lies in that the river line does not run through."""
    if (g.area <= LAUNCH_WATER_MAX_M2 and not g.intersects(near.touch)
            and not (near.own_river is not None and g.intersects(near.own_river) and tags.get("name") not in near.include_areas)
            and any(g.distance(Point(p)) <= LAUNCH_WATER_M for p in near.clubs_m)):
        if VERBOSE:
            print(f"  launch water: {tags.get('name') or tags.get('water') or tags.get('natural')} {g.area / 1e4:.1f} ha", flush=True)
        return True
    return False


def _area_role(tags: dict, g, near: _Near) -> str:
    """"own" (the club's harbour, an included water), "keep" (river area the line runs through) or "" (left out)."""
    harbour = tags.get("water") in ("harbour", "basin") or tags.get("landuse") == "harbour"
    river_area = tags.get("water") in ("river", "canal") or tags.get("waterway") == "riverbank"
    named = tags.get("name") in near.include_areas and not river_area
    if harbour or named:
        near_club = any(g.distance(Point(p)) <= OWN_HARBOUR_M for p in near.clubs_m)
        if near_club or (named and g.intersects(near.corridor)):
            if VERBOSE:
                print(f"  own: {tags.get('name') or tags.get('water') or tags.get('landuse')} {g.area / 1e4:.1f} ha", flush=True)
            return "own"
        return ""
    return "keep" if g.intersects(near.touch) else ""


def build(ex: Extract, g: dict, override: dict) -> dict:
    return _SectionBuild(ex, g, override).run()


class _SectionBuild:
    """One section being built: the group's river (and the waters the overrides include) walked both ways from the clubs."""

    def __init__(self, ex: Extract, g: dict, override: dict):
        self.ex, self.g, self.override = ex, g, override
        self.lat, self.lon = g["at"]
        self.frame = Frame(self.lat, self.lon)
        self.data = ex.query(self.lat, self.lon, QUERY_KM, g["water"])
        self.els = self.data["elements"]
        self.ways = [e for e in self.els if e["type"] == "way" and e.get("tags", {}).get("waterway") in ("river", "canal") and e.get("geometry")]
        self.include = override.get("include") or []
        self.clubs_m, self.rivers, self.allowed = [], [], []
        self.lengths, self.km_signs, self.harbour_polys = {}, [], []
        self.lines, self.sides, self.canal = [], {}, False
        self.carry = {}  # joined water -> the side it carries on
        self.carry_at, self.carry_km = {}, {}  # where the side ran into it, and how far from the club that is

    def run(self) -> dict:
        if not self.ways:
            return {"error": "no river line found"}
        frame = self.frame
        self.clubs_m = [frame.m(p[1], p[0]) for p in self.g["points"]]
        name = self._main_river()
        if isinstance(name, dict):
            return name
        els = self.els
        self.lengths = self.data.get("lengths", {})
        self.km_signs = [(e["tags"].get("distance", ""), frame.m(e["lon"], e["lat"])) for e in els
                         if e["type"] == "node" and e.get("tags", {}).get("waterway") == "milestone"]
        self.harbour_polys = self._harbour_polys()
        self.allowed = [COMPASS[w] for w in re.split(r"\s+and\s+|,\s*", self.override.get("direction", "")) if w in COMPASS]
        self.rivers = [name] + [n for n in self.include if n != name]
        for i, river_name in enumerate(self.rivers):
            self._walk_river(i, river_name)
        if not self.lines:
            return {"error": f"no walkable line of {name} near the club"}
        return self._section(name)

    def _way_dist(self, w: dict) -> float:
        pts = [self.frame.m(p["lon"], p["lat"]) for p in w["geometry"]]
        return LineString(pts).distance(Point(0, 0)) if len(pts) > 1 else 1e9

    def _main_river(self) -> str | dict:
        """The name of the river line nearest the clubs, or an error."""
        g, ways, way_dist = self.g, self.ways, self._way_dist
        own = [w for w in ways if same_water(w["tags"].get("name", ""), g["water"]) and way_dist(w) < 1500]
        extra = [w for w in ways if w["tags"].get("name") in self.include and way_dist(w) < 1500]
        named = [w for w in ways if w["tags"].get("name") and way_dist(w) < 1500]
        if not (own or extra or named):
            # The launch point is off its water: say where the water is, for a hand fix.
            far = [w for w in ways if same_water(w["tags"].get("name", ""), g["water"])]
            if far:
                return self._off_water(far)
        nearest = min(own or extra or named or ways, key=way_dist)
        if VERBOSE:
            near = sorted({(round(way_dist(w)), w["tags"].get("name", ""), w["tags"]["waterway"]) for w in ways if way_dist(w) < 1000})[:8]
            print(f"  {g['water']}: lines within 1 km {near}", flush=True)
        return nearest["tags"].get("name", "") or {"error": "the nearest river line has no name"}

    def _off_water(self, far: list[dict]) -> dict:
        frame = self.frame
        w = min(far, key=self._way_dist)
        line = LineString([frame.m(p["lon"], p["lat"]) for p in w["geometry"]])
        at = line.interpolate(line.project(Point(0, 0)))
        lon_, lat_ = frame.deg(at.x, at.y)
        return {"error": f"launch point {self._way_dist(w) / 1000:.1f} km from the {self.g['water']}; nearest point of it {lat_:.5f}, {lon_:.5f}"}

    def _harbour_polys(self) -> list:
        frame, out = self.frame, []
        for e in self.els:
            if e.get("harbour") and len(e.get("geometry", [])) >= 4:
                t = e.get("tags", {})
                out.append((t.get("name") or t.get("water") or t.get("landuse"), Polygon([frame.m(p["lon"], p["lat"]) for p in e["geometry"]]).buffer(0)))
        return out

    def _walk_river(self, i: int, river_name: str) -> None:
        river_ways = self.ways if i == 0 else self.ex.lines_named(river_name, self.lat, self.lon, REACH_KM + 2)
        if not any(w["tags"].get("name") == river_name for w in river_ways):
            return
        river = River(self.frame, river_ways, river_name, self.els, self.data.get("continues", set()) if i == 0 else set())
        starts = [river.nearest(*p) for p in self.clubs_m]
        starts = [s for s in starts if s is not None and math.hypot(*river.coords[s]) <= INCLUDE_NEAR_KM * 1000]
        if river_name in self.carry_at:
            # A water the side ran into: walk on from where it did.
            starts = [river.nearest(*self.carry_at[river_name])]
        if not starts:
            return
        start = min(starts, key=lambda s: math.hypot(*river.coords[s]))
        self.canal = self.canal or (i == 0 and river.is_canal)
        for downstream in (True, False):
            self._walk_side(i, river, start, downstream)

    def _walk_side(self, i: int, river: River, start: int, downstream: bool) -> None:
        river_name = river.name
        key = "down" if downstream else "up"
        offset = self.carry_km.get(river_name, 0.0) if self.carry.get(river_name) == key else 0.0
        ends = (self.override.get("ends") or {}).get(river_name)
        side = self._ruled_side(river, start, downstream, ends) if ends else self._open_side(river, start, downstream, offset)
        if side is None:
            return
        walk, limit = side
        if VERBOSE:
            print(f"  {river_name} {key}: reach {max(walk['dist'].values()) / 1000:.2f} km, stops "
                  + "; ".join(f"{d / 1000:.2f} {kind} {label}".strip() for d, kind, label in walk["stops"][:12]), flush=True)
        self._carry_on(i, river, key, offset, side)
        self.lines += river.lines(walk, limit[0] * 1000)
        # A side carries on into a water it ran into; an included arm's own mouth must not cut it short.
        if i == 0 or (self.carry.get(river_name) == key and offset + limit[0] >= self.sides.get(key, {}).get("km", 0.0)):
            self.sides[key] = self._side_end(river, walk, offset, limit)

    @staticmethod
    def _ruled_side(river: River, start: int, downstream: bool, ends: dict) -> tuple[dict, tuple] | None:
        """The club's own rowing rules say how far it rows each way, through weirs and locks."""
        walk = river.walk(start, downstream, ignore_barriers_m=math.inf, reach_m=(max(ends.values()) + 1) * 1000)
        bearing = river.bearing(walk)
        end_km = ends.get("down" if downstream else "up")
        if end_km is None and bearing is not None:
            end_km = next((km for way, km in ends.items() if way in COMPASS
                           and abs((bearing - COMPASS[way] + 180) % 360 - 180) <= 67.5), None)
        if not end_km:
            return None
        return walk, (round(min(end_km, max(walk["dist"].values()) / 1000), 2), "club's water", "the club's rowing rules")

    def _open_side(self, river: River, start: int, downstream: bool, offset: float) -> tuple[dict, tuple] | None:
        allowed = self.allowed
        # Where a weir or lock sits right at the boathouse, the owner named the side the club rows on.
        reach_m = (REACH_KM - offset) * 1000
        ignore_m = 500 if allowed else 0.0
        walk = river.walk(start, downstream, ignore_barriers_m=ignore_m, reach_m=reach_m)
        if max(walk["dist"].values()) < 1000 and not any(kind == "barrier" for _, kind, _ in walk["stops"]):
            # Stuck on a dead-end arm (no weir): walk from the arm beside it that reaches furthest.
            walk = max((river.walk(s, downstream, ignore_barriers_m=ignore_m, reach_m=reach_m)
                        for s in river.starts_near(start)), key=lambda w: max(w["dist"].values()))
        bearing = river.bearing(walk)
        behind = None
        if allowed and bearing is not None and not any(abs((bearing - a + 180) % 360 - 180) <= 67.5 for a in allowed):
            # The other side counts only for the water right in front of the boathouse, where the owner asked for it.
            behind = self.override.get("behindKm")
            if not behind:
                return None
        cap = CAP_CANAL_KM if river.is_canal else (CAP_DOWN_KM if downstream else CAP_UP_KM)
        cap = max(cap - offset, 0.5)  # counted from the club, also on a water the side ran into
        marks = Marks(self.lengths, harbours_along(river, walk, self.harbour_polys), self.km_signs)
        limit = side_limit(river, walk, marks, cap)
        if behind and limit[0] > behind:
            limit = (behind, "in front", "in front of the boathouse")
        return walk, limit

    def _carry_on(self, i: int, river: River, key: str, offset: float, side: tuple[dict, tuple]) -> None:
        """Note a water the side (walk, limit) runs into, where it carries on."""
        walk, limit = side
        rivers = self.rivers
        end_xy = river.coords[min(walk["dist"], key=lambda n: abs(walk["dist"][n] - limit[0] * 1000))]
        # Ends right where it runs into another named water (an arm with its own name): walk on in that one.
        joined = limit[2] if limit[1] == "mouth" else ""
        if (limit[0] < JOIN_ON_KM and joined and joined not in rivers and joined not in WATERWAY_KINDS
                and len(rivers) < len(self.include) + 3):
            rivers.append(joined)
        elif limit[1] in ("mouth", "line end") and (i == 0 or self.carry.get(river.name) == key):
            # Or into a water the overrides include for this club, however far from it.
            joined = self._included_water_at(i, end_xy)
        else:
            joined = ""
        if joined in rivers[i + 1:] and joined not in self.carry:
            self.carry[joined], self.carry_at[joined], self.carry_km[joined] = key, end_xy, offset + limit[0]

    def _included_water_at(self, i: int, end_xy: tuple[float, float]) -> str:
        frame = self.frame
        return next((n for n in self.rivers[i + 1:] if n not in self.carry and any(
            math.dist(frame.m(p["lon"], p["lat"]), end_xy) < 60
            for w in self.ex.lines_named(n, self.lat, self.lon, REACH_KM + 2) for p in w["geometry"])), "")

    def _side_end(self, river: River, walk: dict, offset: float, limit: tuple) -> dict:
        end = next((n for n in walk["dist"] if abs(walk["dist"][n] - limit[0] * 1000) < 1), None)
        end = end or min(walk["dist"], key=lambda n: abs(walk["dist"][n] - limit[0] * 1000))
        return {"km": round(offset + limit[0], 2), "end": limit[1], "what": limit[2],
                "at": [round(v, 5) for v in self.frame.deg(*river.coords[end])[::-1]]}

    def _section(self, name: str) -> dict:
        lat, lon, frame, lines = self.lat, self.lon, self.frame, self.lines
        k = math.cos(math.radians(lat))
        reach_deg = (REACH_KM + 2) / 110.574
        areas = self.ex.areas(lat - reach_deg, lon - reach_deg / k, lat + reach_deg, lon + reach_deg / k)
        river_lines = [LineString([frame.m(p["lon"], p["lat"]) for p in w["geometry"]]) for w in self.ways
                       if w["tags"].get("name") == name and len(w["geometry"]) > 1]
        shape, flow, core = outline(frame, Stretch(lines, self.canal, self.include, river_lines), areas, self.clubs_m)
        return {"river": name, "kind": "canal" if self.canal else "river", "shape": frame.to_deg(shape), "core": frame.to_deg(core),
                "flow": frame.to_deg(flow.simplify(10)),
                "lengthKm": round(sum(l.length for l in lines) / 1000, 1), **self.sides}


def geojson(section_id: str, name: str, shape, flow) -> dict:
    def rounded(geom):
        return json.loads(json.dumps(mapping(geom)), parse_float=lambda v: round(float(v), 5))

    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": section_id, "name": name, "source": "© OpenStreetMap contributors, ODbL"}, "geometry": rounded(shape)},
        {"type": "Feature", "properties": {"role": "flow", "note": "river line, pointing downstream"}, "geometry": rounded(flow)},
    ]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("lines")
    ap.add_argument("water")
    ap.add_argument("--only", default="", help="comma-separated club ids: rebuild only their sections")
    ap.add_argument("--verbose", action="store_true", help="print each side's walk")
    args = ap.parse_args()
    global VERBOSE
    VERBOSE = args.verbose
    overrides = {cid: o for country in json.loads(OVERRIDES.read_text(encoding="utf-8")).values() if isinstance(country, dict) for cid, o in country.items()}
    ex = Extract(args.lines, args.water, lakes=True)
    ex.all_milestones = True
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"sections": []}
    run = _Run(set(filter(None, args.only.split(","))), {c: s for s in old["sections"] for c in s["clubs"]})
    queue = groups()
    while queue:
        g = queue.pop(0)
        if run.only and not (run.only & set(g["clubs"])):
            run.keep_old(g)
            continue
        # Clubs that left another group join a section of the same water that already reaches them all;
        # so does a group the overrides join to the stretch it lies on ("join", as on the Alster).
        joins = any(overrides.get(c, {}).get("join") for c in g["clubs"])
        home = run.home_section(g) if g.get("left") or joins else None
        if home:
            home["clubs"] += g["clubs"]
            print(f"JOINED {home['id']}: {g['clubs']}", flush=True)
            continue
        override = {}
        for c in g["clubs"]:
            for key, value in overrides.get(c, {}).items():
                override.setdefault(key, value)
        run.place_group(ex, g, override, queue)
    for s in old["sections"]:
        if s["id"] not in run.used_ids and not run.only:
            (OUTLINES / f"{s['id']}.geojson").unlink(missing_ok=True)
    _write_sections(run.sections, run.problems)


class _Run:
    """The sections built so far in one run, and the old ones kept (--only)."""

    def __init__(self, only: set[str], kept: dict[str, dict]):
        self.only, self.kept = only, kept
        self.sections, self.used_ids, self.problems = [], set(), []
        self.shapes = {}  # section id -> outline, for clubs that leave their group

    def keep_old(self, g: dict) -> None:
        """Keep every section of the group's clubs (a split group has more than one)."""
        for k in (self.kept[c] for c in g["clubs"] if c in self.kept):
            if k["id"] in self.used_ids:
                continue
            self.sections.append(k)
            self.used_ids.add(k["id"])
            path = OUTLINES / f"{k['id']}.geojson"
            if path.exists():
                self.shapes[k["id"]] = shapely.geometry.shape(json.loads(path.read_text(encoding="utf-8"))["features"][0]["geometry"])

    def home_section(self, g: dict) -> dict | None:
        return next((s for s in self.sections if s["water"] == g["lakeId"] and s["id"] in self.shapes
                     and all(outside_m(self.shapes[s["id"]], p) <= OUTSIDE_M for p in g["points"])), None)

    def place_group(self, ex: Extract, g: dict, override: dict, queue: list[dict]) -> None:
        place = Counter(g["towns"]).most_common(1)[0][0]
        section_id = base = f"{g['lakeId']}-{slug(place)}"
        n = 2
        while section_id in self.used_ids:
            section_id, n = f"{base}-{n}", n + 1
        try:
            r = build(ex, g, override)
        except Exception as e:  # one broken river must not stop the others
            r = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        if "error" in r:
            self.problems.append((g["clubs"], r["error"]))
            print(f"PROBLEM {g['lakeId']} {g['clubs']}: {r['error']}", flush=True)
            return
        out = [i for i, p in enumerate(g["points"]) if outside_m(r["core"], p) > OUTSIDE_M]
        if out and len(out) < len(g["points"]):
            # Split the group: the clubs inside build again on their own, the others come last.
            print(f"SPLIT {g['lakeId']}: {[g['clubs'][i] for i in out]} lie outside the section", flush=True)
            queue.insert(0, subgroup(g, [i for i in range(len(g["points"])) if i not in out]))
            queue.append({**subgroup(g, out), "left": True})
            return
        self.used_ids.add(section_id)
        self.shapes[section_id] = r["shape"]
        lat, lon = g["at"]
        section = {"id": section_id, "water": g["lakeId"], "name": g["water"], "river": r["river"], "waterway": r["kind"],
                   "country": g["country"], "place": place, "center": {"lat": round(lat, 5), "lon": round(lon, 5)},
                   "clubs": g["clubs"], "lengthKm": r["lengthKm"], "up": r.get("up"), "down": r.get("down"),
                   "pictureBox": _picture_box(g["at"], r["shape"])}
        self.sections.append(section)
        _write_outlines(section_id, g, r, override)
        ends = " / ".join(f"{k} {v['km']} km {v['end']} {v['what']}".strip() for k, v in (("up", r.get("up")), ("down", r.get("down"))) if v)
        print(f"SECTION {section_id} ({len(g['clubs'])} clubs, {r['lengthKm']} km): {ends}", flush=True)


def _picture_box(at: tuple[float, float], shape) -> list[float]:
    """The satellite picture box: the section's outline, at most PICTURE_HALF_KM around the club."""
    lat, lon = at
    dlat, dlon = PICTURE_HALF_KM / 110.574, PICTURE_HALF_KM / (111.32 * math.cos(math.radians(lat)))
    w, s, e, nb = shape.bounds
    return [round(max(w, lon - dlon), 5), round(max(s, lat - dlat), 5), round(min(e, lon + dlon), 5), round(min(nb, lat + dlat), 5)]


def _write_outlines(section_id: str, g: dict, r: dict, override: dict) -> None:
    (OUTLINES / f"{section_id}.geojson").write_text(
        json.dumps(geojson(section_id, g["water"], r["shape"], r["flow"]), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    if override.get("alsoLake"):
        # A lake on this stretch whose clubs stay lake clubs gets the same outline (one Alster for all of Hamburg).
        lake_path = OUTLINES / f"{override['alsoLake']}.geojson"
        lake = json.loads(lake_path.read_text(encoding="utf-8"))["properties"] if lake_path.exists() else {"id": override["alsoLake"]}
        lake_path.write_text(json.dumps({"type": "Feature", "properties": {**lake, "joined": section_id},
                                         "geometry": geojson(section_id, "", r["shape"], r["flow"])["features"][0]["geometry"]},
                                        ensure_ascii=False) + "\n", encoding="utf-8")


def _write_sections(sections: list[dict], problems: list) -> None:
    sections.sort(key=lambda s: s["id"])
    OUT.write_text(json.dumps({
        "comment": "River sections of the river and canal clubs, built by scripts/build_river_sections.py from OpenStreetMap "
                   "(© OpenStreetMap contributors, ODbL); outlines in data/outlines/<id>.geojson. up/down: where the stretch "
                   "ends each way (km from the club, what ends it: weir/lock, river, harbour, mouth, line end, km sign, cap).",
        "sections": sections}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    lengths = sorted(s["lengthKm"] for s in sections)
    print(f"{len(sections)} sections for {sum(len(s['clubs']) for s in sections)} clubs; length median "
          f"{lengths[len(lengths) // 2] if lengths else 0} km, max {lengths[-1] if lengths else 0} km; {len(problems)} problems")


if __name__ == "__main__":
    main()
