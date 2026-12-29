"""SQL text for reading a part. Names and paths come from users and files, so they are always quoted."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from itertools import count
from math import cos, radians
from pathlib import Path

import duckdb
from pyarrow import dataset as arrow_dataset

from visualizair.sources.base import ImportOptions
from visualizair.sources.units import factor
from visualizair.sql import METRES_PER_DEGREE, ident, literal, path_list

from .parts import Part

#: Column that names the file a row came from. Unlikely to clash with a real one.
FILE = "__vz_file"

#: Name of the time of a position, in microseconds since 1970, in intermediate queries.
MOMENT = "__vz_moment"
#: Rows with everything a position needs.
USABLE = f"track_key IS NOT NULL AND {MOMENT} IS NOT NULL AND latitude IS NOT NULL AND longitude IS NOT NULL"


def parquet_source(files: Iterable[Path], with_file: bool = True) -> str:
    file_column = f"filename = {literal(FILE)}, " if with_file else ""
    return (
        f"read_parquet({path_list(files)}, union_by_name = true, {file_column}"
        "hive_partitioning = false, binary_as_string = true)"
    )


def csv_source(part: Part, files: Iterable[Path], rejects: str) -> str:
    """Read CSV files as text only: DuckDB and pandas both turn the address 3e1234 into a number.

    Lines that do not fit are collected in the table ``rejects``. The option ignore_errors must not be used instead:
    with it, the parallel reader of DuckDB 2.0.1 silently drops good lines after a bad one.

    Other programs have many words for a missing value. Our exports have none, and in them NULL and "" are texts.
    """
    missing = "['']" if part.exported else r"['', 'NULL', 'null', 'None', 'NaN', 'nan', '\N']"
    columns = ", ".join(f"{literal(name)}: 'VARCHAR'" for name in part.columns)
    return (
        f"read_csv({path_list(files)}, auto_detect = false, columns = {{{columns}}}, delim = {literal(part.csv.delimiter)}, "
        f"quote = '\"', escape = '\"', header = {part.csv.has_header}, filename = {literal(FILE)}, "
        f"nullstr = {missing}, allow_quoted_nulls = {not part.exported}, compression = '{'gzip' if part.csv.gzipped else 'none'}', "
        f"store_rejects = true, rejects_table = {literal(rejects)}, rejects_scan = {literal(rejects + '_scan')})"
    )


_numbers = count()


def swallows_lines_sql(part: Part) -> str:
    """Whether a value holds at least one complete line, because a stray quote was closed by another one further down."""
    others = len(part.columns) - 1
    delimiter = literal(part.csv.delimiter)
    tests = (
        f"contains({ident(name)}, chr(10)) AND len(string_split({ident(name)}, {delimiter})) > {others}"
        for name in part.columns
    )
    return f"coalesce({' OR '.join(f'({test})' for test in tests)}, false)"


def unique_name(prefix: str) -> str:
    """A name for a view or table that cannot clash with those of other files or of the engine."""
    return f"__vz_{prefix}_{next(_numbers)}"


def arrow_source(con: duckdb.DuckDBPyConnection, files: Iterable[Path]) -> str:
    """Arrow files have no reader in DuckDB; each is registered as a view, which is still read in pieces."""
    views = []
    for file in files:
        view = unique_name("arrow")
        con.register(view, arrow_dataset.dataset(file, format="ipc"))
        views.append(f"SELECT *, {literal(str(file))} AS {FILE} FROM {view}")
    return "(" + " UNION ALL BY NAME ".join(views) + ")"


def number_sql(part: Part, role: str) -> str:
    column = part.column(role)
    if part.kind(role) == "integer":
        return column
    return f"nullif(try_cast({column} AS DOUBLE), 'nan'::DOUBLE)"


def text_sql(column: str) -> str:
    return f"nullif(trim({column}::VARCHAR), '')"


def key_sql(part: Part) -> str:
    """The identity of a track: the address if there is one, else the column chosen by the user. Exports know it."""
    if part.exported and part.key:
        return text_sql(ident(part.key))
    choices = [f"lower({text_sql(part.column('icao24'))})"] if "icao24" in part.roles else []
    choices += [text_sql(ident(part.key))] if part.key else []
    return f"coalesce({', '.join(choices)})" if len(choices) > 1 else choices[0]


def address_sql(part: Part) -> str:
    text = f"lower({text_sql(part.column('icao24'))})"
    return f"CASE WHEN regexp_full_match({text}, '~?[0-9a-f]{{6}}') THEN {text} END"


#: Factor to microseconds, per unit of a number that counts from 1970.
EPOCH_UNITS = {"s": 1e6, "ms": 1e3, "us": 1.0, "ns": 1e-3}

TIME_ZONE_PATTERN = r"\d{2}:\d{2}(:\d{2}([.,]\d+)?)?\s*(Z|z|UTC|GMT|[+-]\d{2}(:?\d{2})?)$"


def time_sql(part: Part, role: str) -> str:
    """Microseconds since 1970 as BIGINT, independent of the time zone of the connection. Null if not a real time."""
    column, format_ = part.column(role), part.time_formats[role]
    if format_ in EPOCH_UNITS:
        micros = f"try_cast(round(try_cast({column} AS DOUBLE) * {EPOCH_UNITS[format_]!r}) AS BIGINT)"
    elif part.kind(role) == "timestamp with zone":
        micros = f"epoch_us({column}::TIMESTAMPTZ)"
    elif part.kind(role) == "timestamp":
        micros = f"epoch_us({column}::TIMESTAMP)"
    else:
        # Casting text to TIMESTAMP would drop a zone such as +02:00 without a word, so a zone is always stated.
        zone = " || '+00'" if format_ == "text without zone" else ""
        micros = f"epoch_us(try_cast({column}{zone} AS TIMESTAMPTZ))"
    return f"CASE WHEN {micros} BETWEEN 1 AND 4102444800000000 THEN {micros} END"  # until the year 2100


def moment_sql(part: Part) -> str:
    """When the position was received. A row without that time falls back to the time of the row."""
    if "position_time" in part.roles:
        return f"coalesce({time_sql(part, 'position_time')}, {time_sql(part, 'time')})"
    return time_sql(part, "time")


def values_sql(part: Part, source: str, roles: Iterable[str], times: bool = False) -> str:
    """The numbers of a part as they are in the file, with file and track key."""
    columns = [f"{FILE} AS file", f"{key_sql(part) if part.key or 'icao24' in part.roles else 'NULL'} AS key"]
    columns += [f"{number_sql(part, role)} AS {role}" for role in roles]
    if times:
        columns.append(f"{time_sql(part, 'time')} AS time_us")
        if "position_time" in part.roles:
            columns.append(f"{time_sql(part, 'position_time')} AS position_us")
    return f"SELECT {', '.join(columns)} FROM {source}"


def rows_sql(part: Part, source: str, more: dict[str, str]) -> str:
    """The columns every position needs, plus ``more`` expressions by name."""
    columns = {
        "track_key": key_sql(part),
        MOMENT: moment_sql(part),
        "latitude": number_sql(part, "latitude"),
        "longitude": number_sql(part, "longitude"),
        **more,
    }
    return f"SELECT {', '.join(f'{sql} AS {ident(name)}' for name, sql in columns.items())} FROM {source}"


def filter_sql(options: ImportOptions) -> str:
    """Rows that can be used, inside the wanted time range and in or near the wanted area."""
    return " AND ".join([USABLE, *selection_sql(options).values()])


def selection_sql(options: ImportOptions) -> dict[str, str]:
    """The conditions of the user's selection, by the name under which the other rows are counted."""
    conditions = {}
    if options.area:
        conditions["outside_area"] = _near_area_sql(options)
    times = []
    if options.start:
        times.append(f"{MOMENT} >= {_microseconds(options.start)}")
    if options.end:
        times.append(f"{MOMENT} < {_microseconds(options.end)}")
    if times:
        conditions["outside_time"] = " AND ".join(times)
    return conditions


def _near_area_sql(options: ImportOptions) -> str:
    """In the area or so close to it that an aircraft could get there before its line is interrupted anyway.

    The engine removes the rows around the area. It has to see them, or it would draw a straight line from where an
    aircraft left the area to where it came back.
    """
    area = options.area
    margin = options.line_gap_s * options.max_speed_ms / METRES_PER_DEGREE
    south, north = area.south - margin, area.north + margin
    tests = [f"latitude BETWEEN {south!r} AND {north!r}"]
    narrowest = cos(radians(min(89.0, max(abs(south), abs(north)))))
    width = (area.east - area.west) % 360 + 2 * margin / narrowest
    if width < 360:
        west = area.west - margin / narrowest
        tests.append(f"(longitude - {west!r} + 720) % 360 <= {width!r}")
    return " AND ".join(tests)


def _microseconds(moment: dt.datetime) -> int:
    return (moment - dt.datetime(1970, 1, 1, tzinfo=dt.UTC)) // dt.timedelta(microseconds=1)


_UNIT_COLUMNS = {
    "altitude": "altitude_m",
    "geoaltitude": "geoaltitude_m",
    "groundspeed": "groundspeed_ms",
    "vertical_rate": "vertical_rate_ms",
}


def points_sql(part: Part, source: str, options: ImportOptions, types: dict[str, str]) -> str:
    """The positions of a part in the common point model. Columns the files do not have are left out."""
    more: dict[str, str] = {}
    if "icao24" in part.roles:
        more["icao24"] = address_sql(part)
    if "position_time" in part.roles:
        age = f"({time_sql(part, 'time')} - {time_sql(part, 'position_time')}) / 1e6"
        more["position_age_s"] = f"try_cast({age} AS FLOAT)"
    if "position_age" in part.roles:
        more["position_age_s"] = f"try_cast({part.column('position_age')} AS FLOAT)"
    if "gap_before" in part.roles:
        gap = f"try_cast({part.column('gap_before')} AS BOOLEAN)"
        if part.exported and "plausible" in part.kinds:  # a wrong position between two others breaks no line
            gap += " AND try_cast(plausible AS BOOLEAN)"
        more["removed_before"] = gap
    for role, name in _UNIT_COLUMNS.items():
        if role in part.roles:
            scale = factor(role, part.units[role])
            more[name] = f"try_cast({number_sql(part, role)} * {scale!r} AS FLOAT)"
    if "track" in part.roles:
        more["track"] = f"try_cast({number_sql(part, 'track')} AS FLOAT)"
    if "on_ground" in part.roles:
        more["on_ground"] = f"try_cast({part.column('on_ground')} AS BOOLEAN)"
    if "callsign" in part.roles:
        more["callsign"] = text_sql(part.column("callsign"))
    if "squawk" in part.roles:
        more["squawk"] = _squawk_sql(part)
    if "source_flight" in part.roles:
        more["source_flight"] = text_sql(part.column("source_flight"))
    for column, name in part.extras.items():
        more[name] = (
            f"try_cast({ident(column)} AS {types[name]})" if name in types and part.csv else ident(column)
        )
    return (
        f'SELECT make_timestamptz({MOMENT}) AS "timestamp", * EXCLUDE ({MOMENT}) '
        f"FROM ({rows_sql(part, source, more)}) WHERE {filter_sql(options)}"
    )


def _squawk_sql(part: Part) -> str:
    """Four octal digits. pandas turns 0021 into 21 or 21.0 on the way through a CSV file or a number column."""
    if part.kind("squawk") == "text" and not part.csv:
        return text_sql(part.column("squawk"))
    digits = f"regexp_extract(trim({part.column('squawk')}::VARCHAR), '^([0-7]{{1,4}})(\\.0)?$', 1)"
    return f"lpad(nullif({digits}, ''), 4, '0')"
