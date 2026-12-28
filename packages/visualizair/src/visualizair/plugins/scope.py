"""What part of the traffic an analysis looks at: time window, altitude band and flights."""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import duckdb
import pyarrow as pa

from ..dataset import PLAUSIBLE_ALTITUDES, VIEWS, Moment, moment
from ..sql import literal
from .errors import ParameterError

if TYPE_CHECKING:
    from ..dataset import Dataset

#: Limits in feet and altitudes stored in 32 bit metres differ in the last digits. The page has the same tolerance
#: (web/sdk/src/filter.ts); at 37,000 ft it is one centimetre.
_TOLERANCE = 1e-6
#: The raw level has implausible altitudes too, with a mark.
_PLAUSIBLE_ALTITUDE = "CASE WHEN altitude_plausible THEN altitude_m END"
#: No recording is from before 1973, but 20250710 would be a day of 1970.
_FIRST_SECOND = 100_000_000


@dataclass(frozen=True)
class Scope:
    """Filters. Whatever is None does not restrict anything. All limits belong to the range.

    ``start``, ``end``: a datetime, a text such as "2025-07-10T06:00", or seconds since 1970; UTC if no zone is given.
    ``altitude_min_m``, ``altitude_max_m``: pressure altitude. Rows without altitude drop out as soon as one is set.
    ``flights``: flight ids. ``where``: a condition on the table ``flights``, such as "typecode = 'A320'".
    """

    start: dt.datetime | None = None
    end: dt.datetime | None = None
    altitude_min_m: float | None = None
    altitude_max_m: float | None = None
    flights: tuple[int, ...] | None = None
    where: str | None = None

    def __post_init__(self) -> None:
        set_ = object.__setattr__
        for name in ("start", "end"):
            set_(self, name, _time(getattr(self, name), name))
        for name in ("altitude_min_m", "altitude_max_m"):
            set_(self, name, _number(getattr(self, name), name))
        if self.start and self.end and self.start > self.end:
            raise ParameterError("start must not be after end")
        if (
            None not in (self.altitude_min_m, self.altitude_max_m)
            and self.altitude_min_m > self.altitude_max_m
        ):
            raise ParameterError("altitude_min_m must not be above altitude_max_m")
        if self.flights is not None:
            set_(self, "flights", _ids(self.flights))
        if self.where is not None and not (isinstance(self.where, str) and self.where.strip()):
            raise ParameterError("where must be a condition in SQL, such as \"typecode = 'A320'\"")

    @classmethod
    def from_page(cls, dataset: Dataset, given: Mapping[str, Any]) -> Scope:
        """From ``AnalysisScope`` in web/sdk/src/plugin/types.ts. The bits count the flights sorted by flight_id."""
        bits = given.get("flightBits")
        return cls(
            start=given.get("start"),
            end=given.get("end"),
            altitude_min_m=given.get("altitudeMin"),
            altitude_max_m=given.get("altitudeMax"),
            flights=None if bits is None else _flights_of_bits(dataset, bits),
        )

    @property
    def limits_points(self) -> bool:
        return any(
            limit is not None for limit in (self.start, self.end, self.altitude_min_m, self.altitude_max_m)
        )

    @property
    def limits_flights(self) -> bool:
        return self.flights is not None or self.where is not None

    def answer(self, flights: int) -> dict[str, Any]:
        """The scope of ``ResultInfo``. ``flights`` is the number from ``flights_passing``."""
        return {
            "start": self.start and self.start.timestamp(),
            "end": self.end and self.end.timestamp(),
            "altitudeMin": self.altitude_min_m,
            "altitudeMax": self.altitude_max_m,
            "flights": flights,
            "where": self.where,
        }


def create_views(con: duckdb.DuckDBPyConnection, scope: Scope) -> int:
    """Create the views ``scoped_*`` for this connection only and return the number of flights in the scope.

    A flight belongs to the scope if it passes the filter and has at least one plausible row in time window and
    altitude band. Which flights these are is found out once, here, because every view and most results need it.
    """
    if scope.limits_points or scope.limits_flights:
        _find_flights(con, scope)
        con.execute(
            "CREATE TEMP VIEW scoped_flights AS FROM flights WHERE flight_id IN (SELECT flight_id FROM _scope)"
        )
    else:
        con.execute("CREATE TEMP VIEW scoped_flights AS FROM flights")
    altitudes = dict(PLAUSIBLE_ALTITUDES)
    for name in ("altitude", "geoaltitude"):  # these are calculated from the altitude and need the same care
        altitudes[f"{name}_ft"] = f"CASE WHEN altitude_plausible THEN {name}_ft END AS {name}_ft"
    for level, view in VIEWS.items():
        columns, conditions = "*", _row_conditions(scope)
        if level == "raw":  # the coarser levels hold only plausible values
            columns = f"* REPLACE ({', '.join(altitudes.values())})"
            conditions = ["plausible", *_row_conditions(scope, _PLAUSIBLE_ALTITUDE)]
        if scope.limits_flights:
            conditions.append("flight_id IN (SELECT flight_id FROM _scope)")
        where = " AND ".join(conditions) or "true"
        con.execute(f"CREATE TEMP VIEW scoped_{view} AS SELECT {columns} FROM {view} WHERE {where}")
    return con.execute("SELECT count(*) FROM scoped_flights").fetchall()[0][0]


def _row_conditions(scope: Scope, altitude: str = "altitude_m") -> list[str]:
    """What a row has to fulfil, apart from its flight. A row without altitude fulfils no altitude limit."""
    conditions = []
    if scope.start is not None:
        conditions.append(f"timestamp >= {literal(scope.start)}")
    if scope.end is not None:
        conditions.append(f"timestamp <= {literal(scope.end)}")
    lowest, highest = _band(scope)
    if lowest is not None:
        conditions.append(f"{altitude} >= {lowest!r}")
    if highest is not None:
        conditions.append(f"{altitude} <= {highest!r}")
    return conditions


def _band(scope: Scope) -> tuple[float | None, float | None]:
    low, high = scope.altitude_min_m, scope.altitude_max_m
    return (
        None if low is None else low - abs(low) * _TOLERANCE,
        None if high is None else high + abs(high) * _TOLERANCE,
    )


def flights_passing(con: duckdb.DuckDBPyConnection, scope: Scope) -> int:
    """The number that the page shows for these filters, for comparing the two. Needs ``create_views``.

    There a flight also counts if it has no row in the time window, or jumps over the altitude band.
    """
    conditions = " AND ".join(["true", *_flight_conditions(scope)])
    return con.execute(f"SELECT count(*) FROM flights WHERE {conditions}").fetchall()[0][0]


def _flight_conditions(scope: Scope) -> list[str]:
    """What the flight table alone can say, apart from the time."""
    lowest, highest = _band(scope)
    conditions = []
    if scope.flights is not None:
        conditions.append("flight_id IN (SELECT flight_id FROM _given_ids)")
    if scope.where is not None:
        conditions.append(f"({scope.where}\n)")  # the line break ends a comment
    if lowest is not None:
        conditions.append(f"altitude_max_m >= {lowest!r}")
    if highest is not None:
        conditions.append(f"altitude_min_m <= {highest!r}")
    return conditions


def _find_flights(con: duckdb.DuckDBPyConnection, scope: Scope) -> None:
    """Create ``_scope`` with the ids. Points are read only of flights for which the flight table cannot decide."""
    if scope.flights is not None:
        con.register("_given_ids", pa.table({"flight_id": pa.array(scope.flights, pa.int64())}))
    lowest, highest = _band(scope)
    possible, certain = ["true", *_flight_conditions(scope)], ["true"]
    if scope.start is not None:
        possible.append(f'"end" >= {literal(scope.start)}')
        certain.append(f"start >= {literal(scope.start)}")
    if scope.end is not None:
        possible.append(f"start <= {literal(scope.end)}")
        certain.append(f'"end" <= {literal(scope.end)}')
    if lowest is not None:
        certain.append(f"altitude_min_m >= {lowest!r}")
    if highest is not None:
        certain.append(f"altitude_max_m <= {highest!r}")
    try:
        con.execute(f"""
            CREATE TEMP TABLE _possible AS
            SELECT flight_id, coalesce({" AND ".join(certain)}, false) AS certain
            FROM flights WHERE {" AND ".join(possible)}""")
    except duckdb.InterruptException:
        raise
    except duckdb.Error as error:
        if scope.where is None:
            raise
        raise ParameterError(f"The condition {scope.where!r} cannot be used: {error}") from None
    con.execute(f"""
        CREATE TEMP TABLE _scope AS
        SELECT flight_id FROM _possible WHERE certain
        UNION ALL
        SELECT DISTINCT flight_id FROM points
        WHERE flight_id IN (SELECT flight_id FROM _possible WHERE NOT certain)
            AND {" AND ".join(["plausible", *_row_conditions(scope, _PLAUSIBLE_ALTITUDE)])}""")
    con.execute("DROP TABLE _possible")


def _time(value: Moment | float | None, name: str) -> dt.datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or not _FIRST_SECOND <= value < 1e11:
            raise ParameterError(f"{name}: {value!r} is not a number of seconds since 1970")
        # Microseconds, as they are stored. Adding them is exact, which fromtimestamp is not.
        return dt.datetime(1970, 1, 1, tzinfo=dt.UTC) + dt.timedelta(microseconds=round(value * 1e6))
    try:
        found = moment(value)
    except (ValueError, AttributeError):  # another text, or something that is no time at all
        found = value
    if found is not None and not isinstance(found, dt.datetime):
        raise ParameterError(f"{name} needs a time such as 2025-07-10 or 2025-07-10T06:00, not {value!r}")
    return found and found.astimezone(dt.UTC)


def _number(value: Any, name: str) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number) or isinstance(value, bool):
        raise ParameterError(f"{name} must be a number, not {value!r}")
    return number


def _ids(values: Any) -> tuple[int, ...]:
    if hasattr(values, "to_pylist"):  # an Arrow column
        values = values.to_pylist()
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        raise ParameterError("flights must be a list of flight ids")
    try:
        return tuple(sorted({int(value) for value in values}))
    except (TypeError, ValueError):
        raise ParameterError("flights must be a list of flight ids, which are whole numbers") from None


def _flights_of_bits(dataset: Dataset, bits: str) -> list[int]:
    """The flights whose bit is set. The lowest bit of the first byte is the first flight."""
    try:
        packed = base64.b64decode(bits, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise ParameterError("The list of flights is damaged") from None
    ids = dataset.sql("SELECT flight_id FROM flights ORDER BY flight_id").to_arrow_table()["flight_id"]
    if len(packed) != (len(ids) + 7) // 8:
        raise ParameterError(
            "The list of flights belongs to another version of this dataset. Reload the page."
        )
    # Arrow stores truth values in the same order of bits.
    wanted = pa.Array.from_buffers(pa.bool_(), len(ids), [None, pa.py_buffer(packed)])
    return ids.filter(pa.chunked_array([wanted])).to_pylist()
