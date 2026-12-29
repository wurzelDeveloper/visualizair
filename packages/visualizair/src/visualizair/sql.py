"""Helpers for writing SQL text safely: names and paths come from users and files and may contain anything."""

from __future__ import annotations

import datetime as dt
import errno
import os
import re
import shutil
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

import duckdb

EARTH_RADIUS_M = 6_371_008.8
METRES_PER_DEGREE = 111_195.0

#: Great-circle distance in metres and initial course in degrees between two positions; null if one is missing.
#: least(1, ...) must not be used against rounding above 1, because it ignores nulls and makes 20,000 km of them.
MACROS = (
    f"""CREATE OR REPLACE MACRO arc_m(haversine) AS
        2 * {EARTH_RADIUS_M} * atan2(sqrt(haversine), sqrt(abs(1 - haversine)))""",
    """CREATE OR REPLACE MACRO distance_m(lat1, lon1, lat2, lon2) AS arc_m(
            pow(sin(radians(lat2 - lat1) / 2), 2)
            + cos(radians(lat1)) * cos(radians(lat2)) * pow(sin(radians(lon2 - lon1) / 2), 2))""",
    """CREATE OR REPLACE MACRO course_deg(lat1, lon1, lat2, lon2) AS
        (degrees(atan2(
            sin(radians(lon2 - lon1)) * cos(radians(lat2)),
            cos(radians(lat1)) * sin(radians(lat2))
            - sin(radians(lat1)) * cos(radians(lat2)) * cos(radians(lon2 - lon1)))) + 360) % 360""",
)


def ident(name: str) -> str:
    """A quoted column or table name."""
    return '"' + name.replace('"', '""') + '"'


def literal(value: str | float | int | dt.datetime | None) -> str:
    """A constant. For values from outside prefer parameters; COPY and views cannot take any."""
    if value is None:
        return "NULL"
    if isinstance(value, dt.datetime):
        return f"TIMESTAMPTZ '{value.isoformat()}'"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return repr(value)


def parquet(paths: Sequence[Path], union_by_name: bool = False) -> str:
    """A table function call that reads exactly these files, even if their names contain wildcards."""
    return f"read_parquet({path_list(paths)}, hive_partitioning = false, union_by_name = {str(union_by_name).lower()})"


def path_list(paths: Iterable[Path]) -> str:
    """A list of files. DuckDB expands wildcards in paths, so those that belong to a name are escaped."""
    return "[" + ", ".join(literal(re.sub(r"([\[*?])", r"[\1]", str(path))) for path in paths) + "]"


def in_area(area, latitude: str = "latitude", longitude: str = "longitude") -> str:
    """Condition for a position inside an ``Area``, which may cross the 180th meridian."""
    if area.west <= area.east:
        inside = f"{longitude} BETWEEN {area.west!r} AND {area.east!r}"
    else:
        inside = f"({longitude} >= {area.west!r} OR {longitude} <= {area.east!r})"
    return f"({latitude} BETWEEN {area.south!r} AND {area.north!r} AND {inside})"


def columns_of(con: duckdb.DuckDBPyConnection, source: str) -> dict[str, str]:
    """Column name -> type of a table or table function call."""
    return {row[0]: row[1] for row in con.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()}


def switch_off_progress_bar(con: duckdb.DuckDBPyConnection) -> None:
    """In notebooks and child processes DuckDB would print its own bar for slow queries between the lines of ours."""
    try:
        con.execute("SET enable_progress_bar = false")
    except duckdb.InvalidInputException:
        # In Jupyter without ipywidgets DuckDB cannot draw a bar, has none, and refuses to talk about it.
        pass


def drop_tables(con: duckdb.DuckDBPyConnection, names: Iterable[str]) -> None:
    for name in names:
        con.execute(f"DROP TABLE IF EXISTS {ident(name)}")


#: The disk is full, or the part of it that this user may have.
_FULL = (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))


#: With less than this a disk counts as full where the error alone does not say it: one write of DuckDB can be that large.
_NEARLY_FULL = 100_000_000


def is_disk_full(error: duckdb.Error | OSError, folder: Path | None = None) -> bool:
    """``folder`` is where DuckDB was writing. Its message is no help on Windows, which speaks the language of the user."""
    if isinstance(error, OSError):
        return error.errno in _FULL
    if any(text in str(error) for text in (os.strerror(errno.ENOSPC), "not enough space on the disk")):
        return True
    if sys.platform != "win32" or folder is None or not isinstance(error, duckdb.IOException):
        return False
    try:
        return shutil.disk_usage(folder).free < _NEARLY_FULL
    except OSError:
        return False
