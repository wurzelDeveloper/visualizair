"""Build the bundled background map from Natural Earth and Noto Sans.

    python scripts/build_basemap.py SOURCES

SOURCES is a folder for the downloaded originals, about 150 MB. Files that are there already are used as they are. The
result replaces src/visualizair_server/basemap and belongs into the repository. Needs only Python itself.

Natural Earth is drawn for maps of 1:10 million. Its lines are good to a few hundred metres, so the map gives
orientation up to about zoom 10 and is only a rough hint beyond that: no streets, no airports, coarse coasts.
"""

from __future__ import annotations

import gzip
import json
import math
import shutil
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

NATURAL_EARTH = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"  # public domain
)
GLYPHS = "https://demotiles.maplibre.org/font/"  # Noto Sans, SIL Open Font License 1.1
FONT = "Noto Sans Regular"
#: Latin, Greek, Cyrillic, Vietnamese, punctuation. MapLibre asks for blocks of 256 characters.
RANGES = (0, 256, 512, 768, 1024, 1280, 7680, 8192)
TARGET = Path(__file__).parents[1] / "src" / "visualizair_server" / "basemap"

#: How far a simplified line may be from the original, in degrees of latitude: 0.001 is 111 m, or 2 pixels at zoom 10.
FINE, COARSE = 0.003, 0.006
#: Lines are joined within squares of this size, in degrees. Larger features would make cutting them into tiles slow.
CELL = 2
#: Digits after the decimal point; the last one stands for 111 m. The originals are not more exact than that.
DIGITS = 3
#: Smaller islands, lakes and towns are left out, in km².
MIN_LAND, MIN_LAKE, MIN_URBAN = 0.5, 1.0, 8.0


def everything(_: dict) -> dict:
    return {}


def border(properties: dict) -> dict | None:
    # Lines on the sea and limits of leases are not what one expects to see on a map.
    kind = properties["FEATURECLA"]
    return None if kind.startswith(("Overlay", "Lease")) else {}


def region(properties: dict) -> dict | None:
    kind = properties["FEATURECLA"]
    return {} if kind in ("Admin-1 boundary", "Admin-1 region boundary") else None


def road(properties: dict) -> dict | None:
    kind, rank = properties["type"], properties["scalerank"]
    minor = (
        kind == "Unknown" and rank >= 8
    )  # a third of all points, hardly any of them in Europe or North America
    return None if minor or kind.startswith(("Ferry", "Track")) else {"scalerank": rank}


def rank(properties: dict) -> dict | None:
    return {"scalerank": properties["scalerank"]}


def place(properties: dict) -> dict | None:
    return {"name": properties["name"], "scalerank": properties["scalerank"]}


#: Name in the page -> source, which features and properties to keep, tolerance, smallest area of a polygon.
LAYERS: dict[str, tuple[tuple[str, ...], Callable[[dict], dict | None], float, float]] = {
    "countries": (("ne_10m_land", "ne_10m_minor_islands"), everything, FINE, MIN_LAND),
    "lakes": (("ne_10m_lakes",), rank, FINE, MIN_LAKE),
    "urban": (("ne_10m_urban_areas",), everything, COARSE, MIN_URBAN),
    "rivers": (("ne_10m_rivers_lake_centerlines",), rank, FINE, 0),
    "admin1": (("ne_10m_admin_1_states_provinces_lines",), region, COARSE, 0),
    "roads": (("ne_10m_roads",), road, FINE, 0),
    "borders": (("ne_10m_admin_0_boundary_lines_land",), border, FINE, 0),
    "places": (("ne_10m_populated_places_simple",), place, 0, 0),
}


def main(sources: Path) -> None:
    new = TARGET.with_name("basemap.new")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    for name, (files, keep, tolerance, smallest) in LAYERS.items():
        features = []
        for file in files:
            path = download(NATURAL_EARTH + f"{file}.geojson", sources / f"{file}.geojson")
            for feature in json.loads(path.read_bytes())["features"]:
                properties = keep(feature["properties"])
                geometry = feature["geometry"]
                if properties is None or not geometry or not geometry["coordinates"]:
                    continue
                for part in simplified(geometry, tolerance, smallest):
                    features.append({"type": "Feature", "properties": properties, "geometry": part})
        features = joined(features)
        text = json.dumps(
            {"type": "FeatureCollection", "features": features}, separators=(",", ":"), ensure_ascii=False
        )
        write(new / f"{name}.geojson.gz", text.encode(), f"{len(features):6} features")
    for start in RANGES:
        block = f"{start}-{start + 255}.pbf"
        path = download(GLYPHS + urllib.parse.quote(f"{FONT}/{block}"), sources / "glyphs" / FONT / block)
        write(new / "glyphs" / FONT / f"{block}.gz", path.read_bytes(), "")
    for kept in ("LICENCES.md", "glyphs/OFL.txt"):
        shutil.copy(TARGET / kept, new / kept)
    shutil.rmtree(TARGET)
    new.rename(TARGET)
    print(f"together {sum(file.stat().st_size for file in TARGET.rglob('*.gz')) / 1e6:.2f} MB")


def download(address: str, target: Path) -> Path:
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        with urllib.request.urlopen(address, timeout=60) as answer, part.open("wb") as file:
            shutil.copyfileobj(answer, file)
        part.rename(target)
    return target


def write(file: Path, content: bytes, note: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    packed = gzip.compress(content, 9, mtime=0)  # without the time, the same input gives the same file
    file.write_bytes(packed)
    print(f"{file.name:22} {note:16} {len(content) / 1e6:6.2f} MB, compressed {len(packed) / 1e6:5.2f} MB")


# --- Geometry ---------------------------------------------------------------------------------------------------


def simplified(geometry: dict, tolerance: float, smallest: float) -> Iterator[dict]:
    """The same shape with fewer points. Parts of a polygon become features of their own, which draw faster."""
    kind, coordinates = geometry["type"], geometry["coordinates"]
    if kind == "Point":
        yield {"type": kind, "coordinates": [round(value, DIGITS) for value in coordinates[:2]]}
        return
    parts = coordinates if kind.startswith("Multi") else [coordinates]
    if kind.endswith("LineString"):
        lines = [line for part in parts if len(line := rounded(thin(part, tolerance))) > 1]
        if lines:
            yield {"type": "MultiLineString", "coordinates": lines}
        return
    for part in parts:
        rings = [
            ring
            for original in part
            if area_km2(original) >= smallest and len(ring := rounded(thin_ring(original, tolerance))) > 3
        ]
        # The first ring is the outline, the others are holes in it.
        if rings and area_km2(part[0]) >= smallest:
            yield {"type": "Polygon", "coordinates": rings}


def joined(features: list[dict]) -> list[dict]:
    """Lines with the same properties in the same part of the world as one feature, which saves a lot of text."""
    result, lines = [], {}
    for feature in features:
        if feature["geometry"]["type"] != "MultiLineString":
            result.append(feature)
            continue
        x, y = feature["geometry"]["coordinates"][0][0]
        key = (x // CELL, y // CELL, *feature["properties"].values())
        if key in lines:
            lines[key]["geometry"]["coordinates"] += feature["geometry"]["coordinates"]
        else:
            lines[key] = feature
            result.append(feature)
    return result


def thin_ring(ring: list[list[float]], tolerance: float) -> list[list[float]]:
    """A ring ends where it begins, so it is cut into two lines at the point farthest from there."""
    x0, y0 = ring[0][:2]
    middle = max(range(len(ring)), key=lambda i: (ring[i][0] - x0) ** 2 + (ring[i][1] - y0) ** 2)
    return thin(ring[: middle + 1], tolerance)[:-1] + thin(ring[middle:], tolerance)


def thin(line: list[list[float]], tolerance: float) -> list[list[float]]:
    """Douglas-Peucker: keep the point farthest from the straight connection as long as it is too far away."""
    if len(line) < 3:
        return line
    if line[0][1] < -60:  # Antarctica would be a tenth of all coasts
        tolerance *= 5
    squeeze = math.cos(math.radians(line[0][1]))  # a degree of longitude is shorter
    points = [(point[0] * squeeze, point[1]) for point in line]
    keep = {0, len(points) - 1}
    ranges = [(0, len(points) - 1)]
    while ranges:
        first, last = ranges.pop()
        (ax, ay), (bx, by) = points[first], points[last]
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        farthest, distance = first, tolerance**2
        for i in range(first + 1, last):
            px, py = points[i][0] - ax, points[i][1] - ay
            t = min(1, max(0, (px * dx + py * dy) / length)) if length else 0
            found = (px - t * dx) ** 2 + (py - t * dy) ** 2
            if found > distance:
                farthest, distance = i, found
        if farthest != first:
            keep.add(farthest)
            ranges += [(first, farthest), (farthest, last)]
    return [line[i] for i in sorted(keep)]


def rounded(line: list[list[float]]) -> list[list[float]]:
    result: list[list[float]] = []
    for point in line:
        position = [round(point[0], DIGITS), round(point[1], DIGITS)]
        if not result or result[-1] != position:
            result.append(position)
    return result


def area_km2(ring: list[list[float]]) -> float:
    squeeze = math.cos(math.radians(ring[0][1]))
    doubled = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:], strict=False))
    return abs(doubled) / 2 * squeeze * 111.2**2


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
