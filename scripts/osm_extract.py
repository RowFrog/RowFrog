#!/usr/bin/env python3
"""Answers the river and water questions from downloaded OpenStreetMap
extracts instead of the busy public Overpass servers (build_river_sections.py,
for the river sections the app uses).

The workflow "River sections" (river-sections.yml) downloads the Geofabrik extracts for
Germany, Austria and Switzerland and filters them with osmium into
  lines.osm.pbf        river and canal lines, weirs, dams, locks, waterfalls, river km signs
  water.geojsonseq     water areas (natural=water, landuse=reservoir, riverbank)
This module loads them and hands build_river_sections.py the same kind
of elements an Overpass query would. With `lakes=True` it also keeps the
lakes and reservoirs big enough to lie on a river (a weir's backwater such as
the Harkortsee), for the section outlines. Data © OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Callable
from typing import NamedTuple

import osmium
from shapely.geometry import shape

CELL = 0.05  # degrees, for the grid index
BARRIERS = ("weir", "dam", "lock_gate", "waterfall")
RIVER_AREAS = ("river", "canal", "harbour", "basin")
LAKE_AREAS = (None, "lake", "reservoir", "oxbow", "lock", "pond", "lagoon")
# About 0.01 km² in square degrees: smaller ponds can't be part of a river section.
MIN_LAKE_DEG2 = 1.2e-6


def _cells(s, w, n, e):
    for i in range(int(math.floor(s / CELL)), int(math.floor(n / CELL)) + 1):
        for j in range(int(math.floor(w / CELL)), int(math.floor(e / CELL)) + 1):
            yield i, j


class _Lines(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.ways, self.nodes = {}, {}

    def node(self, n):
        t = dict(n.tags)
        if t.get("waterway") in BARRIERS + ("milestone",):
            self.nodes[n.id] = {"type": "node", "id": n.id, "lat": n.location.lat, "lon": n.location.lon, "tags": t}

    def way(self, w):
        t = dict(w.tags)
        if not (t.get("waterway") in ("river", "canal") + BARRIERS or t.get("lock") == "yes"):
            return
        try:
            geom = [{"lat": nd.location.lat, "lon": nd.location.lon} for nd in w.nodes]
        except osmium.InvalidLocationError:
            return
        self.ways[w.id] = {"type": "way", "id": w.id, "tags": t, "nodes": [nd.ref for nd in w.nodes], "geometry": geom}


class _Around(NamedTuple):
    """A query's point (lat, lon), cos(lat), the grid cells of its box and the distance in km from the point."""

    lat: float
    lon: float
    k: float
    box: list
    dist_km: Callable


class Extract:
    def __init__(self, lines_pbf: str, water_seq: str | None = None, lakes: bool = False):
        h = _Lines()
        h.apply_file(lines_pbf, locations=True, idx="flex_mem")
        self.ways, self.nodes = h.ways, h.nodes
        self.way_grid, self.node_grid = defaultdict(set), defaultdict(set)
        self.ways_of_node = defaultdict(list)
        for w in self.ways.values():
            lats = [p["lat"] for p in w["geometry"]]
            lons = [p["lon"] for p in w["geometry"]]
            for c in _cells(min(lats), min(lons), max(lats), max(lons)):
                self.way_grid[c].add(w["id"])
            if w["tags"].get("waterway") in ("river", "canal"):
                for nid in w["nodes"]:
                    self.ways_of_node[nid].append(w["id"])
        for n in self.nodes.values():
            self.node_grid[next(_cells(n["lat"], n["lon"], n["lat"], n["lon"]))].add(n["id"])
        self.all_milestones = False  # river km signs across the whole box, not just near the point
        self.water = []  # (tags, geometry) of river/canal areas (widths) and harbours
        self.water_grid = defaultdict(list)
        if water_seq:
            self._read_water(water_seq, lakes)
        print(f"extract: {len(self.ways)} lines, {len(self.nodes)} barrier/km nodes, {len(self.water)} river areas", flush=True)

    def _read_water(self, water_seq: str, lakes: bool) -> None:
        """Keeps the river and canal areas and harbours of the water file, and with `lakes` its lakes and
        reservoirs big enough to count, with a grid of the cells each touches."""
        for f in read_water(water_seq):
            t = f["properties"]
            river = t.get("waterway") == "riverbank" or t.get("water") in RIVER_AREAS or t.get("landuse") == "harbour"
            lake = lakes and (t.get("natural") == "water" or t.get("landuse") == "reservoir") and t.get("water") in LAKE_AREAS
            if river or lake:
                g = shape(f["geometry"])
                if not river and g.area < MIN_LAKE_DEG2:
                    continue
                k = len(self.water)
                self.water.append((t, g))
                w, s, e, n = g.bounds
                for c in _cells(s, w, n, e):
                    self.water_grid[c].append(k)

    def query(self, lat: float, lon: float, max_km: float, prefer: str = "") -> dict:
        """Like an Overpass query: the waters near the point, the
        named river and the lines touching it, and weirs/locks in a box."""
        k = math.cos(math.radians(lat))
        near_d = 1.5 / 110.574
        near = {wid for c in _cells(lat - near_d, lon - near_d / k, lat + near_d, lon + near_d / k) for wid in self.way_grid[c]}

        def dist_km(p):
            return math.hypot((p["lat"] - lat) * 110.574, (p["lon"] - lon) * 111.32 * k)

        lines = [self.ways[w] for w in near if self.ways[w]["tags"].get("waterway") in ("river", "canal")]
        lines = [w for w in lines if min(dist_km(p) for p in w["geometry"]) <= 1.5]
        els = {("way", w["id"]): w for w in lines}
        dlat, dlon = (max_km + 2) / 110.574, (max_km + 2) / (111.32 * k)
        at = _Around(lat, lon, k, list(_cells(lat - dlat, lon - dlon, lat + dlat, lon + dlon)), dist_km)
        continues = self._add_named_river(els, lines, prefer, at, max_km) if lines else set()
        self._add_barriers_and_marks(els, at, max_km)
        self._add_river_areas(els, at)
        self._add_harbours(els, at)
        return {"elements": [e for e in els.values() if e["type"] != "marker"], "lengths": self._river_lengths(els, at),
                "continues": continues}

    def _add_named_river(self, els: dict, lines: list[dict], prefer: str, at: _Around, max_km: float) -> set[int]:
        """The club's own water when its line is near, else the nearest named line: all lines of that
        name in the box, its unnamed fairway pieces (returned) and the lines touching it."""
        own = [w for w in lines if prefer and w["tags"].get("name") == prefer]
        named = [w for w in lines if w["tags"].get("name")]
        nearest = min(own or named or lines, key=lambda w: min(at.dist_km(p) for p in w["geometry"]))
        name = nearest["tags"].get("name", "")
        if not name:
            return set()
        for c in at.box:
            for wid in self.way_grid[c]:
                w = self.ways[wid]
                if w["tags"].get("name") == name and w["tags"].get("waterway") in ("river", "canal"):
                    els[("way", wid)] = w
        named = [w for w in els.values() if w["tags"].get("name") == name]
        continues = self._unnamed_fairway(named, at.dist_km, max_km + 2)
        for wid in continues:
            els[("way", wid)] = self.ways[wid]
        for w in named:
            for nid in w["nodes"]:
                for other in self.ways_of_node.get(nid, ()):
                    els.setdefault(("way", other), self.ways[other])
        return continues

    def _add_barriers_and_marks(self, els: dict, at: _Around, max_km: float) -> None:
        """Weirs, locks and other barriers in the box, and the river km signs near the point."""
        for c in at.box:
            for wid in self.way_grid[c]:
                w = self.ways[wid]
                if w["tags"].get("waterway") in BARRIERS or w["tags"].get("lock") == "yes":
                    els[("way", wid)] = w
            for nid in self.node_grid[c]:
                n = self.nodes[nid]
                if n["tags"].get("waterway") in BARRIERS or at.dist_km(n) <= 2 or (self.all_milestones and at.dist_km(n) <= max_km):
                    els[("node", nid)] = n

    def _add_river_areas(self, els: dict, at: _Around) -> None:
        """River areas near the point, as closed ways for the width."""
        nd = 1.5 / 110.574
        for c in _cells(at.lat - nd, at.lon - nd / at.k, at.lat + nd, at.lon + nd / at.k):
            for i in self.water_grid[c]:
                t, g = self.water[i]
                if t.get("water") not in ("river", "canal") and t.get("waterway") != "riverbank":
                    continue
                for j, poly in enumerate(getattr(g, "geoms", [g])):
                    ring = [{"lat": y, "lon": x} for x, y in poly.exterior.coords]
                    els[("area", i, j)] = {"type": "way", "id": -i, "tags": t, "nodes": [], "geometry": ring}

    def _add_harbours(self, els: dict, at: _Around) -> None:
        """Harbours along the whole reach."""
        for c in at.box:
            for i in self.water_grid[c]:
                t, g = self.water[i]
                if (t.get("water") in ("harbour", "basin") or t.get("landuse") == "harbour") and ("harbour", i) not in els:
                    for j, poly in enumerate(getattr(g, "geoms", [g])):
                        ring = [{"lat": y, "lon": x} for x, y in poly.exterior.coords]
                        els[("harbour", i, j)] = {"type": "area", "id": -i, "tags": t, "harbour": True, "geometry": ring}
                    els[("harbour", i)] = {"type": "marker", "tags": {}}

    def _river_lengths(self, els: dict, at: _Around) -> dict[str, int]:
        """How long each touching river is (km of its named lines in the box), to tell big tributaries from brooks."""
        names = {w["tags"].get("name") for w in els.values() if w["type"] == "way" and w["tags"].get("waterway") in ("river", "canal")}
        lengths = defaultdict(float)
        counted = set()
        for c in at.box:
            for wid in self.way_grid[c]:
                w = self.ways[wid]
                n = w["tags"].get("name")
                if n in names and wid not in counted and w["tags"].get("waterway") in ("river", "canal"):
                    counted.add(wid)
                    g = w["geometry"]
                    lengths[n] += sum(math.hypot((a["lat"] - b["lat"]) * 110.574, (a["lon"] - b["lon"]) * 111.32 * at.k) for a, b in zip(g, g[1:], strict=False))
        return {n: round(v) for n, v in lengths.items()}

    def _unnamed_fairway(self, named: list[dict], dist_km, max_km: float) -> set[int]:
        """Pieces of a river's fairway the map left without the name (an unnamed
        line with a CEMT class, as on the Saar in Saarbrücken or the Teltowkanal
        below the Kleinmachnow lock): chained on from the ends of the named
        lines, so the walk does not stop where the name is missing."""
        found, seen = set(), set()
        frontier = {n for w in named for n in (w["nodes"][0], w["nodes"][-1])}
        while frontier:
            seen |= frontier
            nxt = set()
            for nid in frontier:
                for wid in self.ways_of_node.get(nid, ()):
                    w = self.ways[wid]
                    if wid in found or w["tags"].get("name") or "CEMT" not in w["tags"]:
                        continue
                    if min(dist_km(p) for p in w["geometry"]) > max_km:
                        continue
                    found.add(wid)
                    nxt |= {w["nodes"][0], w["nodes"][-1]} - seen
            frontier = nxt
        return found


    def areas(self, south: float, west: float, north: float, east: float) -> list[tuple[dict, object]]:
        """The kept water areas (tags, shapely geometry in lon/lat) touching the box."""
        found = {i for c in _cells(south, west, north, east) for i in self.water_grid[c]}
        out = []
        for i in sorted(found):
            t, g = self.water[i]
            w, s, e, n = g.bounds
            if w <= east and e >= west and s <= north and n >= south:
                out.append((t, g))
        return out

    def lines_named(self, name: str, lat: float, lon: float, max_km: float) -> list[dict]:
        """River and canal lines called `name` in a box max_km around the point,
        and the lines touching them."""
        k = math.cos(math.radians(lat))
        dlat, dlon = max_km / 110.574, max_km / (111.32 * k)
        found = {}
        for c in _cells(lat - dlat, lon - dlon, lat + dlat, lon + dlon):
            for wid in self.way_grid[c]:
                w = self.ways[wid]
                if w["tags"].get("name") == name and w["tags"].get("waterway") in ("river", "canal"):
                    found[wid] = w
        for w in list(found.values()):
            for nid in w["nodes"]:
                for other in self.ways_of_node.get(nid, ()):
                    found.setdefault(other, self.ways[other])
        return list(found.values())


def read_water(path: str):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip().lstrip("\x1e")
            if line:
                yield json.loads(line)
