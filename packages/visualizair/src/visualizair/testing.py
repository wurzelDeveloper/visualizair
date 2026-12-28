"""Checks for readers of recordings, for the tests of whoever writes one.

    from visualizair.testing import check_reader

    def test_reader():
        assert check_reader(MyReader, "tests/sample.log") == []

A good sample has a few aircraft that climb or descend for some minutes: only then the units can be measured.
"""

from __future__ import annotations

import tempfile
import warnings
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from .ingest.inputs import PathLike, expand_paths, make_options
from .ingest.stage import check_names, register_points
from .model import AIRCRAFT_SCHEMA, POINT_SCHEMA, SOURCE_FLIGHT_SCHEMA
from .sources.base import (
    Area,
    ImportOptions,
    Inspection,
    ReadContext,
    ReaderError,
    TrackData,
    TrajectoryReader,
    as_reader,
    check_inspection,
)
from .sources.profiles import ROLES, UNIT_ROLES
from .sources.units import measured_unit, ratio_votes, step_votes
from .sql import MACROS, columns_of, ident, in_area, literal

THREADS = 4
_NUMBERS = ("FLOAT", "DOUBLE", "DECIMAL", "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "UTINYINT", "USMALLINT")
#: Arrow type in the point model -> beginnings of the DuckDB types that fit.
_FITTING_TYPES = {
    pa.string(): ("VARCHAR", "ENUM"),
    pa.float64(): _NUMBERS,
    pa.float32(): _NUMBERS,
    pa.bool_(): ("BOOLEAN",),
    pa.timestamp("us", tz="UTC"): ("TIMESTAMP WITH TIME ZONE",),
}
#: Column -> (condition that a sound value fulfils, what is expected). A few odd values are normal in recordings.
_USUAL_VALUES = {
    "altitude_m": ("altitude_m BETWEEN -500 AND 20000", "metres from -500 to 20,000"),
    "geoaltitude_m": ("geoaltitude_m BETWEEN -500 AND 20000", "metres from -500 to 20,000"),
    "groundspeed_ms": ("groundspeed_ms BETWEEN 0 AND 400", "metres per second from 0 to 400"),
    "vertical_rate_ms": ("abs(vertical_rate_ms) <= 60", "metres per second from -60 to 60"),
    "track": ("track BETWEEN 0 AND 360", "degrees from 0 to 360"),
    "position_age_s": ("position_age_s >= 0", "seconds, not negative"),
    "icao24": (
        "regexp_full_match(icao24, '~?[0-9a-f]{6}')",
        "six digits 0-9 and a-f in lower case, after ~ if not from ICAO",
    ),
    "squawk": ("regexp_full_match(squawk, '[0-7]{4}')", "a text of four digits from 0 to 7"),
}
_MAX_ODD_SHARE = 0.02
_MAX_SPEED_MS = 500


def check_reader(
    reader: TrajectoryReader | type,
    files: PathLike | Iterable[PathLike],
    *,
    rows: int | None = None,
    **options: Any,
) -> list[str]:
    """Run ``inspect`` and ``read`` of a reader and return what is wrong with it, a sentence for each mistake.

    ``files`` are samples that the reader must be able to read. ``rows`` is the number of positions in them, if you know
    it: then no row may be missing without having been reported with ``ctx.count``. ``options`` are those of an import,
    for example the answers to questions that the files leave open. Errors that the reader raises are not caught.
    """
    try:
        instance = as_reader(reader)
    except TypeError as error:
        return [f"{error}."]
    paths, settings = expand_paths(files), make_options(options)
    with tempfile.TemporaryDirectory(prefix="visualizair-check-") as folder, duckdb.connect() as con:
        con.execute(f"SET threads = {THREADS}")
        con.execute("SET TimeZone = 'UTC'")
        con.execute(f"SET temp_directory = {literal(str(Path(folder) / 'spill'))}")
        for macro in MACROS:
            con.execute(macro)
        check = _Check(instance, paths, con, Path(folder))
        check.run(settings, rows)
    if check.not_measured and not check.findings:  # otherwise the findings are the likely reason
        warnings.warn(
            f"The units of {', '.join(check.not_measured)} could not be checked. For that the sample needs aircraft that "
            "climb or descend for some minutes.",
            stacklevel=2,
        )
    return check.findings


@dataclass
class _Read:
    """What one run of ``read`` delivered. The points are in the table ``name``."""

    name: str
    data: TrackData
    rows: int
    reported: Counter[str]


@dataclass
class _Check:
    reader: TrajectoryReader
    files: list[Path]
    con: duckdb.DuckDBPyConnection
    folder: Path
    findings: list[str] = field(default_factory=list)
    not_measured: list[str] = field(default_factory=list)

    def run(self, options: ImportOptions, rows: int | None) -> None:
        self.refuses_other_files(options)
        inspection = self.inspect(options)
        if inspection is None:
            return
        read = self.read("everything", inspection, options)
        if read is None:
            return
        self.reports_missing_rows(read, rows)
        if not read.rows:
            self.findings.append("read() delivered no rows.")
            return
        self.has_usable_values(read)
        self.has_si_units(read)
        self.has_possible_tracks(read)
        self.has_sound_side_tables(read)
        self.selects_rows(read, options)

    def refuses_other_files(self, options: ImportOptions) -> None:
        other = self.folder / "other"
        other.mkdir()
        (other / "shopping.list").write_text("milk\nbread\n")
        try:
            found = self.reader.inspect(self.con, [other / "shopping.list"], options)
        except Exception as error:
            text = f"{type(error).__name__}: {error}"
            self.findings.append(f"inspect() must return None for files of another kind, but raised {text}")
        else:
            if found is not None:
                self.findings.append(
                    "inspect() must return None for files of another kind, but accepted a list of words."
                )

    def inspect(self, options: ImportOptions) -> Inspection | None:
        folders = {file if file.is_dir() else file.parent for file in self.files}
        before = {folder: sorted(folder.iterdir()) for folder in folders}
        inspection = self.reader.inspect(self.con, self.files, options)
        if before != {folder: sorted(folder.iterdir()) for folder in folders}:
            self.findings.append("inspect() must not write or delete files next to the input.")
        if inspection is None:
            self.findings.append("inspect() returned None: the reader does not recognise the sample.")
            return None
        try:
            check_inspection(self.reader, inspection)
        except ReaderError as error:
            self.findings.append(str(error))
            return None
        if inspection.reader != self.reader.id:
            self.findings.append(
                f"Inspection.reader is {inspection.reader!r}, but the id is {self.reader.id!r}."
            )
        for column in inspection.columns:
            if column.role not in (*ROLES, "timestamp", *POINT_SCHEMA.names):
                self.findings.append(
                    f"Inspection.columns: there is no role {column.role!r}. Roles are {', '.join(ROLES)}."
                )
        if inspection.questions:
            for question in inspection.questions:
                key = f"={{{question.key!r}: ...}}" if question.key else "=..."
                self.findings.append(
                    f"The sample leaves a question open: {question.text} Answer it with {question.option}{key}"
                )
            return None
        for column in inspection.columns:
            if column.role in UNIT_ROLES and not column.unit:
                self.findings.append(
                    f"Inspection.columns: {column.role} has no unit. Name it, or ask with a Question."
                )
        return inspection

    def read(self, name: str, inspection: Inspection, options: ImportOptions) -> _Read | None:
        reported: Counter[str] = Counter()
        scratch = self.folder / name
        scratch.mkdir()

        def count(rule: str, number: int) -> None:
            if not isinstance(rule, str) or not isinstance(number, int) or number < 0:
                self.findings.append(f"ctx.count({rule!r}, {number!r}) needs a name and a whole number.")
            else:
                reported[rule] += number

        def progress(fraction: float, text: str) -> None:
            if not 0 <= fraction <= 1:
                self.findings.append(f"ctx.progress got {fraction!r}, but needs a number from 0 to 1.")

        context = ReadContext(self.con, scratch, THREADS, count, progress)
        data = self.reader.read(inspection, options, context)
        failures: list[BaseException] = []
        try:
            register_points(self.con, data, failures)
            delivered = columns_of(self.con, "reader_points")
            check_names({column.lower(): column for column in delivered}, data.extras)
        except ReaderError as error:
            self.findings.append(str(error))
            return None
        if data.extras != inspection.extras:
            self.findings.append(
                f"inspect() announced the extras {inspection.extras}, but read() delivered {data.extras}."
            )
        if not self.has_right_types(delivered):
            return None
        columns = ", ".join(
            f"{ident(column)} AS {column.lower()}"
            for column in delivered
            if column.lower() in POINT_SCHEMA.names
        )
        missing = "".join(
            f", NULL::{_FITTING_TYPES[f.type][0]} AS {f.name}"
            for f in POINT_SCHEMA
            if f.name not in {column.lower() for column in delivered}
        )
        try:
            self.con.execute(f"CREATE TABLE {name} AS SELECT {columns}{missing} FROM reader_points")
        except duckdb.Error:
            if failures:
                raise failures[0] from None
            raise
        rows = self.con.execute(f"SELECT count(*) FROM {name}").fetchall()[0][0]
        return _Read(name, data, rows, reported)

    def has_right_types(self, delivered: dict[str, str]) -> bool:
        wrong = []
        for column, kind in delivered.items():
            if column.lower() not in POINT_SCHEMA.names:
                continue
            wanted = POINT_SCHEMA.field(column.lower()).type
            if not kind.startswith(_FITTING_TYPES[wanted]):
                wrong.append(f"The column {column} has the type {kind}, but must be {wanted}.")
        self.findings += wrong
        return not wrong

    def reports_missing_rows(self, read: _Read, rows: int | None) -> None:
        if rows is None:
            return
        if read.rows > rows:
            self.findings.append(
                f"read() delivered {read.rows:,} rows, more than the {rows:,} in the sample."
            )
        missing, reported = rows - read.rows, read.reported.total()
        if missing > reported:
            self.findings.append(
                f"{missing:,} of {rows:,} rows are missing, but only {reported:,} were reported with ctx.count."
            )

    def has_usable_values(self, read: _Read) -> None:
        for name, condition, expected in (
            ("track_key", "nullif(trim(track_key), '') IS NOT NULL", "a text that identifies the aircraft"),
            (
                "timestamp",
                "timestamp BETWEEN TIMESTAMPTZ '2000-01-01 00:00:00+00' AND TIMESTAMPTZ '2100-01-01 00:00:00+00'",
                "a time after 2000",
            ),
            ("latitude", "latitude BETWEEN -90 AND 90", "degrees from -90 to 90"),
            ("longitude", "longitude BETWEEN -180 AND 180", "degrees from -180 to 180"),
        ):
            # The engine drops and counts such rows, so some of them are allowed; most of a sample is not.
            wrong, example = self._odd(read, f"NOT coalesce({condition}, false)", name)
            if wrong > read.rows / 2:
                self.findings.append(
                    f"{name} is unusable in {wrong:,} of {read.rows:,} rows, for example {example}. Expected is {expected}."
                )
        for name, (condition, expected) in _USUAL_VALUES.items():
            wrong, example = self._odd(read, f"NOT ({condition})", name)
            if wrong > _MAX_ODD_SHARE * read.rows:
                self.findings.append(
                    f"{name} has unusual values in {wrong:,} of {read.rows:,} rows, for example {example}. Expected is {expected}."
                )

    def _odd(self, read: _Read, condition: str, column: str) -> tuple[int, str]:
        rows, example = self.con.execute(
            f"SELECT count(*), any_value({column})::VARCHAR FROM {read.name} WHERE {condition}"
        ).fetchall()[0]
        return rows, repr(example) if example else "a missing value"

    def has_si_units(self, read: _Read) -> None:
        """Measure the units with the movement of the aircraft, as the reader for tables does."""
        roles = {role: f"{role}_{'m' if kind == 'length' else 'ms'}" for role, kind in UNIT_ROLES.items()}
        values = ", ".join(f"{column} AS {role}" for role, column in roles.items())
        self.con.execute(f"""
            CREATE OR REPLACE TABLE unit_sample AS
            SELECT 'sample' AS file, track_key AS key, epoch_us(timestamp) AS time_us, latitude, longitude, {values}
            FROM {read.name} WHERE NOT coalesce(on_ground, false)""")
        votes = ratio_votes(self.con, "unit_sample").get("sample", {})
        votes |= step_votes(self.con, "FROM unit_sample", list(roles)).get("sample", {})
        present = self.con.execute(
            f"SELECT {', '.join(f'count({column})' for column in roles.values())} FROM {read.name}"
        ).fetchall()[0]
        for (role, column), values_present in zip(roles.items(), present, strict=True):
            wanted = "m" if column.endswith("_m") else "m/s"
            seen = measured_unit(role, votes, "m")
            if seen.conflict:
                self.findings.append(f"{column} must be in {wanted} for all aircraft, but {seen.conflict}.")
            elif seen.unit and seen.unit != wanted:
                self.findings.append(
                    f"{column} must be in {wanted}, but the values look like {seen.unit}: {seen.how}."
                )
            elif values_present and not seen.unit:
                self.not_measured.append(column)

    def has_possible_tracks(self, read: _Read) -> None:
        steps, jumps, turned, moves = self.con.execute(f"""
            WITH steps AS (
                SELECT *, lag(latitude) OVER flight AS lat1, lag(longitude) OVER flight AS lon1,
                    epoch(timestamp - lag(timestamp) OVER flight) AS seconds
                FROM {read.name} WINDOW flight AS (PARTITION BY track_key ORDER BY timestamp)
            ), moves AS (
                SELECT track, seconds, distance_m(lat1, lon1, latitude, longitude) AS metres,
                    course_deg(lat1, lon1, latitude, longitude) AS course
                FROM steps WHERE seconds > 0
            )
            SELECT count(*), count(*) FILTER (metres > 1000 AND metres / seconds > {_MAX_SPEED_MS}),
                count(*) FILTER (metres > 100 AND seconds < 60 AND abs((track - course + 540) % 360 - 180) > 45),
                count(*) FILTER (metres > 100 AND seconds < 60 AND track IS NOT NULL)
            FROM moves""").fetchall()[0]
        if not steps:
            self.findings.append(
                "Every track_key has only one point. It must be the same for all points of an aircraft."
            )
        if jumps > _MAX_ODD_SHARE * steps:
            self.findings.append(
                f"{jumps:,} of {steps:,} steps are faster than {_MAX_SPEED_MS} m/s. Perhaps track_key does not tell the "
                "aircraft apart, or latitude, longitude or time is not right."
            )
        elif turned > moves / 4:
            self.findings.append(
                f"track does not fit the movement in {turned:,} of {moves:,} steps. It must be the direction over ground in "
                "degrees, clockwise from north; leave a heading out."
            )

    def has_sound_side_tables(self, read: _Read) -> None:
        for name, schema in (("aircraft", AIRCRAFT_SCHEMA), ("flights", SOURCE_FLIGHT_SCHEMA)):
            table = getattr(read.data, name)()
            if table is None:
                continue
            if not isinstance(table, pa.Table):
                self.findings.append(
                    f"{name}() must return a pyarrow Table or None, not {type(table).__name__}."
                )
                continue
            unknown = [column for column in table.column_names if column not in schema.names]
            missing = [f.name for f in schema if not f.nullable and f.name not in table.column_names]
            if unknown or missing:
                problem = (
                    f"has the unknown columns {', '.join(unknown)}"
                    if unknown
                    else f"lacks {', '.join(missing)}"
                )
                self.findings.append(
                    f"The table of {name}() {problem}. Possible are {', '.join(schema.names)}."
                )
                continue
            self.con.register("side_table", table)
            strange = self.con.execute(
                f"""SELECT count(DISTINCT track_key) FROM side_table
                    WHERE track_key IS NULL OR track_key NOT IN (SELECT track_key FROM {read.name} WHERE track_key IS NOT NULL)"""
            ).fetchall()[0][0]
            self.con.unregister("side_table")
            if strange:
                self.findings.append(
                    f"The table of {name}() has {strange:,} values of track_key that no point has."
                )

    def selects_rows(self, read: _Read, options: ImportOptions) -> None:
        """Repeat the import with a part of the area and of the time. Nothing inside may be missing."""
        if options.area is None and (area := self._area_that_cuts(read)):
            self.selects(read, "area", in_area(area), options.model_copy(update={"area": area}))
        start, end = self.con.execute(
            f"SELECT quantile_disc(timestamp, 0.25), quantile_disc(timestamp, 0.75) FROM {read.name}"
        ).fetchall()[0]
        if options.start is None and options.end is None and start is not None and start < end:
            inside = f"timestamp >= {literal(start)} AND timestamp < {literal(end)}"
            self.selects(read, "time", inside, options.model_copy(update={"start": start, "end": end}))

    def _area_that_cuts(self, read: _Read) -> Area | None:
        """Most of the sample, ending in the middle of its longest track, across the direction of that."""
        found = self.con.execute(f"""
            WITH usable AS (
                FROM {read.name} WHERE latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
            ), longest AS (
                SELECT min(longitude) AS west, median(longitude) AS x, max(longitude) AS east,
                    min(latitude) AS south, median(latitude) AS y, max(latitude) AS north
                FROM usable GROUP BY track_key ORDER BY north - south + east - west DESC, track_key LIMIT 1
            ), usual AS (
                SELECT quantile_cont(longitude, 0.05) AS west, quantile_cont(longitude, 0.95) AS east,
                    quantile_cont(latitude, 0.05) AS south, quantile_cont(latitude, 0.95) AS north
                FROM usable
            )
            SELECT least(l.west, u.west), least(l.south, u.south),
                CASE WHEN l.east - l.west > l.north - l.south THEN l.x ELSE greatest(l.east, u.east) END,
                CASE WHEN l.east - l.west > l.north - l.south THEN greatest(l.north, u.north) ELSE l.y END
            FROM longest l, usual u""").fetchall()
        if not found or found[0][1] >= found[0][3]:
            return None  # nothing moves
        return Area(**dict(zip(("west", "south", "east", "north"), found[0], strict=True)))

    def selects(self, everything: _Read, what: str, inside: str, options: ImportOptions) -> None:
        inspection = self.inspect(options)
        part = inspection and self.read(what, inspection, options)
        if not part:
            return
        wanted, found = self.con.execute(f"""
            SELECT (SELECT count(*) FROM {everything.name} WHERE {inside}),
                (SELECT count(*) FROM {part.name} WHERE {inside})""").fetchall()[0]
        if wanted != found:
            self.findings.append(
                f"With a limit of the {what}, read() delivered {found:,} rows inside it, but without the limit {wanted:,}."
            )
        missing = everything.rows - part.rows
        reported = (part.reported - everything.reported).total()
        if missing > reported:
            self.findings.append(
                f"With a limit of the {what}, read() left out {missing:,} rows, but reported only {reported:,} with ctx.count."
            )
        if what == "area" and (cut := self._unmarked_cuts(everything, part, inside)):
            self.findings.append(
                f"With a limit of the area, {cut:,} tracks were cut without a mark. Set removed_before in the first row "
                "after the rows that were left out."
            )

    def _unmarked_cuts(self, everything: _Read, part: _Read, inside: str) -> int:
        """Rows left out between two that lie inside, with nothing that tells the engine so."""
        return self.con.execute(f"""
            WITH left_out AS (
                SELECT track_key, timestamp FROM {everything.name} ANTI JOIN {part.name} USING (track_key, timestamp)
            ), kept AS (
                SELECT track_key, timestamp, {inside} AS inside, coalesce(removed_before, false) AS marked,
                    lag(timestamp) OVER flight AS before, lag({inside}) OVER flight AS inside_before
                FROM {part.name} WINDOW flight AS (PARTITION BY track_key ORDER BY timestamp)
            )
            SELECT count(DISTINCT track_key) FROM kept
            WHERE inside AND inside_before AND NOT marked AND EXISTS (
                FROM left_out WHERE left_out.track_key = kept.track_key
                    AND left_out.timestamp > kept.before AND left_out.timestamp < kept.timestamp)""").fetchall()[
            0
        ][0]
