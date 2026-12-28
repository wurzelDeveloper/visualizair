"""Made-up files in the form of openAIP. No line of them comes from a real one."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: A week as openAIP fills it in if nobody has entered hours.
NO_HOURS = [
    {
        "dayOfWeek": day,
        "startTime": "00:00",
        "endTime": "00:00",
        "byNotam": False,
        "sunrise": False,
        "sunset": False,
        "publicHolidaysExcluded": False,
    }
    for day in range(7)
]


def limit(value: float, unit: int = 1, reference: int = 1) -> dict[str, Any]:
    """Feet above sea level, unless told otherwise. unit 0 m, 1 ft, 6 FL; reference 0 GND, 1 MSL, 2 STD."""
    return {"value": value, "unit": unit, "referenceDatum": reference}


GROUND = limit(0, 1, 0)


def square(west: float, south: float, size: float = 0.5) -> list[list[float]]:
    east, north = west + size, south + size
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def airspace(id: str = "a1", rings: list | None = None, **changes: Any) -> dict[str, Any]:
    properties = {
        "_id": id,
        "createdBy": "somebody",
        "createdAt": "2026-01-01T00:00:00.000Z",
        "updatedBy": "somebody",
        "updatedAt": "2026-01-01T00:00:00.000Z",
        "name": f"TEST {id.upper()}",
        "dataIngestion": True,
        "type": 4,
        "icaoClass": 3,
        "activity": 0,
        "onDemand": False,
        "onRequest": False,
        "byNotam": False,
        "specialAgreement": False,
        "requestCompliance": False,
        "country": "DE",
        "lowerLimit": GROUND,
        "upperLimit": limit(2500),
        "hoursOfOperation": {"operatingHours": NO_HOURS},
        "deletable": True,
    }
    geometry = {"type": "Polygon", "coordinates": rings or [square(9, 53)]}
    return {"type": "Feature", "properties": {**properties, **changes}, "geometry": geometry}


def navaid(id: str = "n1", longitude: float = 9.5, latitude: float = 53.5, **changes: Any) -> dict[str, Any]:
    properties = {
        "_id": id,
        "name": "TESTDORF",
        "identifier": "TDF",
        "type": 4,
        "country": "DE",
        "frequency": {"value": "113.600", "unit": 2},
        "channel": "83X",
        "elevation": limit(20, 0, 1),
    }
    geometry = {"type": "Point", "coordinates": [longitude, latitude]}
    return {"type": "Feature", "properties": {**properties, **changes}, "geometry": geometry}


def reporting_point(id: str = "p1", **changes: Any) -> dict[str, Any]:
    properties = {"_id": id, "name": "NOVEMBER", "compulsory": True, "country": "DE", "airports": []}
    geometry = {"type": "Point", "coordinates": [9.6, 53.6]}
    return {"type": "Feature", "properties": {**properties, **changes}, "geometry": geometry}


def write(folder: Path, name: str, *features: Any, **more: Any) -> Path:
    file = folder / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"type": "FeatureCollection", "features": features, **more}), encoding="utf-8")
    return file
