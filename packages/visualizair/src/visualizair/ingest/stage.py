"""First step: write what the readers deliver to Parquet, in the common column order, cut into buckets of tracks.

Rows that will not be kept are only marked with the rule that removes them. They may carry a flight boundary, which
must move on to the next row that is kept.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from difflib import get_close_matches
from itertools import zip_longest
from pathlib import Path

import duckdb
import pyarrow as pa

from ..dataset import RESERVED_COLUMNS
from ..disk import files_like
from ..model import AIRCRAFT_SCHEMA, POINT_SCHEMA, REQUIRED, SOURCE_FLIGHT_SCHEMA
from ..sources.base import ImportOptions, Inspection, ReaderError, TrackData
from ..sql import columns_of, ident, in_area, is_disk_full, literal, parquet

#: All rows of one track are in one bucket, so buckets can be worked on one after the other in limited memory.
BUCKETS = 64
#: Why a row is removed, in the order of testing. A row is counted under the first rule that applies.
REMOVAL_RULES = ("required_value_missing", "out_of_range", "outside_time", "outside_area", "position_too_old")
OUTSIDE_AREA = REMOVAL_RULES.index("outside_area")

#: DuckDB errors that are not caused by the content of the input: too little memory, or a mistake in our own SQL.
_NOT_THE_INPUT = (
    duckdb.OutOfMemoryException,
    duckdb.BinderException,
    duckdb.CatalogException,
    duckdb.ParserException,
    duckdb.InternalException,
)
_DUCKDB_TYPES = {
    pa.string(): "VARCHAR",
    pa.float64(): "DOUBLE",
    pa.float32(): "FLOAT",
    pa.bool_(): "BOOLEAN",
    pa.timestamp("us", tz="UTC"): "TIMESTAMPTZ",
}


@dataclass(frozen=True)
class Extra:
    """A further column of the input. Inside the import it has a neutral name that cannot clash with ours."""

    column: str  # name during the import
    name: str  # name in the dataset
    type: str


@dataclass
class Group:
    """The input files of one folder, which are assumed to cover one area."""

    name: str
    inspection: Inspection


@dataclass
class Stage:
    """The staged input of all groups."""

    con: duckdb.DuckDBPyConnection
    folder: Path
    options: ImportOptions
    names: dict[str, str] = field(default_factory=dict)  # lower-case name of an extra column -> column
    labels: dict[str, str] = field(default_factory=dict)  # column -> name as first seen
    aircraft: list[pa.Table] = field(default_factory=list)
    flights: list[pa.Table] = field(default_factory=list)
    settled: list[int] = field(default_factory=list)  # numbers of groups, see TrackData

    def add(self, number: int, data: TrackData) -> None:
        """Consume the output of a reader for input group ``number``."""
        failures: list[BaseException] = []
        register_points(self.con, data, failures)
        if data.settled:
            self.settled.append(number)
        target = self.folder / f"group={number}"
        try:
            self.con.execute(
                f"COPY ({self._select(number, data.extras)}) TO {literal(str(target))}"
                " (FORMAT parquet, COMPRESSION lz4_raw, PARTITION_BY (bucket))"
            )
        except duckdb.Error as error:
            if failures:
                raise failures[0] from None
            if isinstance(error, _NOT_THE_INPUT) or is_disk_full(error, self.folder):
                raise
            raise ReaderError(f"Reading the input failed: {error}") from error
        for tables, table, schema in (
            (self.aircraft, data.aircraft(), AIRCRAFT_SCHEMA),
            (self.flights, data.flights(), SOURCE_FLIGHT_SCHEMA),
        ):
            if table is not None:
                tables.append(_conform(table, schema))

    def _select(self, number: int, extras: list[str]) -> str:
        delivered = {name.lower(): name for name in columns_of(self.con, "reader_points")}
        check_names(delivered, extras)
        values = [f"{_canonical(f, delivered.get(f.name))} AS {f.name}" for f in POINT_SCHEMA]
        values += [f"{ident(name)} AS {self._extra_column(name)}" for name in extras]
        return f"""
            SELECT *, {_removal_rule(self.options)} AS removed_by,
                {number}::UTINYINT AS input_group,
                hash(coalesce(track_key, '')) % {BUCKETS} AS bucket
            FROM (SELECT {", ".join(values)} FROM reader_points)"""

    def _extra_column(self, name: str) -> str:
        column = self.names.setdefault(name.lower(), f"x{len(self.names)}")
        self.labels.setdefault(column, name)
        return column

    def bucket_files(self, bucket: int) -> list[Path]:
        return files_like(self.folder, f"group=*/bucket={bucket}/*.parquet")

    def usable_rows(self) -> int:
        return self._rows_per_rule().get(None, 0)

    def _rows_per_rule(self) -> dict[int | None, int]:
        """Rows by the number of the rule that removes them; the usable ones under None."""
        if not files_like(self.folder, "group=*/bucket=*/*.parquet"):
            return {}
        return dict(
            self.con.execute(f"SELECT removed_by, count(*) FROM {self.files()} GROUP BY ALL").fetchall()
        )

    def files(self) -> str:
        """All staged rows, as a table function call; there must be some."""
        return parquet(files_like(self.folder, "group=*/bucket=*/*.parquet"), union_by_name=True)

    def extras(self) -> list[Extra]:
        """Further columns with the type that fits all groups and a name that is free in the dataset."""
        self._check_types()
        types = columns_of(self.con, self.files())
        taken = set(RESERVED_COLUMNS)
        extras = []
        for column, name in self.labels.items():
            while name.lower() in taken:
                name += "_source"
            taken.add(name.lower())
            extras.append(Extra(column, name, types[column]))
        return extras

    def _check_types(self) -> None:
        """Numbers and text can be stored together as text, but not, for example, numbers and lists."""
        files = [files_like(group, "bucket=*/*.parquet") for group in sorted(self.folder.glob("group=*"))]
        first_files = [of_group[0] for of_group in files if of_group]
        types = [columns_of(self.con, parquet([file])) for file in first_files]
        for column, name in self.labels.items():
            found = {own[column] for own in types if column in own}
            if len(found) < 2:
                continue
            try:
                self.con.execute(
                    f"SELECT count(hash({column})) FROM {parquet(first_files, union_by_name=True)}"
                )
            except duckdb.ConversionException as error:
                raise ReaderError(
                    f"The column {name!r} has types in the input folders that do not go together: "
                    f"{', '.join(sorted(found))}. Import the folders separately, or rename the column in one of them."
                ) from error

    def removed(self) -> Counter[str]:
        """Rows per removal rule, zeros included."""
        found = {REMOVAL_RULES[rule]: n for rule, n in self._rows_per_rule().items() if rule is not None}
        return Counter(dict.fromkeys(REMOVAL_RULES, 0) | found)

    def batches(self, max_rows: int) -> list[tuple[int, list[Path]]]:
        """Buckets put together to batches of at most ``max_rows`` rows, as (rows, files)."""
        batches: list[tuple[int, list[Path]]] = []
        for bucket in range(BUCKETS):
            files = self.bucket_files(bucket)
            if not files:
                continue
            rows = self.con.execute(f"SELECT count(*) FROM {parquet(files)}").fetchall()[0][0]
            if batches and batches[-1][0] + rows <= max_rows:
                batches[-1] = (batches[-1][0] + rows, batches[-1][1] + files)
            else:
                batches.append((rows, files))
        return batches


def inspect_groups(
    reader, con, inspection: Inspection, folders: dict[str, list[Path]], options
) -> list[Group]:
    """One inspection per input folder, because units and columns may differ between them."""
    if len(folders) == 1:
        return [Group(next(iter(folders)), inspection)]
    groups = []
    for name, files in folders.items():
        own = reader.inspect(con, files, options)
        if own is None:
            raise ReaderError(
                f"The reader {reader.id!r} recognises the input as a whole, but not the folder {name}"
            )
        groups.append(Group(name, own))
    return groups


def register_points(con: duckdb.DuckDBPyConnection, data: TrackData, failures: list[BaseException]) -> None:
    """Make the rows of a reader available as ``reader_points``."""
    points = data.points if isinstance(data, TrackData) else None
    if isinstance(points, pa.Table):
        points = points.to_reader()
    if isinstance(points, pa.RecordBatchReader):
        con.register("reader_points", _noting_failures(points, failures))
        return
    if not isinstance(points, duckdb.DuckDBPyRelation):
        returned = data if points is None else points
        raise ReaderError(
            "The reader has an error: read() must return TrackData with points that are a pyarrow RecordBatchReader, "
            f"a pyarrow Table or a relation made with ctx.con, not {type(returned).__name__}"
        )
    points.create_view("reader_points", replace=True)
    try:
        columns_of(con, "reader_points")
    except duckdb.CatalogException as error:
        raise ReaderError(
            "The reader has an error: its points are a relation of another DuckDB connection. Use ctx.con in read()"
        ) from error


def check_names(delivered: dict[str, str], extras: list[str]) -> None:
    """Without this, a misspelt optional column would be lost without a word. ``delivered`` has lower-case keys."""
    if missing := [name for name in (*REQUIRED, *extras) if name.lower() not in delivered]:
        raise ReaderError(f"The reader did not deliver the columns {', '.join(missing)}")
    known = {*POINT_SCHEMA.names, *(name.lower() for name in extras)}
    for name in delivered.keys() - known:
        similar = get_close_matches(name, POINT_SCHEMA.names, 1)
        raise ReaderError(
            f"The reader delivered the column {delivered[name]!r}, which is neither in the point model nor in extras."
            + (f" Did you mean {similar[0]!r}?" if similar else "")
        )


def _noting_failures(stream: pa.RecordBatchReader, failures: list[BaseException]) -> pa.RecordBatchReader:
    """The same stream, remembering what goes wrong in the reader: DuckDB turns it into an error of its own.

    DuckDB also reads the columns by position, so batches that differ from the announced schema would end up in wrong
    columns, or crash Python.
    """
    announced = list(zip(stream.schema.names, stream.schema.types, strict=True))

    def batches() -> Iterator[pa.RecordBatch]:
        try:
            for batch in stream:
                found = list(zip(batch.schema.names, batch.schema.types, strict=True))
                if found != announced:
                    first = next((a, f) for a, f in zip_longest(announced, found) if a != f)
                    raise ReaderError(
                        "The reader has an error: a batch does not have the columns of the schema. Expected was "
                        f"{_column_text(first[0])}, but found was {_column_text(first[1])}"
                    )
                yield batch
        except GeneratorExit:
            raise
        except BaseException as error:  # also Ctrl+C, which can arrive while the reader is at work
            failures.append(error)
            raise

    return pa.RecordBatchReader.from_batches(stream.schema, batches())


def _column_text(column: tuple[str, pa.DataType] | None) -> str:
    return f"{column[0]!r} ({column[1]})" if column else "nothing"


def _canonical(schema_field: pa.Field, column: str | None) -> str:
    """The value of one column of the point model. Not-a-number becomes null, since it would spoil every maximum."""
    kind = _DUCKDB_TYPES[schema_field.type]
    if column is None:
        return f"NULL::{kind}"
    value = f"{ident(column)}::{kind}"
    if kind in ("FLOAT", "DOUBLE"):
        return f"CASE WHEN isfinite({value}) THEN {value} END"
    if kind == "VARCHAR":
        return f"nullif(trim({value}), '')"
    return value


def _removal_rule(options: ImportOptions) -> str:
    """SQL for the number of the first removal rule that applies, or null."""
    outside_time = [
        f"timestamp {operator} {literal(value)}"
        for operator, value in (("<", options.start), (">=", options.end))
        if value is not None
    ]
    conditions = (
        " OR ".join(f"{name} IS NULL" for name in REQUIRED),
        "latitude NOT BETWEEN -90 AND 90 OR longitude NOT BETWEEN -180 AND 180 "
        "OR timestamp NOT BETWEEN TIMESTAMPTZ '2000-01-01 00:00:00+00' AND TIMESTAMPTZ '2100-01-01 00:00:00+00'",
        " OR ".join(outside_time) or "false",
        f"NOT {in_area(options.area)}" if options.area else "false",
        f"coalesce(position_age_s > {options.max_position_age_s!r}, false)",  # an unknown age is no reason
    )
    cases = " ".join(f"WHEN {condition} THEN {number}" for number, condition in enumerate(conditions))
    return f"(CASE {cases} END)::UTINYINT"


def _conform(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """The columns of ``schema`` in its order; missing ones are null."""
    columns = [
        table[f.name].cast(f.type) if f.name in table.column_names else pa.nulls(len(table), f.type)
        for f in schema
    ]
    return pa.table(columns, schema=schema)
