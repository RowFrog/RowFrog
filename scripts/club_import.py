"""Shared steps of the club imports: geocoding, finding the water, writing a catalog.

Each import (DRV, ÖRV, Swiss Rowing, OpenStreetMap per country) reads its own
source into club dicts with a position, then calls place() to find the lake or
river each club lies on, and write_catalog() to save data/catalogs/<cc>-<source>.json.

Positions and waters: © OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from discover_clubs import _run, slug, water_rings
from live_check import nearest_shore

ROOT = Path(__file__).resolve().parents[1]
CATALOGS = ROOT / "data" / "catalogs"
GEOCODE_CACHE = ROOT / "data" / "geocode.json"
OUTLINES = ROOT / "data" / "outlines"
UA = "RowFrog/0.1 (+https://github.com/RowFrog/RowFrog)"
LAKE_M = 300.0
RIVER_M = 400.0
BATCH = 20


def get(url: str, language: str = "de") -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": language})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8")
        except OSError:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError


def load_geocode_cache() -> dict:
    return json.loads(GEOCODE_CACHE.read_text(encoding="utf-8")) if GEOCODE_CACHE.exists() else {}


def save_geocode_cache(cache: dict) -> None:
    GEOCODE_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def geocode(street: str, plz: str, town: str, cache: dict, country: str = "de") -> dict | None:
    """The address's position from Nominatim, cached; German keys have no country prefix."""
    key = f"{street}|{plz}|{town}" if country == "de" else f"{country}|{street}|{plz}|{town}"
    if key in cache:
        return cache[key]
    tries = []
    if street:
        tries.append(("street", {"street": street, "postalcode": plz, "city": town}))
        tries.append(("street", {"q": f"{street}, {plz} {town}"}))
    tries.append(("town", {"postalcode": plz, "city": town}))
    result = None
    for precision, params in tries:
        q = urllib.parse.urlencode({**params, "countrycodes": country, "format": "jsonv2", "limit": 1})
        time.sleep(1.1)  # Nominatim usage policy: at most one request per second
        hits = json.loads(get(f"https://nominatim.openstreetmap.org/search?{q}"))
        if hits:
            result = {"lat": round(float(hits[0]["lat"]), 5), "lon": round(float(hits[0]["lon"]), 5), "precision": precision}
            break
    cache[key] = result
    return result


# A harbour basin on a lake is its own OpenStreetMap water ("Fischerhafen" in
# Bregenz); the club rows on the lake around it.
HARBOUR = re.compile(r"(?i)hafen|harbou?r|\bport\b|\bporto\b|becken")


def pick_lake(candidates: list[tuple]) -> tuple | None:
    """The nearest lake of (distance, name, ...) candidates, a harbour basin only
    when no other lake is within reach."""
    if not candidates:
        return None
    return min(candidates, key=lambda c: (bool(HARBOUR.search(c[1])), c[0]))


def query_waters(points: list[tuple[float, float]]) -> list[dict]:
    """Named lakes within LAKE_M and named rivers and canals within RIVER_M of the points.

    River polygons (riverbanks) are left out: they are huge and the river
    line is enough to name the water.
    """
    near = "\n".join(f"way(around:{RIVER_M:.0f},{lat},{lon});" for lat, lon in points)
    return _run(
        f"""
        [out:json][timeout:240];
        ({near})->.near;
        (
          way.near["natural"="water"]["name"]["water"!~"^(river|canal|stream|oxbow|lock)$"];
          way.near["landuse"="reservoir"]["name"];
          rel(bw.near)["natural"="water"]["name"]["water"!~"^(river|canal|stream|oxbow|lock)$"];
          rel(bw.near)["landuse"="reservoir"]["name"];
          way.near["waterway"~"^(river|canal)$"]["name"];
        );
        out geom;
        """
    )


def _batch_waters(elements: list[dict], report: list[str]) -> list[tuple]:
    """(kind, name, OSM id, rings or segments) of the rivers and lakes Overpass found for a batch."""
    waters = []
    for e in elements:
        tags = e.get("tags", {})
        if "waterway" in tags:
            rings = [[(p["lon"], p["lat"]) for p in e.get("geometry", [])]]
            segments = [[a, b] for r in rings for a, b in zip(r, r[1:], strict=False)]
            if segments:
                waters.append(("river", tags["name"], f"way/{e['id']}", segments))
            continue
        try:
            waters.append(("lake", tags["name"], f"{e['type']}/{e['id']}", water_rings(e)))
        except (ValueError, KeyError) as err:
            report.append(f"skip water {tags.get('name')} {e['type']}/{e['id']}: {err}")
    return waters


def _near_waters(lat: float, lon: float, waters: list[tuple]) -> tuple[list[tuple], tuple | None]:
    """The lakes within LAKE_M as (metres, name, OSM id, rings, shore lat, shore lon), and the
    nearest river within RIVER_M as (metres, name) or None."""
    river = None
    near_lakes = []
    for kind, name, osm_id, rings in waters:
        d, slon, slat = nearest_shore(lon, lat, rings)
        if kind == "lake" and d <= LAKE_M:
            near_lakes.append((d, name, osm_id, rings, slat, slon))
        if kind == "river" and d <= RIVER_M and (river is None or d < river[0]):
            river = (d, name)
    return near_lakes, river


def _new_lake(water_id: str, name: str, osm_id: str, rings: list, country: str) -> dict:
    """The catalog entry of a lake new to this import; its outline file is written if there is none yet."""
    lons = [p[0] for p in rings[0]]
    lats = [p[1] for p in rings[0]]
    outline = OUTLINES / f"{water_id}.geojson"
    if not outline.exists():
        outline.write_text(json.dumps({
            "type": "Feature",
            "properties": {"id": water_id, "name": name, "source": "© OpenStreetMap contributors, ODbL"},
            "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in r] for r in rings]},
        }), encoding="utf-8")
    return {
        "id": water_id,
        "name": name,
        "country": country,
        "center": {"lat": round((min(lats) + max(lats)) / 2, 4), "lon": round((min(lons) + max(lons)) / 2, 4)},
        "osm": osm_id,
    }


def place(clubs: list[dict], country: str, report: list[str], id_prefix: str = "") -> tuple[list[dict], list[dict]]:
    """Finds the water of each club and returns (waters, catalog clubs).

    Each club dict needs "name", "_pos" ({"lat", "lon", "precision"}), "_town"
    and "_where" (what the position is, e.g. "boathouse"), plus the catalog
    fields it keeps ("shortName", "address", "website", ...). Keys starting
    with "_" are dropped. Only "street" or "osm" positions are near enough to
    say which water a club is on; others land under "Water near <town>".
    """
    confirmed = json.loads((ROOT / "data" / "locations.json").read_text(encoding="utf-8"))
    confirmed_lakes = {l["name"]: l["id"] for l in confirmed["lakes"]}
    lakes: dict[str, dict] = {}
    rivers: dict[str, dict] = {}
    out = []
    for start in range(0, len(clubs), BATCH):
        batch = clubs[start : start + BATCH]
        exact = [c for c in batch if c["_pos"]["precision"] in ("street", "osm")]
        elements = query_waters([(c["_pos"]["lat"], c["_pos"]["lon"]) for c in exact]) if exact else []
        time.sleep(2)
        waters = _batch_waters(elements, report)

        for c in batch:
            lat, lon = c["_pos"]["lat"], c["_pos"]["lon"]
            near_lakes, river = _near_waters(lat, lon, waters) if c in exact else ([], None)
            lake = pick_lake(near_lakes)
            where = c["_where"]
            if lake:
                d, name, osm_id, rings, lat, lon = lake
                water_id = confirmed_lakes.get(name) or id_prefix + slug(name)
                if water_id in lakes and lakes[water_id]["osm"] != osm_id:
                    water_id = f"{water_id}-{osm_id.split('/')[1]}"
                if water_id not in lakes:
                    lakes[water_id] = _new_lake(water_id, name, osm_id, rings, country)
                precision = f"shore point of {name} nearest the {where}, {d:.0f} m away"
                report.append(f"lake: {c['name']} -> {name}, {d:.0f} m")
            elif river:
                name = river[1]
                water_id = id_prefix + "river-" + slug(name)
                rivers.setdefault(water_id, {"id": water_id, "name": name, "country": country, "center": {"lat": lat, "lon": lon}, "kind": "river"})
                precision = f"{where}, {river[0]:.0f} m from the {name}"
                report.append(f"river: {c['name']} -> {name}")
            else:
                town = c["_town"]
                name = f"Water near {town}"
                water_id = id_prefix + "near-" + slug(town)
                rivers.setdefault(water_id, {"id": water_id, "name": name, "country": country, "center": {"lat": lat, "lon": lon}, "kind": "unknown"})
                precision = f"{where} ({c['_pos']['precision']} level); water not identified"
                report.append(f"no water found: {c['name']} ({c['_pos']['precision']})")

            club = {k: v for k, v in c.items() if not k.startswith("_")}
            club.update({
                "country": country,
                "lakeId": water_id,
                "launchPoint": {"lat": round(lat, 5), "lon": round(lon, 5), "precision": precision, "verified": False},
            })
            out.append(club)
        print(f"{min(start + BATCH, len(clubs))}/{len(clubs)} clubs placed")
    return [*rivers.values(), *lakes.values()], out


WATER_FIXES = ROOT / "data" / "catalogs" / "water-fixes.json"


def _fixed_water(fix: dict, point: dict, country: str, by_id: dict[str, dict]) -> dict:
    """A new water for a hand fix that names one the catalog does not have, centred on the club's
    launch point, with an id no other water has."""
    water_id = ("river-" if fix["kind"] == "river" else "") + slug(fix["water"])
    while water_id in by_id:
        water_id += "-x"
    return {"id": water_id, "name": fix["water"], "country": country,
            "center": {"lat": point["lat"], "lon": point["lon"]}, "kind": fix["kind"]}


def apply_water_fixes(country: str, waters: list[dict], clubs: list[dict]) -> int:
    """Moves clubs the import left under "Water near <town>" to the water named
    for them in water-fixes.json (checked by hand), reusing a water of that
    name in the catalog (or the one its "id" names), and drops "Water near"
    entries no club is left on. A fix with "replace" also moves a club the
    import put on the wrong water (a pond, a harbour basin, a piece of river)
    and drops that water once no club is left on it. Launch points stay until
    scripts/fix_unknown_waters.py --snap moves them to the shore. Returns how
    many clubs moved."""
    fixes = json.loads(WATER_FIXES.read_text(encoding="utf-8")).get(country, {}) if WATER_FIXES.exists() else {}
    by_id = {w["id"]: w for w in waters}
    by_name: dict[str, dict] = {}
    for w in waters:
        if w.get("kind") != "unknown":
            by_name.setdefault(w["name"], w)
    moved = 0
    replaced: set[str] = set()
    for club in clubs:
        fix = fixes.get(club["id"])
        if not fix:
            continue
        current = by_id.get(club["lakeId"], {})
        if current.get("kind") != "unknown" and not fix.get("replace"):
            continue
        water = by_id.get(fix["id"]) if fix.get("id") else by_name.get(fix["water"])
        if water is not None and water["id"] == club["lakeId"]:
            continue
        if water is None:
            water = _fixed_water(fix, club["launchPoint"], country, by_id)
            waters.append(water)
            by_id[water["id"]] = by_name[fix["water"]] = water
        club["lakeId"] = water["id"]
        precision = club["launchPoint"]["precision"]
        if "water not identified" in precision:
            club["launchPoint"]["precision"] = precision.replace("water not identified", f"on the {fix['water']} (checked by hand)")
        elif current.get("kind") != "unknown":
            replaced.add(current.get("id", ""))
            club["launchPoint"]["precision"] = f"on the {fix['water']} (checked by hand), first matched to {current.get('name', '?')}"
        moved += 1
    used = {c["lakeId"] for c in clubs}
    waters[:] = [w for w in waters if (w.get("kind") != "unknown" and w["id"] not in replaced) or w["id"] in used]
    return moved


EXTRA_SITES = ROOT / "data" / "catalogs" / "extra-sites.json"


def apply_extra_sites(country: str, waters: list[dict], clubs: list[dict]) -> int:
    """Adds a second place for clubs that row at more than one site, from
    extra-sites.json (checked by hand): a copy of the club's entry with the
    site's name, address, water and launch point. The water comes along when
    the catalog has none of that id. Returns how many sites were added."""
    sites = json.loads(EXTRA_SITES.read_text(encoding="utf-8")).get(country, {}) if EXTRA_SITES.exists() else {}
    by_id = {c["id"]: c for c in clubs}
    water_ids = {w["id"] for w in waters}
    added = 0
    for site_id, site in sites.items():
        base = by_id.get(site["of"])
        if base is None or site_id in by_id:
            continue
        club = dict(base)
        club.update({
            "id": site_id,
            "name": f"{base['name']} ({site['site']})",
            "shortName": f"{base.get('shortName') or base['name']} ({site['site']})",
            "address": site["address"],
            "lakeId": site["water"]["id"],
            "launchPoint": dict(site["launchPoint"]),
        })
        if site["water"]["id"] not in water_ids:
            waters.append(dict(site["water"]))
            water_ids.add(site["water"]["id"])
        clubs.append(club)
        by_id[site_id] = club
        added += 1
    return added


HAND_CHECKED = ROOT / "data" / "catalogs" / "hand-checked.json"


def apply_hand_checked(country: str, waters: list[dict], clubs: list[dict]) -> int:
    """Puts in the addresses and launch points the owner checked by hand on
    the satellite view (hand-checked.json) and drops the entries listed under
    "remove" (associations, clubs of other sports), then waters no club is
    left on. "sameAs" copies another club's checked values; an entry may also
    give the point's "precision" text and "verified" (checked on the spot by
    the owner, e.g. Breisach and Offenbach-Bürgel). The water stays
    as water-fixes.json and extra-sites.json have it. Returns how many clubs
    changed or went."""
    data = json.loads(HAND_CHECKED.read_text(encoding="utf-8")) if HAND_CHECKED.exists() else {}
    checked, remove = data.get(country, {}), set(data.get("remove", []))
    before = len(clubs)
    clubs[:] = [c for c in clubs if c["id"] not in remove]
    changed = before - len(clubs)
    by_id = {c["id"]: c for c in clubs}
    for club_id, entry in checked.items():
        club = by_id.get(club_id)
        if club is None:
            continue
        if "sameAs" in entry:
            other = by_id.get(entry["sameAs"])
            if other is None:
                continue
            club["address"] = other["address"]
            club["launchPoint"] = dict(other["launchPoint"])
        else:
            if "address" in entry:
                club["address"] = entry["address"]
            lat, lon = entry["launchPoint"]
            club["launchPoint"] = {"lat": round(lat, 5), "lon": round(lon, 5),
                                   "precision": entry.get("precision", f"launch point checked by hand on the satellite view ({entry['checked']})"),
                                   "verified": entry.get("verified", False)}
        changed += 1
    used = {c["lakeId"] for c in clubs}
    waters[:] = [w for w in waters if w["id"] in used]
    return changed


def keep_earlier_fixes(path: Path, waters: list[dict], clubs: list[dict]) -> int:
    """Keeps what later steps put into the catalog before this import: launch
    points moved onto the shore (snap_launch_points.py, fix_unknown_waters.py
    --snap: "shore of ..."), and a club's known water where the import now
    finds only "Water near <town>". Without this, the 2026-11-04 import put 50
    Austrian and Swiss clubs back at their geocoded addresses, up to 1.4 km
    inland. Returns how many clubs kept something."""
    if not path.exists():
        return 0
    earlier = json.loads(path.read_text(encoding="utf-8"))
    old_clubs = {c["id"]: c for c in earlier.get("clubs", [])}
    old_waters = {w["id"]: w for w in earlier.get("lakes", [])}
    have = {w["id"] for w in waters}
    kept = 0
    for club in clubs:
        old = old_clubs.get(club["id"])
        if old is None:
            continue
        old_point = old.get("launchPoint", {})
        if club["lakeId"] == old["lakeId"] and (old_point.get("verified") or "(checked by hand)" in old_point.get("precision", "")):
            # Checked by the owner on the spot (e.g. Breisach's slip, #200;
            # WSV Offenbach-Bürgel, #244) or put on its water by hand (the
            # Alster clubs, #279): never replaced by a freshly computed point.
            club["launchPoint"] = dict(old["launchPoint"])
            kept += 1
        elif club["lakeId"].startswith("near-") and not old["lakeId"].startswith("near-"):
            club["lakeId"] = old["lakeId"]
            club["launchPoint"] = dict(old["launchPoint"])
            if old["lakeId"] not in have and old["lakeId"] in old_waters:
                waters.append(dict(old_waters[old["lakeId"]]))
                have.add(old["lakeId"])
            kept += 1
        elif club["lakeId"] == old["lakeId"] and old["launchPoint"].get("precision", "").startswith("shore of"):
            club["launchPoint"] = dict(old["launchPoint"])
            kept += 1
    used = {c["lakeId"] for c in clubs}
    waters[:] = [w for w in waters if not w["id"].startswith("near-") or w["id"] in used]
    if kept:
        print(f"kept {kept} earlier shore points or waters in {path.name}")
    return kept


def write_catalog(name: str, source: str, waters: list[dict], clubs: list[dict]) -> Path:
    """Saves data/catalogs/<name>.json, e.g. name "at-oerv"."""
    CATALOGS.mkdir(exist_ok=True)
    apply_extra_sites(name.split("-")[0], waters, clubs)
    apply_water_fixes(name.split("-")[0], waters, clubs)
    path = CATALOGS / f"{name}.json"
    keep_earlier_fixes(path, waters, clubs)
    apply_hand_checked(name.split("-")[0], waters, clubs)
    catalog = {
        "version": 1,
        "updated": date.today().isoformat(),
        "source": source,
        "lakes": sorted(waters, key=lambda l: l["name"]),
        "clubs": sorted(clubs, key=lambda c: c["name"]),
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lakes = sum(1 for w in waters if "osm" in w)
    print(f"wrote {path} with {len(clubs)} clubs: {lakes} lakes, "
          f"{sum(1 for c in clubs if '-river-' in '-' + c['lakeId'])} on rivers, "
          f"{sum(1 for c in clubs if '-near-' in '-' + c['lakeId'])} on unidentified water")
    return path


def split_address(address: str, digits: int) -> tuple[str, str, str] | None:
    """(street, postcode, town) from "Street 1, 1220 Wien" with `digits`-digit postcodes."""
    m = re.match(rf"^(?:(.*?),\s*)?(?:[A-Z]{{1,2}}-)?(\d{{{digits}}})\s+(.+)$", address.strip())
    if not m:
        return None
    street, plz, town = m.groups()
    return (street or "").strip(), plz, town.strip()
