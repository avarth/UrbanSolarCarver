"""Write the city list and the world outline the app's Location section uses, from Natural Earth data.

The app finds a city by name and shows a world map to point at, with no network and no geocoding. Both read two
files kept in the package, which this script writes:

    src/urbansolarcarver/location_data/cities.json
    src/urbansolarcarver/location_data/world_outline.json

Run it only to renew the data. It needs two files of Natural Earth (public domain, naturalearthdata.com), as GeoJSON from
https://github.com/nvkelso/natural-earth-vector/tree/master/geojson, in one folder:

    ne_10m_populated_places.geojson
    ne_50m_admin_0_countries.geojson

    .venv/Scripts/python.exe tools/write_location_data.py <folder with the two files>

The script downloads nothing. The formats it writes are described in
``urbansolarcarver/local_web_service/location_data.py``, which reads them.

A city's time zone is written as hours from UTC in standard time, worked out here from the place's IANA zone
(``zoneinfo``), so the app needs no time zone database. Natural Earth gives no zone for about one place in six. Such a
place gets the standard time of its country when every place of the country with a zone has the same one, or that of
its three nearest places with a zone in the country when they agree and the nearest is within 300 km. A place that
gets none is left out: a wrong time zone filled in without a word is worse than a missing city.
"""

import json
import math
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPOSITORY = Path(__file__).resolve().parent.parent
DATA_FOLDER = REPOSITORY / "src" / "urbansolarcarver" / "location_data"

# Places that are not towns: left out of the list.
CLASSES_LEFT_OUT = {"Scientific station", "Meteorological Station", "Historic place"}
# A place without a zone takes its neighbours' when the nearest of them is no farther than this.
NEIGHBOUR_LIMIT_KM = 300.0
# The outline is simplified so that no point of it moves by more than this (degrees; about 2 km).
OUTLINE_TOLERANCE_DEG = 0.02
# A ring (an island, mostly) smaller than this across is left out (degrees).
SMALLEST_RING_DEG = 0.08
EARTH_RADIUS_KM = 6371.0


def standard_time_hours(zone_name: str) -> float:
    """The zone's offset from UTC in standard time: the smaller of its offsets on 1 January and 1 July.

    Daylight saving moves the clock forward, so the smaller of the two is standard time in both hemispheres. The
    ``dst()`` of ``zoneinfo`` is not used: Ireland's winter time is written there as a negative daylight saving.
    """
    zone = ZoneInfo(zone_name)
    offsets = [datetime(2026, month, 1, 12, tzinfo=zone).utcoffset().total_seconds() / 3600.0 for month in (1, 7)]
    return min(offsets)


def distance_km(latitude_a, longitude_a, latitude_b, longitude_b) -> float:
    """Great-circle distance between two points given in degrees."""
    phi_a, phi_b = math.radians(latitude_a), math.radians(latitude_b)
    half_dphi = (phi_b - phi_a) / 2.0
    half_dlambda = math.radians(longitude_b - longitude_a) / 2.0
    h = math.sin(half_dphi) ** 2 + math.cos(phi_a) * math.cos(phi_b) * math.sin(half_dlambda) ** 2
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def other_names(properties: dict) -> list[str]:
    """The names a place is also searched by: its ASCII, English and alternative names, without repeats of its name."""
    name = properties["NAME"]
    # MEGANAME is not read: its accented letters are damaged in the source ("Athnnai"). A piece of NAMEALT cut short by the
    # same damage ("S" for São Paulo) is dropped by its length.
    candidates = [properties.get("NAMEASCII"), properties.get("NAME_EN")]
    candidates += [piece for piece in (properties.get("NAMEALT") or "").split("|") if len(piece.strip()) >= 3]
    seen = {name.casefold()}
    names = []
    for candidate in candidates:
        candidate = (candidate or "").strip()
        if candidate and candidate.casefold() not in seen:
            seen.add(candidate.casefold())
            names.append(candidate)
    return names


def cities_from(places_file: Path) -> tuple[list[list], dict]:
    """The rows of cities.json, largest city first, and the counts of how each place got its time zone."""
    features = json.loads(places_file.read_text(encoding="utf-8"))["features"]
    places = []
    for feature in features:
        properties = feature["properties"]
        if properties.get("FEATURECLA") in CLASSES_LEFT_OUT:
            continue
        longitude, latitude = feature["geometry"]["coordinates"][:2]
        zone_name = properties.get("TIMEZONE")
        places.append({
            "name": properties["NAME"], "country": properties.get("ADM0NAME") or "", "country_code": properties.get("ADM0_A3"),
            "latitude": latitude, "longitude": longitude, "population": max(0, int(properties.get("POP_MAX") or 0)),      # -99 in the source: not known
            "other_names": other_names(properties),
            "time_zone": standard_time_hours(zone_name) if zone_name else None,
        })

    with_zone_by_country = defaultdict(list)
    for place in places:
        if place["time_zone"] is not None:
            with_zone_by_country[place["country_code"]].append(place)

    counts = {"own zone": 0, "country's only zone": 0, "neighbours' zone": 0, "left out": 0}
    kept = []
    for place in places:
        if place["time_zone"] is not None:
            counts["own zone"] += 1
            kept.append(place)
            continue
        with_zone = with_zone_by_country.get(place["country_code"], [])
        zones_of_country = {other["time_zone"] for other in with_zone}
        if len(zones_of_country) == 1:
            place["time_zone"] = zones_of_country.pop()
            counts["country's only zone"] += 1
            kept.append(place)
            continue
        nearest = sorted(with_zone, key=lambda other: distance_km(place["latitude"], place["longitude"],
                                                                  other["latitude"], other["longitude"]))[:3]
        if nearest:
            nearest_km = distance_km(place["latitude"], place["longitude"], nearest[0]["latitude"], nearest[0]["longitude"])
            if nearest_km <= NEIGHBOUR_LIMIT_KM and len({other["time_zone"] for other in nearest}) == 1:
                place["time_zone"] = nearest[0]["time_zone"]
                counts["neighbours' zone"] += 1
                kept.append(place)
                continue
        counts["left out"] += 1

    for place in kept:
        if abs(place["time_zone"] * 4 - round(place["time_zone"] * 4)) > 1e-9:
            raise SystemExit(f"{place['name']}: a time zone of {place['time_zone']} h is not a whole number of quarter hours.")
    kept.sort(key=lambda place: (-place["population"], place["name"], place["country"]))
    rows = [[place["name"], place["country"], round(place["latitude"], 2), round(place["longitude"], 2), place["time_zone"],
             place["population"], place["other_names"]] for place in kept]
    return rows, counts


def simplified(ring: list[list[float]], tolerance: float) -> list[list[float]]:
    """*ring* with the points left out that lie within *tolerance* of the line through their kept neighbours (Douglas-Peucker)."""
    if len(ring) < 3:
        return ring
    keep = [False] * len(ring)
    keep[0] = keep[-1] = True
    spans = [(0, len(ring) - 1)]
    while spans:
        first, last = spans.pop()
        (x1, y1), (x2, y2) = ring[first][:2], ring[last][:2]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        farthest, farthest_distance = -1, 0.0
        for index in range(first + 1, last):
            x, y = ring[index][:2]
            distance = math.hypot(x - x1, y - y1) if length == 0.0 else abs(dy * (x - x1) - dx * (y - y1)) / length
            if distance > farthest_distance:
                farthest, farthest_distance = index, distance
        if farthest_distance > tolerance:
            keep[farthest] = True
            spans.append((first, farthest))
            spans.append((farthest, last))
    return [point for point, kept in zip(ring, keep) if kept]


def outline_from(countries_file: Path) -> list[list[float]]:
    """The rings of world_outline.json: each a flat list of longitude, latitude, longitude, latitude, ..."""
    features = json.loads(countries_file.read_text(encoding="utf-8"))["features"]
    rings = []
    for feature in features:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            for ring in polygon:
                longitudes = [point[0] for point in ring]
                latitudes = [point[1] for point in ring]
                if math.hypot(max(longitudes) - min(longitudes), max(latitudes) - min(latitudes)) < SMALLEST_RING_DEG:
                    continue
                kept = simplified(ring, OUTLINE_TOLERANCE_DEG)
                if len(kept) < 4:
                    continue
                flat = []
                for point in kept:
                    flat += [round(point[0], 2), round(point[1], 2)]
                rings.append(flat)
    return rings


def write_json(path: Path, data) -> None:
    """Write *data* compactly, one city or one ring a line, so a renewal shows in a diff as changed lines."""
    lines = []
    for key, value in data.items():
        if isinstance(value, list):
            rows = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in value)
            lines.append(f"{json.dumps(key)}:[\n{rows}\n]")
        else:
            lines.append(f"{json.dumps(key)}:{json.dumps(value, ensure_ascii=False)}")
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    folder = Path(sys.argv[1])
    source = "Natural Earth (naturalearthdata.com), public domain"
    rows, counts = cities_from(folder / "ne_10m_populated_places.geojson")
    DATA_FOLDER.mkdir(parents=True, exist_ok=True)
    write_json(DATA_FOLDER / "cities.json", {
        "source": f"{source}: populated places, 1:10m",
        "columns": ["name", "country", "latitude", "longitude", "time_zone", "population", "other_names"],
        "cities": rows,
    })
    rings = outline_from(folder / "ne_50m_admin_0_countries.geojson")
    write_json(DATA_FOLDER / "world_outline.json", {
        "source": f"{source}: countries, 1:50m, simplified to {OUTLINE_TOLERANCE_DEG} degrees",
        "rings": rings,
    })
    print(f"{len(rows)} cities: {counts}")
    print(f"{len(rings)} rings, {sum(len(ring) for ring in rings) // 2} points")
    for name in ("cities.json", "world_outline.json"):
        print(f"{name}: {(DATA_FOLDER / name).stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
