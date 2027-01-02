"""Write the city list and the world map for the location of a project.

With these two files, the app finds a city by its name and shows a map without
the internet. They are cities.json and world_outline.json in
src/urbansolarcarver/location_data. location_data.py in local_web_service reads
them and describes their format.

Run the script only to renew the data. It downloads nothing. It needs a folder
with two files of Natural Earth, which are in the public domain:

    ne_10m_populated_places.geojson
    ne_50m_admin_0_countries.geojson

They are at github.com/nvkelso/natural-earth-vector, in the folder geojson.

    .venv/Scripts/python.exe tools/write_location_data.py <folder>

Notes
-----
The time zone of a city is given in hours from UTC, in standard time. About one
place in six has no time zone in the source. It is then taken from other places
of the country:

1. If all places with a time zone have the same one, it is used.
2. Otherwise the three nearest places with a time zone are compared. If they
   have the same one and the nearest is at most 300 km away, it is used.

If neither applies, the place is left out. A missing city is better than one
with a wrong time zone, which the user would not notice.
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

# Kinds of places that are not towns. They are left out of the list.
CLASSES_LEFT_OUT = {"Scientific station", "Meteorological Station", "Historic place"}
# Largest distance to the nearest of the three places from which a time zone is
# taken. The other two can be farther away.
NEIGHBOUR_LIMIT_KM = 300.0
# Largest distance of a left-out point from the straight line through the kept
# points before and after it. In north-south direction, it is about 2 km.
OUTLINE_TOLERANCE_DEG = 0.02
# Smallest size of a closed line, such as the coast of an island. The size is
# the diagonal of the rectangle around it, in degrees.
SMALLEST_RING_DEG = 0.08
EARTH_RADIUS_KM = 6371.0


def standard_time_hours(zone_name: str) -> float:
    """Return the hours from UTC of a time zone in standard time.

    Parameters
    ----------
    zone_name : str
        Name in the IANA database, such as "Europe/Athens".

    Notes
    -----
    Daylight saving time moves the clock forward. Standard time is therefore the
    smaller of the differences on 1 January and 1 July, in both hemispheres. The
    function `dst` of zoneinfo is not used, because it treats the winter time of
    Ireland as a negative daylight saving time.
    """
    zone = ZoneInfo(zone_name)
    offsets = [datetime(2026, month, 1, 12, tzinfo=zone).utcoffset().total_seconds() / 3600.0 for month in (1, 7)]
    return min(offsets)


def distance_km(latitude_a, longitude_a, latitude_b, longitude_b) -> float:
    """Return the distance between two points along the surface of the Earth.

    Latitudes and longitudes are in degrees.

    Notes
    -----
    This is the haversine formula for a sphere of radius R:

        h = sin(dphi / 2)^2
            + cos(phi_a) * cos(phi_b) * sin(dlambda / 2)^2
        distance = 2 * R * asin(sqrt(h))

    Here phi is the latitude, and dphi and dlambda are the differences in
    latitude and longitude.
    """
    phi_a, phi_b = math.radians(latitude_a), math.radians(latitude_b)
    half_dphi = (phi_b - phi_a) / 2.0
    half_dlambda = math.radians(longitude_b - longitude_a) / 2.0
    h = math.sin(half_dphi) ** 2 + math.cos(phi_a) * math.cos(phi_b) * math.sin(half_dlambda) ** 2
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def other_names(properties: dict) -> list[str]:
    """Return the other names by which a place can be found.

    Parameters
    ----------
    properties : dict
        Properties of the place in the file of Natural Earth.
    """
    name = properties["NAME"]
    # Some names in the source have damaged letters. The field MEGANAME is
    # therefore not read: it has "Athnnai" for Athens. In NAMEALT, damaged names
    # are cut short, such as "S" for São Paulo. Names of fewer than 3 letters in
    # this field are therefore left out.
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
    """Return the cities and how each of them got its time zone.

    Returns
    -------
    rows : list of list
        Entries of cities.json, with the largest city first.
    counts : dict of str to int
        Number of places by source of the time zone.

    Raises
    ------
    SystemExit
        If a time zone is not a whole number of quarter hours.
    """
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
            "latitude": latitude, "longitude": longitude, "population": max(0, int(properties.get("POP_MAX") or 0)),  # -99 means unknown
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
    """Return a line with fewer points, by the Douglas-Peucker algorithm.

    Parameters
    ----------
    ring : list of [longitude, latitude]
        Points of the line. The first and the last are always kept.
    tolerance : float
        Largest distance of a point that is left out, in degrees.

    Notes
    -----
    The algorithm joins the first and the last point by a straight line. If the
    point farthest from it is at most `tolerance` away, all points between the
    two ends are left out. Otherwise this point is kept, and both parts are
    treated in the same way. In a closed line, the two ends are the same point.
    The distance to that point is then used.
    """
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
    """Return the closed lines of world_outline.json.

    Each is a list of longitude, latitude, longitude, latitude and so on.
    """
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
    """Write data to a JSON file with one city or closed line per line of text.

    git then shows which cities have changed.
    """
    lines = []
    for key, value in data.items():
        if isinstance(value, list):
            rows = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in value)
            lines.append(f"{json.dumps(key)}:[\n{rows}\n]")
        else:
            lines.append(f"{json.dumps(key)}:{json.dumps(value, ensure_ascii=False)}")
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")


def main() -> None:
    """Write the two files and print how many cities and points they have."""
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
