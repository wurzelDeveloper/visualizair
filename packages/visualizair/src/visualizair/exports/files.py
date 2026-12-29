"""Write tables as Parquet, CSV and GeoJSON, chunk after chunk, so that the memory does not grow with the export."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .. import patient
from ..plugins.tables import plain_value
from ..sql import columns_of, ident, literal
from .geometry import geometry_sql

#: Rows per row group of a Parquet file.
_BATCH = 122_880
#: A spreadsheet runs a text that begins with one of these as a formula.
_RUNS = ("=", "+", "-", "@", "\t", "\r")
_FORMULA = f"({', '.join(f'chr({ord(sign)})' for sign in _RUNS)})"


class Sink(Protocol):
    """A file that takes the result of one query after the other. All have the same columns."""

    def add(self, query: str) -> None: ...

    def close(self) -> None: ...


class ParquetFile:
    def __init__(self, con: duckdb.DuckDBPyConnection, file: Path, check: Callable[[], None]):
        """``check`` is called now and then and raises if the user has cancelled."""
        self._con, self._check = con, check
        self._stream = file.open("wb")
        self._writer: pq.ParquetWriter | None = None

    def add(self, query: str) -> None:
        reader = self._con.sql(query).to_arrow_reader(_BATCH)
        for batch in reader:
            self._write(reader.schema, batch)
            self._check()
        if self._writer is None:  # a file without rows has its columns too
            self._write(reader.schema, None)

    def _write(self, schema: pa.Schema, batch: pa.RecordBatch | None) -> None:
        if self._writer is None:
            # A list of the values that occur makes texts and measurements small. Every position is another one.
            repeating = [field.name for field in schema if field.name not in ("latitude", "longitude")]
            self._writer = pq.ParquetWriter(
                self._stream, schema, compression="zstd", use_dictionary=repeating
            )
        if batch is not None and len(batch):
            self._writer.write_batch(batch)

    def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
        self._stream.close()


class CsvFile:
    """UTF-8, commas, names in the first line, times in ISO 8601 with Z."""

    def __init__(self, con: duckdb.DuckDBPyConnection, file: Path, check: Callable[[], None]):
        self._con, self._check = con, check
        self._stream = file.open("wb")
        self._part = file.with_name(f"{file.name}.part")
        self._is_empty = True

    def add(self, query: str) -> None:
        self._con.execute(
            f"COPY ({readable(self._con, query, neutral=True)}) TO {literal(str(self._part))}"
            f" (FORMAT csv, HEADER {self._is_empty})"
        )
        self._is_empty = False
        self._check()
        with self._part.open("rb") as part:
            shutil.copyfileobj(part, self._stream, 1 << 22)
        patient.unlink(self._part)

    def close(self) -> None:
        self._stream.close()


class GeoJsonFile:
    """One feature per flight and line. ``add`` takes the flights, and the positions that become their lines."""

    def __init__(self, con: duckdb.DuckDBPyConnection, file: Path, check: Callable[[], None]):
        self._con, self._check = con, check
        self._stream = file.open("w", encoding="utf-8", newline="\n")
        self._stream.write('{"type": "FeatureCollection", "features": [')
        self._separator = "\n"
        #: Positions that make no line, see ``geometry_sql``.
        self.left_out = 0

    def add(self, flights: str, positions: str) -> None:
        lines = {}
        for flight, type_, coordinates, left_out in self._con.execute(geometry_sql(positions)).fetchall():
            lines[flight] = f'{{"type": "{type_}", "coordinates": {coordinates}}}'
            self.left_out += left_out
        for row in self._con.sql(readable(self._con, flights)).to_arrow_table().to_pylist():
            self._check()
            properties = json.dumps(plain_value(row), ensure_ascii=False, allow_nan=False)
            flight = row["flight_id"]
            self._stream.write(
                f'{self._separator}{{"type": "Feature", "id": {flight}, "properties": {properties},'
                f' "geometry": {lines.pop(flight, "null")}}}'
            )
            self._separator = ",\n"

    def close(self) -> None:
        self._stream.write("\n]}\n")
        self._stream.close()


def readable(con: duckdb.DuckDBPyConnection, query: str, neutral: bool = False) -> str:
    """The query with values as they should stand in a text file.

    Times get the same number of digits in every row, because many programs guess the format from the first one. 32 bit
    numbers become the shortest ones that mean the same. ``neutral``: a text that a spreadsheet would run gets an
    apostrophe in front, and so does one that already has apostrophes there, so that it can be taken away again.
    """
    changed = []
    for name, type_ in columns_of(con, f"({query})").items():
        column = ident(name)
        if type_.startswith("TIMESTAMP"):
            has_zone = type_.startswith(("TIMESTAMP WITH", "TIMESTAMPTZ"))
            moment, end = (f"{column} AT TIME ZONE 'UTC'", "Z") if has_zone else (column, "")
            digits = "%n" if type_.endswith("_NS") else "%f"  # nano- or microseconds
            value = f"strftime({moment}, '%Y-%m-%dT%H:%M:%S.{digits}{end}')"
        elif type_ in ("TIME", "TIME_NS"):
            value = f"{column}::VARCHAR"
        elif type_ == "FLOAT" and not neutral:  # CSV has the short ones by itself
            value = f"{column}::VARCHAR::DOUBLE"
        elif type_ == "VARCHAR" and neutral:
            value = f"CASE WHEN left(ltrim({column}, ''''), 1) IN {_FORMULA} THEN '''' || {column} ELSE {column} END"
        else:
            continue
        changed.append(f"{value} AS {column}")
    return f"SELECT * REPLACE ({', '.join(changed)}) FROM ({query})" if changed else query


def neutral_name(name: str) -> str:
    """The name of a column in the first line of a CSV file, by the same rule."""
    return f"'{name}" if name.lstrip("'")[:1] in _RUNS else name


def original_name(name: str) -> str:
    return name[1:] if name[:1] == "'" and name.lstrip("'")[:1] in _RUNS else name


def original_sql(column: str) -> str:
    """The text of a CSV file before ``readable`` made it neutral."""
    return f"CASE WHEN left({column}, 1) = '''' AND left(ltrim({column}, ''''), 1) IN {_FORMULA} THEN {column}[2:] ELSE {column} END"
