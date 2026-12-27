"""What a style can refer to: the variables along a track, the columns of the flight table, and units."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..model import FT, FT_MIN, KT

#: Factor from a unit to SI, per kind of quantity.
UNITS: dict[str, dict[str, float]] = {
    "length": {"m": 1.0, "ft": FT, "km": 1000.0, "NM": 1852.0},
    "speed": {"m/s": 1.0, "kt": KT, "km/h": 1 / 3.6, "ft/min": FT_MIN},
    "duration": {"s": 1.0, "min": 60.0, "h": 3600.0},
    "moment": {"UTC": 1.0},
    "number": {"": 1.0},
}
QUANTITY_OF_UNIT = {unit: quantity for quantity, units in UNITS.items() for unit in units}

#: Values along a track. Each has a scale of the same name.
VARIABLES = {"altitude": "length", "speed": "speed", "vertical_rate": "speed", "time": "moment"}
#: Variables whose range can be read from the flight table.
VARIABLES_WITH_RANGE = ("altitude", "time")


@dataclass(frozen=True)
class Column:
    """A column of the flight table."""

    type: Literal["text", "number"]
    quantity: str = "number"
    #: All values that occur, if there are only a few.
    values: tuple[str, ...] = ()
    #: value × to_si is in the SI unit of the quantity.
    to_si: float = 1.0


_TEXT = Column("text")
_NUMBER = Column("number")
_MOMENT = Column("number", "moment")
_ENDS = Column("text", values=("ground", "air", "area_edge", "altitude_limit", "time_edge"))

#: The columns every dataset has (``visualizair.dataset.FLIGHT_COLUMNS``). Sources can add more.
COLUMNS: dict[str, Column] = {
    "flight_id": _NUMBER,
    "track_key": _TEXT,
    "icao24": _TEXT,
    "callsign": _TEXT,
    "callsigns": _NUMBER,
    "registration": _TEXT,
    "typecode": _TEXT,
    "start": _MOMENT,
    "end": _MOMENT,
    "duration_s": Column("number", "duration"),
    "n_points_raw": _NUMBER,
    "n_points_5s": _NUMBER,
    "n_points_30s": _NUMBER,
    "west": _NUMBER,
    "south": _NUMBER,
    "east": _NUMBER,
    "north": _NUMBER,
    "altitude_min_m": Column("number", "length"),
    "altitude_max_m": Column("number", "length"),
    "distance_km": Column("number", "length", to_si=1000.0),
    "kind": Column("text", values=("flight", "ground", "vehicle")),
    "start_reason": _ENDS,
    "end_reason": _ENDS,
    "origin": _TEXT,
    "destination": _TEXT,
    "source_flight": _TEXT,
    "split_by": _TEXT,
}

#: The scale for a column of numbers, unless the style names one. All others use "number".
DEFAULT_SCALES = {"altitude_min_m": "altitude", "altitude_max_m": "altitude", "start": "time", "end": "time"}


def default_scale(column: str) -> str:
    return DEFAULT_SCALES.get(column, "number")
