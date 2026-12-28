"""Made-up aeronautical data in the structure of an openAIP export, around the flights of ``conftest.write_csv``."""

import json
from pathlib import Path


def box(west, south, east, north):
    return [[[west, south], [east, south], [east, north], [west, north], [west, south]]]


def airspace(id, name, kind, icao_class, lower, upper, shape):
    """``kind``, ``icao_class``, units and references are the numbers of openAIP. A limit is (value, unit, reference)."""
    names = ("value", "unit", "referenceDatum")
    properties = {
        **{"_id": id, "name": name, "type": kind, "icaoClass": icao_class, "activity": 0, "country": "DE"},
        "onDemand": False,
        "onRequest": False,
        "byNotam": False,
        "lowerLimit": dict(zip(names, lower, strict=True)),
        "upperLimit": dict(zip(names, upper, strict=True)),
    }
    return {
        "type": "Feature",
        "properties": properties,
        "geometry": {"type": "Polygon", "coordinates": shape},
    }


GROUND = (0, 1, 0)
#: Flight 0 at 10.0 E is 1,000 m high, flight 1 at 10.1 E 1,500 m, flight 2 2,000 m and flight 3 2,500 m.
CTR = airspace("ctr", "TEST CTR", 4, 3, GROUND, (4000, 1, 1), box(9.95, 53.1, 10.15, 53.2))
#: 1,219 to 2,134 m, with a hole around flight 1.
TMA = airspace(
    *("tma", "TEST TMA", 7, 2, (4000, 1, 1), (70, 6, 2)),
    [*box(9.9, 53.1, 10.5, 53.2), *box(10.05, 53.11, 10.15, 53.19)],
)


def write(file: Path, *features) -> Path:
    file.write_text(json.dumps({"type": "FeatureCollection", "features": list(features)}))
    return file
