"""The reader itself: ``inspect`` and ``read``."""

from __future__ import annotations

import tempfile
from collections.abc import Hashable, Sequence
from dataclasses import replace
from pathlib import Path

import duckdb
import pyarrow as pa

from visualizair.exports.about import about_of, types_of
from visualizair.exports.files import original_sql
from visualizair.model import UNITS
from visualizair.sources.base import (
    ImportOptions,
    InputColumn,
    Inspection,
    ReadContext,
    ReaderError,
    TrackData,
)
from visualizair.sources.profiles import AIRCRAFT_ROLES, ROLES, UNIT_ROLES
from visualizair.sources.units import CHOICES, UnitChoice, Votes, choose_units, measured_unit, step_votes
from visualizair.sql import ident, literal

from .describe import (
    Choices,
    altitude_notes,
    describe_columns,
    extra_names,
    free_roles,
    key_question,
    layout_notes,
    left_out_note,
    missing_role_questions,
    names_text,
    set_origin,
    unit_notes,
    unit_questions,
)
from .files import NotATable, TableFile, UnusableTable, check_rejects, list_files, open_table, unreadable_csv
from .parts import NUMBER_ROLES, Part, map_file, merge, split
from .sql import (
    FILE,
    MOMENT,
    USABLE,
    address_sql,
    arrow_source,
    csv_source,
    filter_sql,
    parquet_source,
    points_sql,
    rows_sql,
    selection_sql,
    swallows_lines_sql,
    text_sql,
    time_sql,
    unique_name,
    values_sql,
)
from .survey import Survey

#: More unreadable lines than this share mean that something is wrong with the whole file.
MAX_LOST_LINES = 0.01
#: Name of the flag from ``swallows_lines_sql`` in the copy of a CSV file.
SWALLOWS = "__vz_swallows"


class TableReader:
    id = "tables"
    title = "Table with one row per position (CSV, Parquet, Feather)"

    def inspect(
        self, con: duckdb.DuckDBPyConnection, inputs: Sequence[Path], options: ImportOptions
    ) -> Inspection | None:
        _check_options(options)
        tables, left_out = _open_all(list_files(inputs))
        if not tables:
            _explain(left_out)
            return None
        parts, unfit = _map_all(tables, options)
        left_out += unfit
        if not parts:
            file, reason = unfit[0]
            others = f" The other {len(unfit) - 1:,} files do not fit either." if len(unfit) > 1 else ""
            raise ReaderError(f"{file}: {reason}.{others}")
        _check_columns_exist(tables, options)

        notes = layout_notes(parts, options)
        if left_out:
            notes.append(left_out_note(left_out))
        questions = missing_role_questions(parts)
        used = {file for part in parts for file in part.files}
        inspection = Inspection(
            reader=self.id,
            variant=" + ".join(dict.fromkeys(part.profile for part in parts)),
            files=[table.path for table in tables if table.path in used],
            questions=questions,
            notes=notes,
            row_estimate=sum(table.rows for table in tables if table.path in used),
        )
        set_origin(inspection, parts, options)
        if not questions:
            try:
                parts = self._survey(con, parts, options, inspection)
            except duckdb.Error as error:
                _name_damaged_file(con, parts)
                raise error
        inspection.extras = extra_names(parts)
        inspection.free_columns = list(dict.fromkeys(name for part in parts for name in part.extras))
        inspection.free_roles = free_roles(parts, inspection.questions)
        notes += altitude_notes(inspection.free_roles, inspection.free_columns)
        inspection.details["parts"] = parts
        return inspection

    def _survey(
        self,
        con: duckdb.DuckDBPyConnection,
        parts: list[Part],
        options: ImportOptions,
        inspection: Inspection,
    ) -> list[Part]:
        """Look into the files: time formats, identity, flight keys and units."""
        notes = inspection.notes
        survey = Survey(con, sum(len(part.files) for part in parts if part.csv))
        try:
            parts = [survey.load_heads(part) if part.csv else part for part in parts]
            parts = [fixed for part in parts for fixed in survey.fix_time_formats(part, notes)]
            if any(
                "without zone" in f or f == "timestamp" for part in parts for f in part.time_formats.values()
            ):
                notes.append("Times without a time zone are read as UTC.")
            parts = [fixed for part in parts for fixed in survey.without_empty_columns(part, notes)]
            settled = [survey.settle_identity(part, notes) for part in parts]
            if question := key_question(settled):
                inspection.questions.append(question)
            parts = [_check_flight_key(survey, part, options, notes) for part, _ in settled]
            votes, usual = survey.measure(
                [part for part in parts if not part.exported], len(inspection.files)
            )
        finally:
            survey.close()
        parts, choices = _assign_units(parts, votes, options)
        inspection.questions += unit_questions(parts, choices, usual)
        notes += unit_notes(choices)
        inspection.columns = describe_columns(parts, choices)
        if options.key:
            inspection.columns.append(InputColumn("track_key", options.key, evidence="set by you"))
        return parts

    def read(self, inspection: Inspection, options: ImportOptions, ctx: ReadContext) -> TrackData:
        """One query over all files, with the time range applied in it and most of the rows outside the area left out.

        ``removed_before`` stays null: whether the area cuts a track is only known after sorting whole tracks, which
        the engine does anyway. It gets the rows around the area for this.
        """
        if inspection.questions:
            raise ReaderError(
                "Answer these first: " + " ".join(question.text for question in inspection.questions)
            )
        parts = inspection.details["parts"]
        folder = Path(tempfile.mkdtemp(prefix="tables_", dir=ctx.tmp))
        readable: list[tuple[Part, str]] = []
        for i, part in enumerate(parts):
            ctx.progress(i / len(parts), f"Reading {names_text(part.files)}")
            readable.append((part, _columnar_source(part, folder / f"{i}.parquet", ctx)))
        for part, source in readable:
            if part.sampled and not part.exported:
                _confirm_units(part, source, options, ctx.con)
        _count_lost_rows(readable, options, ctx)
        types = _types_of_text(readable, ctx.con)
        points = " UNION ALL BY NAME ".join(
            points_sql(part, source, options, types) for part, source in readable
        )
        ctx.progress(1.0, "Files are ready")
        return TrackData(
            points=ctx.con.sql(points),
            extras=extra_names(parts),
            aircraft=lambda: _aircraft(readable, options, ctx.con),
            flights=lambda: _flights(readable, options, ctx.con),
            settled=all(part.exported for part in parts),
        )


def _check_options(options: ImportOptions) -> None:
    for role in options.columns:
        if role not in ROLES:
            raise ReaderError(f"columns: there is no role {role!r}. Roles are {', '.join(ROLES)}")
    for role, unit in options.units.items():
        if role not in UNIT_ROLES:
            raise ReaderError(f"units: {role!r} has no unit to set. Possible are {', '.join(UNIT_ROLES)}")
        if unit not in UNITS[UNIT_ROLES[role]]:
            raise ReaderError(
                f"units: {unit!r} is not known for {role}. Possible are {', '.join(CHOICES[role])}"
            )


def _check_columns_exist(tables: list[TableFile], options: ImportOptions) -> None:
    present = {name.lower() for table in tables for name, _ in table.columns}
    wanted = {f"columns[{role!r}]": column for role, column in options.columns.items()}
    if options.key:
        wanted["key"] = options.key
    for option, column in wanted.items():
        if column.lower() not in present:
            names = ", ".join(name for name, _ in tables[0].columns)
            raise ReaderError(f"{option}: there is no column {column!r}. {tables[0].path.name} has: {names}")


def _open_all(files: list[Path]) -> tuple[list[TableFile], list[tuple[Path, str]]]:
    """Open every file; return the tables, and the others with a reason. No table at all: nothing for this reader."""
    tables, left_out = [], []
    problems = False
    for file in files:
        try:
            table = open_table(file)
        except NotATable:
            left_out.append((file, "not a table"))
        except UnusableTable as problem:
            left_out.append((file, str(problem)))
            problems = True
        else:
            tables.append(table)
    if problems and not tables:
        file, reason = next(item for item in left_out if item[1] != "not a table")
        raise ReaderError(f"{file}: {reason}.")
    return tables, left_out


def _explain(left_out: list[tuple[Path, str]]) -> None:
    """Files that are tables by their name get a better answer than "no reader recognises them"."""
    for file, _ in left_out:
        suffixes = {suffix.lower() for suffix in file.suffixes}
        for suffix, format in ((".parquet", "Parquet"), (".feather", "Feather"), (".arrow", "Arrow")):
            if suffix in suffixes:
                raise ReaderError(
                    f"{file}: this is not a readable {format} file. It is damaged or something else"
                )
        if {".csv", ".tsv"} & suffixes:
            raise ReaderError(
                f"{file}: no table was found in it. Needed is text in UTF-8 with the names of the columns in the first "
                "line, without lines above them, separated by comma, semicolon, tab or |"
            )


def _name_damaged_file(con: duckdb.DuckDBPyConnection, parts: list[Part]) -> None:
    """After an error of DuckDB, which does not always name the file: find a Parquet file that cannot be read."""
    for file in (file for part in parts if part.format == "parquet" for file in part.files):
        try:  # the hash makes DuckDB unpack every column
            con.execute(f"SELECT bit_xor(hash(t)) FROM {parquet_source([file])} t")
        except duckdb.Error as error:
            raise ReaderError(f"{file} is damaged: {error}") from error


def _map_all(tables: list[TableFile], options: ImportOptions) -> tuple[list[Part], list[tuple[Path, str]]]:
    """Assign columns, once per distinct set of columns, because an archive has a thousand equal files."""
    known: dict[Hashable, Part | str] = {}
    parts, unfit = [], []
    for table in tables:
        shape = (table.format, table.csv, table.columns)
        if table.rows == 0:
            unfit.append((table.path, "it has no rows"))
            continue
        if shape not in known:
            try:
                known[shape] = map_file(table, options)
            except UnusableTable as problem:
                known[shape] = str(problem)
        found = known[shape]
        if isinstance(found, str):
            unfit.append((table.path, found))
        else:
            parts.append(replace(found, files=(table.path,)))
    return merge(parts), unfit


def _check_flight_key(survey: Survey, part: Part, options: ImportOptions, notes: list[str]) -> Part:
    if "source_flight" not in part.roles or "source_flight" in options.columns or part.exported:
        return part
    column = part.roles["source_flight"].column
    problem = (
        survey.flight_key_problem(part)
        if part.key or "icao24" in part.roles
        else "there is no aircraft address"
    )
    if not problem:
        notes.append(f"The column {column!r} is used to split tracks into flights.")
        return part
    notes.append(f"The column {column!r} is kept, but not used to split tracks into flights: {problem}.")
    return part.without("source_flight")


def _assign_units(
    parts: list[Part], votes: dict[str, Votes], options: ImportOptions
) -> tuple[list[Part], Choices]:
    """Choose the unit of every role in every file, and divide the parts so that each has one unit per role."""
    choices: Choices = {}
    for role in UNIT_ROLES:
        documented = {
            str(file): part.roles[role].units for part in parts if role in part.roles for file in part.files
        }
        # What the altitude really is counts here, even if the user has set another unit.
        altitudes = {
            file: measured_unit("altitude", votes.get(file, {})).unit or choice.unit
            for file, choice in choices.get("altitude", {}).items()
        }
        choices[role] = choose_units(role, documented, votes, options.units.get(role), altitudes)
        if role not in options.units:
            certain = (file for part in parts if part.exported for file in part.files)
            choices[role] |= {
                str(file): UnitChoice(documented[str(file)][0], "stated by the export")
                for file in certain
                if str(file) in documented
            }
    divided = []
    for part in parts:
        roles = [role for role in UNIT_ROLES if role in part.roles]
        for units, group in split(
            part, lambda file, roles=roles: tuple(choices[role][file].unit for role in roles)
        ):
            divided.append(replace(group, units=dict(zip(roles, units, strict=True))))
    return divided, choices


def _columnar_source(part: Part, target: Path, ctx: ReadContext) -> str:
    """A source DuckDB can scan several times at little cost. CSV is parsed once and kept as text in a Parquet file."""
    if part.format == "parquet":
        return parquet_source(part.files)
    if part.format == "arrow":
        return arrow_source(ctx.con, part.files)
    rejects = unique_name("rejects")
    wanted = (
        {mapped.column for mapped in part.roles.values()}
        | set(part.extras)
        | ({part.key} if part.key else set())
        | ({"plausible"} & part.kinds.keys() if part.exported else set())
    )
    values = [
        f"{original_sql(ident(name))} AS {ident(name)}" if part.exported else ident(name)
        for name in sorted(wanted)
    ]
    columns = ", ".join([*values, FILE, f"{swallows_lines_sql(part)} AS {SWALLOWS}"])
    try:
        ctx.con.execute(
            f"COPY (SELECT {columns} FROM {csv_source(part, part.files, rejects)}) TO {literal(str(target))} (FORMAT parquet)"
        )
    except duckdb.Error as error:
        raise unreadable_csv(names_text(part.files), error) from error
    lost, first = check_rejects(ctx.con, rejects)
    ctx.con.execute(f"DROP TABLE {rejects}; DROP TABLE {rejects}_scan")
    source = parquet_source([target], with_file=False)  # the names of the CSV files are in the data
    _check_loss(source, lost, first, ctx)
    return source


def _check_loss(source: str, lost: int, first: str, ctx: ReadContext) -> None:
    rows, swallowing = ctx.con.execute(
        f"SELECT count(*), any_value({FILE}) FILTER ({SWALLOWS}) FROM {source}"
    ).fetchall()[0]
    if swallowing:
        raise ReaderError(
            f"{swallowing}: a value holds complete lines of the table. One quote is probably missing or too many. "
            "Correct the file."
        )
    if lost:
        ctx.count("unreadable_line", lost)
        if lost > MAX_LOST_LINES * (rows + lost):
            raise ReaderError(
                f"{lost:,} of {rows + lost:,} lines cannot be read, more than {MAX_LOST_LINES:.0%}. The first is {first}"
            )
        ctx.note(f"{lost:,} lines cannot be read and were left out. The first is {first}")


def _confirm_units(part: Part, source: str, options: ImportOptions, con: duckdb.DuckDBPyConnection) -> None:
    """``inspect`` saw only the beginning of large CSV files. Check the units again with all rows."""
    roles = [role for role in part.units or {} if role not in options.units]
    for file, votes in step_votes(con, values_sql(part, source, roles), roles).items():
        for role in roles:
            seen = measured_unit(role, votes)
            if seen.conflict or seen.unit not in (None, part.units[role]):
                problem = seen.conflict or f"the values look like {seen.unit}"
                raise ReaderError(
                    f"{file}: the unit of {part.roles[role].column!r} seemed to be {part.units[role]} at the beginning, "
                    f"but in the whole file {problem}. Separate the rows by unit, or set units to use one for all."
                )


def _count_lost_rows(readable: list[tuple[Part, str]], options: ImportOptions, ctx: ReadContext) -> None:
    """Report rows that cannot be used or are not wanted, and values that cannot be read and become null."""
    for part, source in readable:
        flags = {}
        if "icao24" in part.roles:
            flags["invalid_icao24"] = (
                f"{text_sql(part.column('icao24'))} IS NOT NULL AND {address_sql(part)} IS NULL"
            )
        for role in (*NUMBER_ROLES, "on_ground"):
            if role in part.roles and part.kind(role) == "text":
                type_ = "BOOLEAN" if role == "on_ground" else "DOUBLE"
                text = text_sql(part.column(role))
                flags[f"unreadable_{role}"] = f"{text} IS NOT NULL AND try_cast({text} AS {type_}) IS NULL"
        tests = {
            "row_without_time": f"{MOMENT} IS NULL",
            "row_without_position": f"{MOMENT} IS NOT NULL AND (latitude IS NULL OR longitude IS NULL)",
            "row_without_track_key": f"{MOMENT} IS NOT NULL AND latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND track_key IS NULL",
            **_unselected(options),
            **{name: ident(name) for name in flags},
        }
        counts = ", ".join(f"count(*) FILTER ({test})" for test in tests.values())
        rows = ctx.con.execute(f"SELECT {counts} FROM ({rows_sql(part, source, flags)})").fetchall()[0]
        for name, n in zip(tests, rows, strict=True):
            if n:
                ctx.count(name, n)


def _unselected(options: ImportOptions) -> dict[str, str]:
    """Which usable rows are left out by the area or the time range; each row counts once."""
    tests, passed = {}, USABLE
    for name, condition in selection_sql(options).items():
        tests[name] = f"{passed} AND NOT ({condition})"
        passed += f" AND {condition}"
    return tests


#: Text patterns that can be turned into a type and back without a loss. 007 and 3e1234 stay text.
_TEXT_TYPES = {
    "BOOLEAN": "(?i)true|false",
    "BIGINT": r"-?(0|[1-9]\d{0,17})",
    "DOUBLE": r"-?(0|[1-9]\d*)(\.\d+)?(e-\d+)?",
}


def _types_of_text(readable: list[tuple[Part, str]], con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """Type for each extra from CSV files, chosen only if every single value fits it."""
    possible: dict[str, set[str]] = {}
    for part, source in readable:
        if not part.csv or not part.extras:
            continue
        for column, name in part.extras.items():
            tests = ", ".join(
                f"bool_and(regexp_full_match({text_sql(ident(column))}, {literal(pattern)}))"
                for pattern in _TEXT_TYPES.values()
            )
            fits = con.execute(f"SELECT {tests} FROM {source}").fetchall()[0]
            # A column without any value fits everything, so it does not limit the choice.
            types = {type_ for type_, fit in zip(_TEXT_TYPES, fits, strict=True) if fit is not False}
            possible[name] = possible.get(name, set(_TEXT_TYPES)) & types
    guessed = {
        name: next(type_ for type_ in _TEXT_TYPES if type_ in types)
        for name, types in possible.items()
        if 0 < len(types) < len(_TEXT_TYPES)
    }
    return guessed | _stated_types(readable, con)


def _stated_types(readable: list[tuple[Part, str]], con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """What exports of our own say about the types of their columns, if it holds for every value in every file."""
    stated: dict[str, set[str | None]] = {}
    for part, source in readable:
        types: dict[str, str] = {}
        if part.exported and part.csv:
            types = types_of(about_of(part.files[0].parent) or {}, part.files[0].name)
        for column, name in part.extras.items():
            type_ = types.get(column)
            if type_ is not None:
                lost = f"count(*) FILTER ({ident(column)} IS NOT NULL AND try_cast({ident(column)} AS {type_}) IS NULL)"
                if con.execute(f"SELECT {lost} FROM {source}").fetchall()[0][0]:
                    type_ = None
            stated.setdefault(name, set()).add(type_)
    return {
        name: next(iter(types)) for name, types in stated.items() if len(types) == 1 and None not in types
    }


def _aircraft(
    readable: list[tuple[Part, str]], options: ImportOptions, con: duckdb.DuckDBPyConnection
) -> pa.Table | None:
    """What the files say about each aircraft, from the rows that were imported."""
    queries = []
    for part, source in readable:
        columns = {role: text_sql(part.column(role)) for role in AIRCRAFT_ROLES if role in part.roles}
        if "emitter_category" in columns:  # other sources number the categories differently
            category = f"upper({columns['emitter_category']})"
            columns["emitter_category"] = (
                f"CASE WHEN regexp_full_match({category}, '[A-D][0-7]') THEN {category} END"
            )
        if columns:
            queries.append(f"SELECT * FROM ({rows_sql(part, source, columns)}) WHERE {filter_sql(options)}")
    if not queries:
        return None
    present = [role for role in AIRCRAFT_ROLES if any(role in part.roles for part, _ in readable)]
    return con.sql(
        f"SELECT track_key, {', '.join(f'any_value({role}) AS {role}' for role in present)} "
        f"FROM ({' UNION ALL BY NAME '.join(queries)}) GROUP BY track_key"
    ).to_arrow_table()


def _flights(
    readable: list[tuple[Part, str]], options: ImportOptions, con: duckdb.DuckDBPyConnection
) -> pa.Table | None:
    """The flights of tables that were joined with a list of flights, where every row states its flight.

    The rows themselves get no flight key: such tables often hold rows from a while before and after each flight, so
    that neighbouring flights of an aircraft overlap. The engine assigns points by time.
    """
    queries = []
    for part, source in readable:
        if part.exported:
            queries.append(_exported_flights(part, source, options))
        if "flight_start" not in part.roles:
            continue
        columns = {
            role: text_sql(part.column(role))
            for role in ("callsign", "origin", "destination")
            if role in part.roles
        }
        columns |= {"first_us": time_sql(part, "flight_start"), "last_us": time_sql(part, "flight_end")}
        queries.append(f"SELECT * FROM ({rows_sql(part, source, columns)}) WHERE {filter_sql(options)}")
    if not queries:
        return None
    rows = " UNION ALL BY NAME ".join(
        [*queries, "SELECT NULL AS callsign, NULL AS origin, NULL AS destination WHERE false"]
    )
    return con.sql(
        f"""SELECT track_key, make_timestamptz(first_us) AS start, make_timestamptz(last_us) AS "end",
            track_key || '_' || first_us // 1000000 AS source_flight,
            mode(callsign)::VARCHAR AS callsign, mode(origin)::VARCHAR AS origin, mode(destination)::VARCHAR AS destination
        FROM ({rows}) WHERE first_us <= last_us GROUP BY track_key, first_us, last_us"""
    ).to_arrow_table()


def _exported_flights(part: Part, source: str, options: ImportOptions) -> str:
    """The flights of our own export that have an airport of departure or arrival, with the time of their positions."""
    columns = {
        role: text_sql(part.column(role)) if role in part.roles else "NULL"
        for role in ("source_flight", "callsign", "origin", "destination")
    }
    return f"""
        SELECT track_key, min({MOMENT}) AS first_us, max({MOMENT}) AS last_us, mode(callsign) AS callsign,
            any_value(origin) AS origin, any_value(destination) AS destination
        FROM ({rows_sql(part, source, columns)}) WHERE {filter_sql(options)}
        GROUP BY track_key, source_flight HAVING count(origin) > 0 OR count(destination) > 0"""
