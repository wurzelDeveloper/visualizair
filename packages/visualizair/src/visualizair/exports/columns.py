"""The columns of the exported files: which there are, their units, and what they mean."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from ..dataset import FLIGHT_COLUMNS
from ..sql import ident

#: How many positions of a flight are in the export. Fewer than it has if the filters cut something off.
EXPORTED = "n_points_exported"

_TIME = "time, UTC"
_DEGREES = "degrees"
_EDGES = (
    "ground: on the ground; air: in flight, where reception begins or ends; area_edge, time_edge, altitude_limit:"
    " at the edge of the recording"
)
_LEVEL = "stored positions of the whole flight, at the detail"
#: Name -> unit and meaning. An empty unit: the column has none.
_BOTH = {
    "flight_id": ("", "number of the flight, the same in all files of this export"),
    "track_key": ("", "tells the aircraft apart: the ICAO address, or what was chosen at the import"),
    "icao24": (
        "",
        "ICAO address of the aircraft, hexadecimal; with ~ in front it is another kind of address",
    ),
    "registration": ("", "registration of the aircraft"),
    "typecode": ("", "type of the aircraft, such as A320"),
    "origin": ("", "airport of departure, if the source says so"),
    "destination": ("", "airport of arrival, if the source says so"),
}
FLIGHTS = {
    **_BOTH,
    "callsign": ("", "the most frequent callsign of the flight"),
    "callsigns": ("", "number of different callsigns"),
    "start": (_TIME, "first position"),
    "end": (_TIME, "last position"),
    "duration_s": ("seconds", "from start to end"),
    "n_points_raw": ("", f"{_LEVEL} raw"),
    "n_points_5s": ("", f"{_LEVEL} 5s"),
    "n_points_30s": ("", f"{_LEVEL} 30s"),
    "west": (
        _DEGREES,
        "western edge of the box around the flight; more than east if it crosses the 180th meridian",
    ),
    "south": (_DEGREES, "southern edge of this box"),
    "east": (_DEGREES, "eastern edge of this box"),
    "north": (_DEGREES, "northern edge of this box"),
    "altitude_min_m": ("metres", "lowest pressure altitude"),
    "altitude_max_m": ("metres", "highest pressure altitude"),
    "distance_km": ("kilometres", "length of the track"),
    "kind": ("", "flight; ground: never airborne; vehicle"),
    "start_reason": ("", f"how the track begins. {_EDGES}"),
    "end_reason": ("", "how the track ends, in the same words"),
    "source_flight": ("", "key of the flight in the source"),
    "split_by": (
        "",
        "why the track of the aircraft was cut before this flight: start: it is the first; gap, max_gap: a long"
        " pause; stop: it landed, and stayed on the ground; source_flight, source_break: the source says so",
    ),
    EXPORTED: ("", "positions of the flight that are in this export"),
}
POINTS = {
    **_BOTH,
    "callsign": ("", "callsign at this moment; at the details 5s and 30s that of the flight"),
    "timestamp": (_TIME, "when the position was received"),
    "latitude": (_DEGREES, "WGS 84"),
    "longitude": (_DEGREES, "WGS 84"),
    "altitude_m": ("metres", "pressure altitude (1013.25 hPa), not corrected for the weather"),
    "geoaltitude_m": ("metres", "height above the ellipsoid, from satellites"),
    "groundspeed_ms": ("metres per second", "speed over ground"),
    "vertical_rate_ms": ("metres per second", "climb; negative: descent"),
    "track": (_DEGREES, "direction of movement, clockwise from true north"),
    "on_ground": ("", "true: on the ground"),
    "squawk": ("", "transponder code, four digits from 0 to 7"),
    "position_age_s": ("seconds", "how old the position was when the source wrote it"),
    "gap_before": (
        "",
        "true: do not draw a line to the position before. Reception was lost, or the filters left something out",
    ),
    "dt_s": ("seconds", "time for which this position stands, until the next one of the recording"),
    "plausible": ("", "false: no aircraft can have been there. Do not draw or count this position"),
    "altitude_plausible": (
        "",
        "false: the altitude was impossible. It is left out, unless the export was asked to keep it",
    ),
}
#: The names and units of the Python library "traffic".
TRAFFIC = {
    "timestamp": (_TIME, "when the position was received"),
    "icao24": ("", "ICAO address of the aircraft, or its key if there is none"),
    "callsign": ("", POINTS["callsign"][1]),
    "flight_id": ("", "number of the flight, as text"),
    "latitude": (_DEGREES, "WGS 84"),
    "longitude": (_DEGREES, "WGS 84"),
    "altitude": ("feet", POINTS["altitude_m"][1]),
    "geoaltitude": ("feet", POINTS["geoaltitude_m"][1]),
    "groundspeed": ("knots", POINTS["groundspeed_ms"][1]),
    "vertical_rate": ("feet per minute", POINTS["vertical_rate_ms"][1]),
    "track": POINTS["track"],
    "onground": POINTS["on_ground"],
    "squawk": POINTS["squawk"],
    "registration": _BOTH["registration"],
    "typecode": _BOTH["typecode"],
    "origin": _BOTH["origin"],
    "destination": _BOTH["destination"],
}
_OF_THE_SOURCE = ("not known", "column of the source")

#: Columns that only the full detail has.
_ONLY_RAW = ("squawk", "position_age_s", "altitude_plausible")


@dataclass(frozen=True)
class Extras:
    """Further columns of the source, by name: those that describe a flight, and those of single positions.

    ``labels``: name in the file -> name in the table of the flights. They are first, so a column of the source gives way."""

    flights: tuple[str, ...]
    points: tuple[str, ...]
    labels: Mapping[str, str] = field(default_factory=dict)


def flight_columns(extras: Extras) -> dict[str, str]:
    """Name in the file -> SQL, for a query with the flights as ``f`` and the numbers of positions as ``e``."""
    columns = {name: f"f.{ident(name)}" for name in FLIGHT_COLUMNS}
    columns[EXPORTED] = "coalesce(e.n, 0)::INTEGER"
    columns |= _of_labels(extras)
    return _with_extras(columns, "f", extras.flights)


def point_columns(extras: Extras, level: str, marked: bool) -> dict[str, str]:
    """The same with the positions as ``p``. Every row names aircraft and flight, so this file is useful alone."""
    of_flight = ("track_key", "icao24", "registration", "typecode", "origin", "destination")
    order = (
        *(
            "flight_id",
            "track_key",
            "icao24",
            "callsign",
            "registration",
            "typecode",
            "origin",
            "destination",
        ),
        *("timestamp", "latitude", "longitude", "altitude_m", "geoaltitude_m", "groundspeed_ms"),
        *("vertical_rate_ms", "track", "on_ground", "squawk", "position_age_s", "gap_before", "dt_s"),
        *("plausible", "altitude_plausible"),
    )
    left_out = (*(() if level == "raw" else _ONLY_RAW), *(() if marked else ("plausible",)))
    columns = {name: f"{'f' if name in of_flight else 'p'}.{name}" for name in order if name not in left_out}
    columns["callsign"] = _callsign(level)
    columns |= _of_labels(extras)
    if level == "raw":
        columns = _with_extras(columns, "p", extras.points)
    return _with_extras(columns, "f", extras.flights)


def traffic_columns(extras: Extras, level: str) -> dict[str, str]:
    """Numbers in 64 bit, because the library calculates with them. Rounded as in the queries of a dataset."""
    columns = {
        "timestamp": "p.timestamp",
        "icao24": "coalesce(f.icao24, f.track_key)",
        "callsign": _callsign(level),
        "flight_id": "p.flight_id::VARCHAR",
        "latitude": "p.latitude::DOUBLE",
        "longitude": "p.longitude::DOUBLE",
        "altitude": "round(p.altitude_ft::DOUBLE, 2)",
        "geoaltitude": "round(p.geoaltitude_ft::DOUBLE, 2)",
        "groundspeed": "round(p.groundspeed_kt::DOUBLE, 3)",
        "vertical_rate": "round(p.vertical_rate_fpm::DOUBLE, 2)",
        "track": "round(p.track::DOUBLE, 4)",
        "onground": "p.on_ground",
        "squawk": "p.squawk",
        **{name: f"f.{name}" for name in ("registration", "typecode", "origin", "destination")},
    }
    columns |= _of_labels(extras)
    if level != "raw":
        del columns["squawk"]
    else:
        columns = _with_extras(columns, "p", extras.points)
    return _with_extras(columns, "f", extras.flights)


def _callsign(level: str) -> str:
    """Some sources name the callsign only in their list of flights, and then no position has one."""
    return "f.callsign" if level != "raw" else "CASE WHEN f.callsigns = 0 THEN f.callsign ELSE p.callsign END"


def _of_labels(extras: Extras) -> dict[str, str]:
    """They describe a flight, and stand at each of its positions too."""
    return {name: f"f.{ident(column)}" for name, column in extras.labels.items()}


def _with_extras(columns: dict[str, str], table: str, extras: Collection[str]) -> dict[str, str]:
    """An extra column keeps its name, unless one of ours has it in this file."""
    columns = dict(columns)
    for extra in extras:
        name = extra
        while name.lower() in {taken.lower() for taken in columns}:
            name += "_source"
        columns[name] = f"{table}.{ident(extra)}"
    return columns


def explained(name: str, columns: dict[str, tuple[str, str]]) -> tuple[str, str]:
    """Unit and meaning of a column. ``columns`` is one of the lists above."""
    return columns.get(name, _OF_THE_SOURCE)
