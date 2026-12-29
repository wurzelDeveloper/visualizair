"""Last step: write the final files, one folder per day."""

from __future__ import annotations

import contextlib
import datetime as dt
import platform
from collections.abc import Callable, Sequence
from itertools import groupby
from pathlib import Path

import duckdb
import pyarrow
import pydantic

from .. import patient
from ..dataset import FLIGHT_COLUMNS, LEVEL_COLUMNS, PLAUSIBLE_ALTITUDES, RAW_COLUMNS, day_folder
from ..disk import files_like
from ..sql import ident, literal, parquet
from .stage import Extra

_OPTIONS = "FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880"
_WEIGHTS = {"5s": "dt_5s", "30s": "dt_30s"}  # level -> its dt_s during the import
_DAMAGED = "Import again. If this happens repeatedly, test the memory, processor and disk of this computer."
_MIN_LEVEL = {"raw": 0, "5s": 1, "30s": 2}


def stage_points(con: duckdb.DuckDBPyConnection, folder: Path, batch: int, days_per_slot: int) -> None:
    """Write the points of one batch, cut into slots of a few days, so that a day can be read without all others."""
    con.execute(f"""
        COPY (
            SELECT points.* EXCLUDE (decides, is_first, is_last, rule, flight_key, source_row, distance, crosses_180, airborne),
                f.day, f.day // {days_per_slot} AS slot
            FROM points JOIN (SELECT flight, date_diff('day', DATE '2000-01-01', start::DATE) AS day
                              FROM flight_facts) f USING (flight)
        ) TO {literal(str(folder / f"batch={batch}"))} (FORMAT parquet, COMPRESSION lz4_raw, PARTITION_BY (slot))""")


def write_points(
    con: duckdb.DuckDBPyConnection,
    staged: Path,
    dataset: Path,
    days_per_slot: int,
    max_rows: int,
    extras: Sequence[Extra],
    progress: Callable[[float, str], None],
) -> None:
    """Write the three levels of every day on which a flight starts, one slot of days after the other.

    A slot of many short days is read once into memory. One with more than ``max_rows`` rows is read again for every
    file, because DuckDB would write it to the disk, without compression.
    """
    days = [
        day
        for (day,) in con.execute("SELECT DISTINCT flight_id // 1000000 FROM flights ORDER BY 1").fetchall()
    ]
    done = 0
    for slot, slot_days in groupby(days, key=lambda day: day // days_per_slot):
        files = files_like(staged, f"batch=*/slot={slot}/*.parquet")
        rows = con.execute(f"SELECT count(*) FROM {parquet(files)}").fetchall()[0][0]
        kind = "TABLE" if rows <= max_rows else "VIEW"
        con.execute(f"""
            CREATE TEMP {kind} slot AS
            SELECT p.*, flight_id FROM {parquet(files)} p JOIN (SELECT flight, flight_id FROM flights) USING (flight)""")
        for day in slot_days:
            date = dt.date(2000, 1, 1) + dt.timedelta(days=day)
            progress(done / len(days), f"Writing {date}")
            _write_day(con, day, day_folder(dataset, date), extras)
            done += 1
        con.execute(f"DROP {kind} slot")
        for file in files:  # so that points are not on the disk twice
            with contextlib.suppress(PermissionError):  # it goes with the work folder
                patient.unlink(file)


def _write_day(con: duckdb.DuckDBPyConnection, day: int, folder: Path, extras: Sequence[Extra]) -> None:
    folder.mkdir(parents=True)
    for level, minimum in _MIN_LEVEL.items():
        con.execute(f"""
            COPY (
                SELECT {_columns(level, extras)} FROM slot p
                WHERE day = {day} AND level >= {minimum}
                ORDER BY flight_id, timestamp
            ) TO {literal(str(folder / f"{level}.parquet"))} ({_OPTIONS})""")


def check_points(con: duckdb.DuckDBPyConnection, dataset: Path) -> None:
    """Read all points back and compare the number of rows with the flight table.

    A computer with failing hardware can write damaged files without any error. This finds files that cannot be read
    and rows that are missing. It cannot find a wrong value in a readable file.
    """
    for level in _MIN_LEVEL:
        files = parquet(files_like(dataset, f"points/day=*/{level}.parquet"))
        expected = con.execute(f"SELECT sum(n_points_{level}) FROM flights").fetchall()[0][0]
        try:  # the hash makes DuckDB unpack every column
            found = con.execute(f"SELECT count(*), bit_xor(hash(p)) FROM {files} p").fetchall()[0][0]
        except duckdb.Error as error:
            raise OSError(f"A finished file cannot be read back. {_DAMAGED} ({error})") from error
        if found != expected:
            raise OSError(f"Level {level} has {found:,} rows instead of {expected:,}. {_DAMAGED}")


def _columns(level: str, extras: Sequence[Extra]) -> str:
    """The stored columns. Coarser levels keep positions in 32 bit, which is good to about a metre.

    They have no altitude where it is implausible; the raw level has it with a mark.
    """
    if level == "raw":
        return ", ".join([*RAW_COLUMNS, *(f"p.{e.column} AS {ident(e.name)}" for e in extras)])
    special = {
        "latitude": "latitude::FLOAT AS latitude",
        "longitude": "longitude::FLOAT AS longitude",
        "dt_s": f"{_WEIGHTS[level]} AS dt_s",
    } | PLAUSIBLE_ALTITUDES
    return ", ".join(special.get(name, name) for name in LEVEL_COLUMNS)


def write_flights(con: duckdb.DuckDBPyConnection, dataset: Path, extras: Sequence[Extra]) -> None:
    columns = [ident(name) for name in FLIGHT_COLUMNS] + [f"{e.column} AS {ident(e.name)}" for e in extras]
    target = literal(str(dataset / "flights.parquet"))
    con.execute(
        f"COPY (SELECT {', '.join(columns)} FROM flights ORDER BY flight_id) TO {target} ({_OPTIONS})"
    )


def write_coverage(con: duckdb.DuckDBPyConnection, dataset: Path, group_names: Sequence[str]) -> None:
    """Rows per hour and input group, with zero for the hours in which a group has none."""
    names = ", ".join(f"({number}, {literal(name)})" for number, name in enumerate(group_names))
    con.execute(f"""
        COPY (
            WITH groups AS (SELECT * FROM (VALUES {names}) t(number, name)),
            period AS (SELECT unnest(generate_series(min(hour), max(hour), INTERVAL 1 hour)) AS hour FROM hours),
            found AS (SELECT hour, input_group, sum(rows) AS rows FROM hours GROUP BY ALL)
            SELECT period.hour, groups.name AS input_group, coalesce(found.rows, 0)::BIGINT AS rows
            FROM period CROSS JOIN groups
            LEFT JOIN found ON found.hour = period.hour AND found.input_group = groups.number
            ORDER BY period.hour, groups.number
        ) TO {literal(str(dataset / "coverage.parquet"))} ({_OPTIONS})""")


def library_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "duckdb": duckdb.__version__,
        "pyarrow": pyarrow.__version__,
        "pydantic": pydantic.VERSION,
    }


def file_list(dataset: Path) -> list[dict[str, str | int]]:
    files = [path for path in files_like(dataset, "**/*") if path.is_file()]
    return [{"path": path.relative_to(dataset).as_posix(), "bytes": path.stat().st_size} for path in files]
