"""Read a finished dataset: a folder of Parquet files plus a manifest.

    <dataset>/manifest.json
    <dataset>/flights.parquet                        one row per flight, sorted by flight_id
    <dataset>/coverage.parquet                       rows per hour and input group, hours without data included
    <dataset>/points/day=YYYY-MM-DD/{raw,5s,30s}.parquet   sorted by flight_id and time

A flight is stored in one piece under the UTC day on which it starts.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import tempfile
import threading
import warnings
from collections.abc import Iterable
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

import duckdb
import pyarrow as pa

from . import aero
from .airports import views as airport_views
from .hexagons import MACROS as HEXAGON_MACROS
from .model import FT, FT_MIN, KT
from .sources.base import Area, ReaderError
from .sql import MACROS, in_area, literal, parquet, switch_off_progress_bar

if TYPE_CHECKING:
    from .plugins.recurring import Recurring

FORMAT = "visualizair-dataset"
FORMAT_VERSION = 1
MANIFEST = "manifest.json"

Level = Literal["raw", "5s", "30s"]
#: Level -> name of its view in ``Dataset.sql``.
VIEWS = {"raw": "points", "5s": "points_5s", "30s": "points_30s"}

#: Columns of the coarser levels.
LEVEL_COLUMNS = (
    *("flight_id", "timestamp", "latitude", "longitude", "altitude_m", "geoaltitude_m", "groundspeed_ms"),
    *("vertical_rate_ms", "track", "on_ground", "gap_before", "dt_s"),
)
#: The altitudes of the raw level without the implausible ones, as in the coarser levels.
PLAUSIBLE_ALTITUDES = {
    name: f"CASE WHEN altitude_plausible THEN {name} END AS {name}"
    for name in ("altitude_m", "geoaltitude_m")
}
#: Columns of the raw level, before the extra columns of the source.
RAW_COLUMNS = (*LEVEL_COLUMNS, "plausible", "altitude_plausible", "position_age_s", "callsign", "squawk")
#: Columns of the flight table, before the extra columns of the source.
FLIGHT_COLUMNS = (
    *("flight_id", "track_key", "icao24", "callsign", "callsigns", "registration", "typecode"),
    *("start", "end", "duration_s", "n_points_raw", "n_points_5s", "n_points_30s"),
    *("west", "south", "east", "north", "altitude_min_m", "altitude_max_m", "distance_km"),
    *("kind", "start_reason", "end_reason", "origin", "destination", "source_flight", "split_by"),
)
#: Columns that queries get in addition, and how they are computed. They are not stored. Altitudes are stored in 32 bit
#: metres, so 27,000 ft would come back as 26,999.998 and belong to the thousand below. Rounding makes whole numbers whole.
AVIATION_UNITS = {
    "altitude_ft": f"round(altitude_m / {FT!r}, 2)::FLOAT",
    "geoaltitude_ft": f"round(geoaltitude_m / {FT!r}, 2)::FLOAT",
    "groundspeed_kt": f"round(groundspeed_ms / {KT!r}, 3)::FLOAT",
    "vertical_rate_fpm": f"round(vertical_rate_ms / {FT_MIN!r}, 2)::FLOAT",
}
#: What a style can colour along a track (``style.vocabulary.VARIABLES``).
_VARIABLES = ("altitude", "speed", "vertical_rate", "time")
#: Names an extra column of a source cannot have.
RESERVED_COLUMNS = frozenset((*RAW_COLUMNS, *FLIGHT_COLUMNS, *AVIATION_UNITS, *_VARIABLES, "day"))

Moment = str | dt.date | dt.datetime


def is_dataset(folder: Path) -> bool:
    try:
        return json.loads((folder / MANIFEST).read_bytes()).get("format") == FORMAT
    except (OSError, ValueError, AttributeError):
        return False


def version_of(folder: Path) -> str | None:
    """Changes with every import into this folder. None if there is no dataset."""
    try:
        files = [(folder / name).stat() for name in (MANIFEST, "flights.parquet")]
    except OSError:
        return None
    parts = [(file.st_mtime_ns, file.st_size, file.st_ino) for file in files]
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]


def day_folder(dataset: Path, day: dt.date) -> Path:
    return dataset / "points" / f"day={day.isoformat()}"


class Dataset:
    """An imported dataset. Nothing is read before a query asks for it.

    Several threads may use the same dataset. Fetch a result in the thread that asked for it.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().absolute()
        if not is_dataset(self.path):
            raise ReaderError(f"{self.path} is not a visualizair dataset")
        self.manifest: dict[str, Any] = json.loads((self.path / MANIFEST).read_bytes())
        if self.manifest.get("format_version", 0) > FORMAT_VERSION:
            raise ReaderError(f"{self.path} was written by a newer version of visualizair. Please update.")
        self._database = duckdb.connect()
        switch_off_progress_bar(self._database)
        self._database.execute(f"SET temp_directory = {literal(str(_spill_folder()))}")
        self._threads = threading.local()
        #: Changes with every import, None if somebody has just removed the dataset.
        self.version = version_of(self.path)
        self._create_views()

    def __repr__(self) -> str:
        start, end = self.manifest["time_range"]
        return f"Dataset({str(self.path)!r}, {self.manifest['counts']['flights']['total']:,} flights, {start} to {end})"

    @property
    def _con(self) -> duckdb.DuckDBPyConnection:
        """The connection of the current thread. All of them share the views, the memory limit and the threads.

        One per thread rather than one per query, because relations can only be joined within one connection.
        """
        con = getattr(self._threads, "con", None)
        if con is None:
            con = self._threads.con = self._database.cursor()
            con.execute("SET TimeZone = 'UTC'")  # a new cursor starts with the zone of the computer
        return con

    @property
    def flights(self) -> duckdb.DuckDBPyRelation:
        """One row per flight."""
        return self._con.table("flights")

    def points(
        self,
        level: Level = "raw",
        start: Moment | None = None,
        end: Moment | None = None,
        area: Area | tuple[float, float, float, float] | None = None,
        flights: Iterable[int] | None = None,
    ) -> duckdb.DuckDBPyRelation:
        """Points of one level, filtered by time (``end`` excluded), area (west, south, east, north) and flight ids.

        Times without a zone are UTC. The raw level contains the rows marked as implausible; filter by ``plausible``.
        The result is lazy: add ``.filter(...)`` or ``.aggregate(...)``, or fetch it with ``.to_arrow_table()``.
        """
        _check_level(level)
        start, end = moment(start), moment(end)
        ids = None if flights is None else sorted({int(flight) for flight in flights})
        days = self._days(level, start, end, ids)
        source = (
            parquet([day_folder(self.path, day) / f"{level}.parquet" for day in days])
            if days
            else VIEWS[level]
        )
        conditions = [] if days else ["false"]
        if start is not None:
            conditions.append(f"timestamp >= {literal(start)}")
        if end is not None:
            conditions.append(f"timestamp < {literal(end)}")
        if area is not None:
            conditions.append(in_area(_area(area)))
        parameters = {}
        if ids is not None:
            conditions.append("flight_id IN (SELECT unnest($ids::BIGINT[]))")
            parameters["ids"] = ids
        columns = f"*, {_AVIATION_SELECT}" if days else "*"  # the view already has the computed columns
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        return self._con.sql(f"SELECT {columns} FROM {source}{where}", params=parameters or None)

    def sql(self, query: str, **params: Any) -> duckdb.DuckDBPyRelation:
        """Run SQL with the views ``points``, ``points_5s``, ``points_30s``, ``flights``, ``coverage``, ``airports`` and
        ``runways``, and with the aeronautical data on this computer: ``airspaces``, ``airspace_volumes``, ``navaids``,
        ``aero_points``, ``procedures``, ``procedure_legs``, ``procedure_turns`` and ``procedure_holds``.

        ``airports`` and ``runways`` are bundled lists of the whole world (``visualizair.airports``). ``distance_m(lat1, lon1,
        lat2, lon2)`` and the functions of ``visualizair.hexagons`` can be used as well.

        Values are passed as named parameters: ``ds.sql("FROM flights WHERE callsign = $c", c="DLH123")``.
        """
        return self._con.sql(query, params=params or None)

    def chunk(self, day: dt.date | str, level: Level, hour: int | None = None) -> pa.Table:
        """What a viewer loads at once: the drawable points of all flights that start on a day, or in one hour of it.

        Implausible rows and altitudes are left out. An unknown day or an hour without flights gives an empty table.
        """
        _check_level(level)
        if hour is not None and not 0 <= hour <= 23:
            raise ValueError("hour must be from 0 to 23")
        if isinstance(day, str):
            day = dt.date.fromisoformat(day)
        elif isinstance(day, dt.datetime):
            day = moment(day).astimezone(dt.UTC).date()
        first = dt.datetime.combine(day, dt.time(hour or 0), dt.UTC)
        last = first + (dt.timedelta(days=1) if hour is None else dt.timedelta(hours=1))
        # Flights are numbered by start time, so those of one hour are a range of numbers.
        lowest, highest = self._con.execute(
            'SELECT min(flight_id), max(flight_id) FROM flights WHERE start >= $first AND "start" < $last',
            {"first": first, "last": last},
        ).fetchall()[0]
        file = day_folder(self.path, day) / f"{level}.parquet"
        source = VIEWS[level] if lowest is None else parquet([file])
        wanted = "false" if lowest is None else f"flight_id BETWEEN {lowest} AND {highest}"
        columns = LEVEL_COLUMNS
        if level == "raw":
            columns = [PLAUSIBLE_ALTITUDES.get(name, name) for name in LEVEL_COLUMNS]
            wanted += " AND plausible"
        return self._con.sql(
            f"SELECT {', '.join(columns)} FROM {source} WHERE {wanted} ORDER BY flight_id, timestamp"
        ).to_arrow_table()

    @cached_property
    def _stored_days(self) -> list[dt.date]:
        folders = sorted((self.path / "points").glob("day=*"))
        return [dt.date.fromisoformat(folder.name.removeprefix("day=")) for folder in folders]

    def _days(self, level: Level, start, end, ids: list[int] | None) -> list[dt.date]:
        """The stored days that can hold matching points. A flight may have started on an earlier day."""
        if start is None and end is None and ids is None:
            return self._stored_days
        # An implausible row can lie outside the time range of its flight, but not further than this.
        margin = dt.timedelta(seconds=self.manifest["options"]["gap_s"] if level == "raw" else 0)
        conditions, parameters = ["true"], {}
        if start is not None:
            conditions.append('"end" >= $start')
            parameters["start"] = start - margin
        if end is not None:
            conditions.append("start < $end")
            parameters["end"] = end + margin
        if ids is not None:
            conditions.append("flight_id IN (SELECT unnest($ids::BIGINT[]))")
            parameters["ids"] = ids
        rows = self._con.execute(
            f"SELECT DISTINCT start::DATE FROM flights WHERE {' AND '.join(conditions)} ORDER BY 1",
            parameters,
        ).fetchall()
        return [day for (day,) in rows]

    def flights_through(
        self,
        set: str,
        uid: str,
        start: Moment | None = None,
        end: Moment | None = None,
        altitude_min_m: float | None = None,
        altitude_max_m: float | None = None,
        recurring: Recurring | None = None,
    ) -> list[int]:
        """The ids of the flights that are inside an airspace, in area and height at the same time.

        ``set`` and ``uid`` as in the view ``airspaces``: ``ds.flights_through("openaip/DE/2026-12-28", uid)``. The rest are
        filters as in ``vz.Scope``. Limits are compared with pressure altitude as it is. For limits above sea or ground
        that is only about right: by up to 300 m with the weather, and above ground also by the height of the terrain. A
        limit that is not published keeps no flight out; a warning says so.
        """
        from .render import flights_through

        volumes = aero.volumes_of(set, uid)
        for side, beyond in (("lower", "below"), ("upper", "above")):
            if any(getattr(volume, f"{side}_basis") == "missing" for volume in volumes):
                text = f"The {side} limit of {uid} is not published, so flights at any height {beyond} it count too"
                warnings.warn(text, stacklevel=2)
        return flights_through(self, volumes, start, end, altitude_min_m, altitude_max_m, recurring)

    def _create_views(self) -> None:
        for statement in (*MACROS, *HEXAGON_MACROS, *airport_views()):
            self._con.execute(statement)
        aero.views(self._con)
        for name in ("flights", "coverage"):
            self._con.execute(
                f"CREATE VIEW {name} AS SELECT * FROM {parquet([self.path / f'{name}.parquet'])}"
            )
        for level, view in VIEWS.items():
            files = [day_folder(self.path, day) / f"{level}.parquet" for day in self._stored_days]
            self._con.execute(f"CREATE VIEW {view} AS SELECT *, {_AVIATION_SELECT} FROM {parquet(files)}")


_AVIATION_SELECT = ", ".join(f"{formula} AS {name}" for name, formula in AVIATION_UNITS.items())


def open_dataset(path: str | Path) -> Dataset:
    """Open a dataset written by ``import_tracks`` or ``visualizair import``."""
    return Dataset(path)


def _spill_folder() -> Path:
    """Where DuckDB writes what does not fit into memory. By default it would use the folder the user works in.

    On Linux /tmp is often a RAM disk, which would not help.
    """
    on_disk = Path("/var/tmp")
    folder = on_disk if on_disk.is_dir() and "TMPDIR" not in os.environ else Path(tempfile.gettempdir())
    return folder / f"visualizair-{uuid4().hex}"


def _check_level(level: str) -> None:
    if level not in VIEWS:
        raise ValueError(f"Unknown level {level!r}. Choose one of {', '.join(VIEWS)}")


def moment(value: Moment | None) -> dt.datetime | None:
    if isinstance(value, str):
        value = dt.datetime.fromisoformat(value)
    elif isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        value = dt.datetime.combine(value, dt.time())
    if value is not None and value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    return value


def _area(value: Area | tuple[float, float, float, float]) -> Area:
    if isinstance(value, Area):
        return value
    if len(value) != 4:
        raise ValueError("area needs four numbers: west, south, east, north")
    west, south, east, north = value
    return Area(west=west, south=south, east=east, north=north)
