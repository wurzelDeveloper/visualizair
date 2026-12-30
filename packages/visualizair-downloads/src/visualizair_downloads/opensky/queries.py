"""The queries to OpenSky's tables. Only numbers and texts that were checked letter by letter get into them."""

from __future__ import annotations

import re
from collections.abc import Sequence

from .choices import FOOT_M, Box, Options
from .pace import DAY, HOUR, Piece
from .tables import COLUMNS

#: Older vectors only repeat the last thing that was heard. The import would remove them.
MAX_AGE_S = 15
#: Altitudes are written in steps of 25 ft, and as metres they are not exactly the limit.
_ROUNDING_M = 0.5
FLIGHT_COLUMNS = {
    "icao24": "string",
    "callsign": "string",
    "firstseen": "int64",
    "lastseen": "int64",
    "estdepartureairport": "string",
    "estarrivalairport": "string",
}


def states_sql(piece: Piece, boxes: Sequence[Box], options: Options, addresses: Sequence[str] | None) -> str:
    """Without the condition on ``hour`` OpenSky refuses the query, because it would read the whole table."""
    first, last = piece.begin - piece.begin % HOUR, piece.end - 1 - (piece.end - 1) % HOUR
    conditions = [
        f"hour = {first:d}" if first == last else f"hour >= {first:d} AND hour <= {last:d}",
        f"time >= {piece.begin:d} AND time < {piece.end:d}",
        f"time - lastcontact <= {MAX_AGE_S:d}",
    ]
    for box in boxes:
        conditions += box_sql(box)
    if not boxes:
        conditions.append("lat IS NOT NULL AND lon IS NOT NULL")
    if options.every > 1:
        conditions.append(f"time % {options.every:d} = 0")
    if options.min_altitude:
        conditions.append(f"baroaltitude >= {options.min_altitude * FOOT_M - _ROUNDING_M:.1f}")
    if options.max_altitude:
        below = f"baroaltitude <= {options.max_altitude * FOOT_M + _ROUNDING_M:.1f}"
        # With a minimum as well, both need an altitude.
        conditions.append(below if options.min_altitude else f"({below} OR baroaltitude IS NULL OR onground)")
    if options.codes:
        conditions.append(_in("squawk", options.codes, "[0-7]{4}"))
    if addresses is not None:
        conditions.append(_in("icao24", addresses, "[0-9a-f]{6}"))
    return f"SELECT {', '.join(COLUMNS)} FROM state_vectors_data4 WHERE {' AND '.join(conditions)}"


def _in(column: str, values: Sequence[str], pattern: str) -> str:
    if not values or not all(re.fullmatch(pattern, value) for value in values):
        raise ValueError(f"not a value for {column}")
    listed = "', '".join(values)
    return f"{column} IN ('{listed}')"


def box_sql(box: Box) -> list[str]:
    texts = [f"lat BETWEEN {box.south:.6f} AND {box.north:.6f}"]
    if box.width >= 360:
        return [*texts, "lon IS NOT NULL"]
    west, east = _wrapped(box.west), _wrapped(box.west + box.width)
    if west <= east:
        return [*texts, f"lon BETWEEN {west:.6f} AND {east:.6f}"]
    return [*texts, f"(lon >= {west:.6f} OR lon <= {east:.6f})"]  # across 180 degrees


def _wrapped(longitude: float) -> float:
    return (longitude + 180) % 360 - 180


def flights_sql(airport: str, begin: int, end: int) -> str:
    """A flight is filed under the day on which it ends, and one that is in the air at the end can end on the next.

    OpenSky does not know the beginning of some flights, or the end. To guess it, all other flights that the aircraft had on
    these days are needed as well, also those that were over before ``begin``.
    """
    if not re.fullmatch("[A-Z0-9]{4}", airport):
        raise ValueError("not an airport")
    first, last = begin - begin % DAY, end - 1 - (end - 1) % DAY + DAY
    days = f"day >= {first:d} AND day <= {last:d}"
    ours = f"(estdepartureairport = '{airport}' OR estarrivalairport = '{airport}')"
    return (
        f"SELECT {', '.join(FLIGHT_COLUMNS)} FROM flights_data4 WHERE {days}"
        f" AND ({ours} AND (firstseen < {end:d} OR firstseen IS NULL) AND (lastseen >= {begin:d} OR lastseen IS NULL)"
        " OR icao24 IN"
        f" (SELECT icao24 FROM flights_data4 WHERE {days} AND {ours} AND (firstseen IS NULL OR lastseen IS NULL)))"
    )
