"""Recognise and open table files: format, column names and kinds, number of rows."""

from __future__ import annotations

import csv
import gzip
import io
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from pyarrow import dataset as arrow_dataset

from visualizair.disk import files_in, is_hidden
from visualizair.exports.about import LABELS, about_of, positions_of
from visualizair.sources.base import ReaderError

#: Documented column order of OpenSky's state vectors, for exports of the Trino command line, which have no header.
STATE_VECTOR_COLUMNS = (
    "time icao24 lat lon velocity heading vertrate callsign onground alert spi squawk baroaltitude geoaltitude "
    "lastposupdate lastcontact serials hour"
).split()


class NotATable(Exception):
    """The file is something else. Another reader may want it."""


class UnusableTable(Exception):
    """The file is a table, but cannot be read as positions. The message completes "<file>: ..."."""


@dataclass(frozen=True)
class CsvFormat:
    delimiter: str
    has_header: bool
    gzipped: bool


@dataclass(frozen=True)
class TableFile:
    path: Path
    format: str  # "parquet", "arrow" or "csv"
    columns: tuple[tuple[str, str], ...]  # name and kind, see _kind
    rows: int
    csv: CsvFormat | None = None


def list_files(inputs: Iterable[Path]) -> list[Path]:
    """The given files, and all files in given folders, without duplicates."""
    found: list[Path] = []
    for path in map(Path, inputs):
        if path.is_dir():
            inside = [p for p in files_in(path) if not is_hidden(p)]
            inside = [p for p in inside if not any(s.startswith(".") for s in p.relative_to(path).parts)]
            found += _without_companions(inside)
        elif path.is_file():
            found.append(path)
        else:
            raise ReaderError(f"{path} does not exist")
    return list(dict.fromkeys(found))


def _without_companions(files: list[Path]) -> list[Path]:
    """Of our own exports only the file with the positions. The list of flights beside it is made again from them."""
    exports, labels = {}, set()
    for folder in {file.parent for file in files}:
        if (about := about_of(folder)) is not None:
            exports[folder] = positions_of(folder)
            if about.get("labels"):
                labels.add(folder / LABELS)
    files = [file for file in files if labels.isdisjoint(file.parents)]
    for folder, positions in exports.items():
        if positions is None:
            raise ReaderError(
                f"{folder} is an export of visualizAIR without a table of positions, so it cannot be imported. Export again as "
                "parquet or csv, with positions."
            )
    return [file for file in files if file.parent not in exports or file == exports[file.parent]]


_OTHER_FORMATS = (
    (
        b"PK\x03\x04",
        "it is a zip file. Unpack it and import the folder. If it is an Excel table, save it as CSV",
    ),
    (b"\x28\xb5\x2f\xfd", "it is compressed with zstd. Decompress it first, or use gzip"),
    (b"BZh", "it is compressed with bzip2. Decompress it first, or use gzip"),
    (b"\xfd7zXZ", "it is compressed with xz. Decompress it first, or use gzip"),
    (b"\x89HDF", "HDF5 is not supported. Convert it: pandas.read_hdf(...).to_parquet('file.parquet')"),
    (b"FEA1", "it is Feather version 1. Convert it: pandas.read_feather(...).to_parquet('file.parquet')"),
    (b"\xff\xff\xff\xff", "it is an Arrow stream. Save it as a Feather or Parquet file"),
)


def open_table(path: Path) -> TableFile:
    """Recognise the format by the first bytes, because suffixes lie: pyopensky names Parquet files .parquet.gz."""
    with path.open("rb") as file:
        head = file.read(1 << 16)
    if not head:
        raise UnusableTable("the file is empty")
    if head.startswith(b"PAR1"):
        return _open_parquet(path)
    if head.startswith(b"ARROW1"):
        return _open_arrow(path)
    for magic, problem in _OTHER_FORMATS:
        if head.startswith(magic):
            raise UnusableTable(problem)
    gzipped = head.startswith(b"\x1f\x8b")
    if gzipped:
        try:
            with gzip.open(path) as file:
                head = file.read(1 << 16)
        except (OSError, EOFError) as error:
            raise ReaderError(f"{path} is damaged: {error}") from error
    if head[:1] == b"\x80" and head[1:2] in b"\x02\x03\x04\x05":
        raise ReaderError(
            f"{path} is a pickle file. Opening one runs any code hidden in it, so it is not read here. If you trust "
            "the file, convert it once in Python: pandas.read_pickle('file.pkl').to_parquet('file.parquet')"
        )
    return _open_csv(path, head, gzipped)


def _open_parquet(path: Path) -> TableFile:
    try:
        metadata = pq.read_metadata(path)
        schema = metadata.schema.to_arrow_schema()
    except (pa.ArrowException, OSError) as error:
        raise ReaderError(f"{path} is damaged or incomplete: {error}") from error
    return TableFile(path, "parquet", _arrow_columns(schema), metadata.num_rows)


def _open_arrow(path: Path) -> TableFile:
    try:
        table = arrow_dataset.dataset(path, format="ipc")
        return TableFile(path, "arrow", _arrow_columns(table.schema), table.count_rows())
    except (pa.ArrowException, OSError) as error:
        raise ReaderError(f"{path} is damaged or incomplete: {error}") from error


def _arrow_columns(schema: pa.Schema) -> tuple[tuple[str, str], ...]:
    return tuple((field.name, _kind(field.type)) for field in schema)


def _kind(type_: pa.DataType) -> str:
    """What matters about a column type here."""
    if pa.types.is_dictionary(type_):
        return _kind(type_.value_type)
    if pa.types.is_timestamp(type_):
        return "timestamp" if type_.tz is None else "timestamp with zone"
    tests: tuple[tuple[str, Callable[[pa.DataType], bool]], ...] = (
        ("empty", pa.types.is_null),
        ("bool", pa.types.is_boolean),
        ("integer", pa.types.is_integer),
        ("float", pa.types.is_floating),
        ("float", pa.types.is_decimal),
        ("text", pa.types.is_string),
        ("text", pa.types.is_large_string),
        ("text", pa.types.is_string_view),
        ("text", pa.types.is_binary),  # old writers do not mark text as text
        ("text", pa.types.is_large_binary),
    )
    return next((kind for kind, test in tests if test(type_)), "other")


def _open_csv(path: Path, head: bytes, gzipped: bool) -> TableFile:
    if head[:1] in b"{[<" or b"\0" in head:  # JSON, XML, tar and other binary files
        raise NotATable
    text = head.decode("utf-8-sig", errors="replace")
    delimiter, rows = _split_rows(text, is_complete=len(head) < 1 << 16)
    names, has_header = _header(rows)
    if len(head) < 1 << 16 and len(rows) == has_header:
        raise UnusableTable("it has no rows")
    csv_format = CsvFormat(delimiter, has_header, gzipped)
    size = _unpacked_size(path) if gzipped else path.stat().st_size
    lines = max(1, text.count("\n"))
    estimate = round(size * lines / len(head))
    return TableFile(path, "csv", tuple((name, "text") for name in names), estimate, csv_format)


def _split_rows(text: str, is_complete: bool) -> tuple[str, list[list[str]]]:
    """The first rows, split by the delimiter that gives the widest regular table."""
    if not is_complete:
        text = text[: text.rfind("\n") + 1]
    best: tuple[str, list[list[str]]] | None = None
    uneven = ""
    for delimiter in ",;\t|":
        try:
            rows = list(islice(csv.reader(io.StringIO(text), delimiter=delimiter), 200))
        except csv.Error:  # such as single carriage returns in a progress log
            continue
        rows = [row for row in rows if row]
        width = len(rows[0]) if rows else 0
        if width < 3 or (best and width <= len(best[1][0])):
            continue
        usual, times = Counter(len(row) for row in rows[1:] or rows).most_common(1)[0]
        if usual == width and times * 2 > len(rows) - 1:
            best = delimiter, rows
        elif usual >= 3 and times > 1:
            uneven = f"the first line has {width} columns, but the others have {usual}"
    if best is None:
        raise UnusableTable(uneven) if uneven else NotATable
    return best


def _header(rows: list[list[str]]) -> tuple[list[str], bool]:
    """Column names, and whether they stand in the file."""
    first = [cell.strip() for cell in rows[0]]
    if not any(_is_number(cell) for cell in first):
        # pandas writes its row numbers under an empty name.
        return [name or f"__index_level_{i}__" for i, name in enumerate(first)], True
    if _are_state_vectors(rows):
        return list(STATE_VECTOR_COLUMNS), False
    raise UnusableTable(
        "the first line holds values, not column names. Add a line with the names of the columns, for example "
        f"{','.join(STATE_VECTOR_COLUMNS[:5])},... In the Trino command line, use --output-format CSV_HEADER"
    )


def _is_number(cell: str) -> bool:
    try:
        float(cell)
    except ValueError:
        return False
    return True


def _are_state_vectors(rows: list[list[str]]) -> bool:
    """Whether nameless columns are a full state vector. A missing column would shift all others, so be strict."""
    checks = {
        "time": r"1\d{9}",
        "icao24": r"[0-9a-f]{6}",
        "lat": r"(-?\d{1,2}(\.\d+)?(e-\d+)?)?",
        "lon": r"(-?\d{1,3}(\.\d+)?(e-\d+)?)?",
        "onground": r"(true|false)?",
        "alert": r"(true|false)?",
        "spi": r"(true|false)?",
        "squawk": r"([0-7]{4})?",
        "lastposupdate": r"(1\d{9}(\.\d+)?|1\.\d+e9)?",
        "lastcontact": r"(1\d{9}(\.\d+)?|1\.\d+e9)?",
        "hour": r"1\d{9}",
    }
    for row in rows:
        if len(row) != len(STATE_VECTOR_COLUMNS):
            return False
        cells = dict(zip(STATE_VECTOR_COLUMNS, (cell.strip().lower() for cell in row), strict=True))
        if not all(re.fullmatch(pattern, cells[name]) for name, pattern in checks.items()):
            return False
        if int(cells["hour"]) % 3600:
            return False
    return True


def _unpacked_size(path: Path) -> int:
    """Size of the text in a gzip file. The file states it modulo 4 GiB."""
    with path.open("rb") as file:
        file.seek(-4, io.SEEK_END)
        size = int.from_bytes(file.read(4), "little")
    while size < path.stat().st_size:
        size += 1 << 32
    return size


def unreadable_csv(name: str, error: duckdb.Error) -> ReaderError:
    """Say what may be wrong when the CSV parser gives up. Single bad lines are skipped and do not lead here."""
    problem = str(error).strip().splitlines()[0]
    return ReaderError(
        f"Cannot read {name}: {problem} Frequent causes are a quote that is never closed and lines that end in "
        "different ways, as in files put together from others. Writing the file again helps, for example with "
        "pandas.read_csv('file.csv', dtype=str).to_csv('new.csv', index=False)"
    )


def check_rejects(con: duckdb.DuckDBPyConnection, rejects: str) -> tuple[int, str]:
    """How many lines the CSV parser skipped, and the first of them with the reason.

    Two problems are refused, because what is lost is not just the odd line. After a quote that is never closed, the
    parser takes the rest of the file for one value. And with another encoding than UTF-8, all lines with an accent are
    missing, so that it depends on names which aircraft are left out.
    """
    lines = con.execute(
        f"""SELECT file_path, line, any_value(error_message), bool_or(error_type = 'INVALID ENCODING'),
            bool_or(error_type = 'LINE SIZE OVER MAXIMUM' OR contains(trim(csv_line, chr(10) || chr(13)), chr(10)))
        FROM {rejects} JOIN {rejects}_scan USING (scan_id, file_id) GROUP BY file_path, line ORDER BY file_path, line"""
    ).fetchall()
    for file, line, _, is_encoding, swallows_lines in lines:
        if is_encoding:
            raise ReaderError(
                f"{file}, line {line}: the file is not saved as UTF-8. Convert it, for example with "
                "pandas.read_csv('old.csv', encoding='cp1252', dtype=str).to_csv('new.csv', index=False)"
            )
        if swallows_lines:
            raise ReaderError(
                f"{file}, line {line}: a quote is opened and never closed, so the lines after it cannot be told apart. "
                "Correct this line."
            )
    return len(lines), f"{lines[0][0]}, line {lines[0][1]}: {lines[0][2]}" if lines else ""
