"""Tables of a result: taken from any library, stored as Parquet, sent to the page as Arrow."""

from __future__ import annotations

import datetime as dt
import math
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import duckdb
import pyarrow as pa
import pyarrow.compute as pc

from ..disk import is_device
from ..sql import literal
from ..style.colors import suggest
from .errors import PluginError

Kind = Literal["number", "text", "boolean", "time", "list"]

#: It becomes the name of files and a part of addresses.
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
#: Whole numbers up to here are exact in the page.
EXACT = 2**53


@dataclass(frozen=True)
class Column:
    """How a column is shown.

    ``decimals``: digits after the point; None lets the page decide. ``hidden`` columns are in exports, but not in the
    table and in tooltips. ``kind="time"`` marks numbers that are seconds since 1970; columns of time need nothing.
    ``event`` marks the time at which the event of the row happened, such as that of a landing, in attributes of flights:
    with a time window or recurring hours only the rows count whose event lies in them. One column of a table can have it.
    """

    title: str
    unit: str = ""
    decimals: int | None = None
    hidden: bool = False
    kind: Literal["time"] | None = None
    event: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.title, str) or not isinstance(self.unit, str):
            raise PluginError(
                f"title and unit of a column must be texts, not {self.title!r} and {self.unit!r}"
            )
        if self.decimals is not None and not (isinstance(self.decimals, int) and 0 <= self.decimals <= 15):
            raise PluginError(f"decimals must be a whole number from 0 to 15, not {self.decimals!r}")
        if self.kind not in (None, "time"):
            raise PluginError(f'kind must be "time" or left out, not {self.kind!r}')
        if not isinstance(self.event, bool):
            raise PluginError(f"event must be True or False, not {self.event!r}")


@dataclass
class Link:
    """Choosing a row shows the flights that ``table`` lists with the same value in ``on``."""

    table: Table
    on: str
    flight: str


@dataclass(eq=False)
class Table:
    """A table of a result, made by ``ctx.table``."""

    name: str
    arrow: pa.Table = field(repr=False)
    title: str = ""
    columns: dict[str, Column] = field(default_factory=dict, repr=False)
    link: Link | None = field(default=None, repr=False)

    def __repr__(self) -> str:
        return f"Table({self.name!r}, {len(self):,} rows, {', '.join(self.arrow.column_names[:20])})"

    def __len__(self) -> int:
        return self.arrow.num_rows

    def __arrow_c_stream__(self, requested_schema: object = None) -> object:
        """Lets DuckDB, pandas and Polars read the table: ``ctx.sql("FROM t")`` finds the variable ``t``."""
        return self.arrow.__arrow_c_stream__(requested_schema)

    def describe(self, title: str | None = None, /, **columns: Column) -> Table:
        """Give the table and its columns titles, units and decimals: ``.describe(minutes=vz.Column("Time", "min"))``.

        ``title=`` works too. Columns that are not named keep their name as title. Returns the same table.
        """
        if title is None and not isinstance(
            columns.get("title"), Column
        ):  # a column can have the name "title"
            title = columns.pop("title", None)
        if title is not None:
            if not isinstance(title, str):
                raise PluginError(f'Table "{self.name}": the title must be a text, not {title!r}')
            self.title = title
        for name, column in columns.items():
            self.check_column(name)
            if not isinstance(column, Column):
                raise PluginError(
                    f'Table "{self.name}": describe {name} with vz.Column("Title", unit="..."), not {column!r}'
                )
            if column.kind == "time" and self.kind(name) not in ("number", "time"):
                raise PluginError(f'Table "{self.name}": {name} holds no numbers, so it cannot be a time')
            if column.event and not column.kind and self.kind(name) != "time":
                raise PluginError(
                    f'Table "{self.name}": {name} holds no times, so it cannot be the moment of the event. For seconds'
                    ' since 1970 add kind="time"'
                )
            self.columns[name] = column
        if len(events := [name for name, column in self.columns.items() if column.event]) > 1:
            raise PluginError(
                f'Table "{self.name}": {" and ".join(events)} are both marked with event=True. A row has one moment'
            )
        return self

    def flights_from(self, table: Table, on: str, flight: str = "flight_id") -> Table:
        """Choosing a row filters the map to the flights that ``table`` lists with the same value in ``on``.

        Both tables need the column ``on``. ``flight`` is the column of ``table`` with the flight ids. Returns the
        same table.
        """
        if not isinstance(table, Table):
            raise PluginError(f"flights_from needs a table made by ctx.table, not {table!r}")
        self.check_column(on)
        table.check_column(on)
        table.check_whole_numbers(flight, "flight ids")
        self.link = Link(table, on, flight)
        return self

    def check_column(self, name: str) -> None:
        if name not in self.arrow.column_names:
            raise PluginError(
                f'The table "{self.name}" has no column "{name}"{suggest(str(name), self.arrow.column_names)}'
            )

    def check_numbers(self, name: str) -> None:
        self.check_column(name)
        if self.kind(name) != "number":
            raise PluginError(f'Table "{self.name}": the column "{name}" must hold numbers')

    def check_whole_numbers(self, name: str, what: str) -> None:
        self.check_column(name)
        type_ = self.arrow.schema.field(name).type
        if not (pa.types.is_integer(type_) or pa.types.is_null(type_)):
            raise PluginError(
                f'Table "{self.name}": the column "{name}" must hold {what}, which are whole numbers, not {type_}'
            )

    def kind(self, name: str) -> Kind:
        described = self.columns.get(name)
        if described and described.kind:
            return described.kind
        return _kind(self.arrow.schema.field(name).type)

    @property
    def event(self) -> str | None:
        """The column with the moment of the event of each row."""
        return next((name for name, column in self.columns.items() if column.event), None)

    def column(self, name: str) -> Column:
        """The description of a column, or its name as title."""
        return self.columns.get(name) or Column(name)

    def hide(self, *names: str) -> None:
        """Hide columns that help only the map, unless the author has described them."""
        for name in names:
            self.columns.setdefault(name, Column(name, hidden=True))

    def head(self, rows: int) -> list[dict[str, Any]]:
        return self.arrow.slice(0, rows).to_pylist()


def table_of(name: str, data: Any) -> Table:
    """Take over the data. Every error names the table."""
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise PluginError(
            f"{name!r} cannot be the name of a table: use letters, digits, - and _, and begin with a letter."
            " For any other text use .describe(title=...)"
        )
    if is_device(name):
        raise PluginError(f"{name!r} cannot be the name of a table: Windows allows no file with this name")
    try:
        arrow = _to_arrow(data)
        _check_names(arrow)
        columns = [_plain_column(arrow.field(i).name, arrow.column(i)) for i in range(arrow.num_columns)]
    except duckdb.InterruptException:
        raise
    except (PluginError, duckdb.Error, pa.ArrowException) as error:
        raise PluginError(f'Table "{name}": {error}') from error
    return Table(name, pa.table(columns, names=arrow.column_names))


def _to_arrow(data: Any) -> pa.Table:
    if isinstance(data, Table):
        return data.arrow
    if isinstance(data, duckdb.DuckDBPyRelation):
        return data.to_arrow_table()
    if isinstance(data, list) and all(isinstance(row, dict) for row in data):
        if not data:
            raise PluginError(
                "an empty list has no columns. Return a result without this table, or use SQL or an Arrow table with a schema"
            )
        return pa.Table.from_pylist(data)
    pandas = sys.modules.get("pandas")  # only somebody who has imported it can bring such an object
    if pandas is not None and isinstance(data, pandas.DataFrame):
        return _from_pandas(data)
    if pandas is not None and isinstance(data, pandas.Series):
        raise PluginError("a pandas Series is only one column. Use series.reset_index(name=...)")
    if hasattr(data, "__arrow_c_stream__"):  # Arrow itself, Polars and others
        return pa.table(data)
    if hasattr(data, "collect") and hasattr(data, "lazy"):
        raise PluginError("this Polars frame is not calculated yet. Add .collect()")
    raise PluginError(
        "expected SQL, a DuckDB relation, an Arrow table, a pandas or Polars frame, or a list of dictionaries,"
        f" not {type(data).__name__}"
    )


def _from_pandas(frame: Any) -> pa.Table:
    """An index with a name comes from ``groupby`` and holds data; one without is only a row number."""
    if any(name is not None for name in frame.index.names):
        try:
            frame = frame.reset_index()
        except ValueError as error:
            raise PluginError(f"the index cannot become a column: {error}") from None
    names = [str(name) for name in frame.columns]
    if repeated := _repeated(names):
        raise PluginError(f'there are two columns "{repeated}". Give each its own name')
    try:
        return pa.Table.from_pandas(frame, preserve_index=False).replace_schema_metadata(None)
    except (pa.ArrowException, TypeError, ValueError) as error:
        raise PluginError(f"a column has values of different types: {error}") from error


def _check_names(arrow: pa.Table) -> None:
    if arrow.num_columns == 0:
        raise PluginError("there are no columns")
    if repeated := _repeated(arrow.column_names):
        raise PluginError(f'there are two columns "{repeated}". Give each its own name, in SQL with AS')
    if "" in arrow.column_names:
        raise PluginError("a column has no name. In SQL, give it one with AS")


def _repeated(names: list[str]) -> str | None:
    seen: set[str] = set()
    return next((name for name in names if name in seen or seen.add(name)), None)


def _plain_column(name: str, values: pa.ChunkedArray) -> pa.ChunkedArray:
    """The same values in one of the types that a result may have."""
    type_ = values.type
    if isinstance(type_, pa.BaseExtensionType) and pa.types.is_string(type_.storage_type):
        values = pa.chunked_array([chunk.storage for chunk in values.chunks], type_.storage_type)
        type_ = values.type
    if pa.types.is_dictionary(type_):
        values = values.cast(type_.value_type)
        type_ = values.type
    if pa.types.is_large_string(type_) or pa.types.is_string_view(type_):
        return values.cast(pa.string())
    if pa.types.is_decimal(type_) and type_.scale == 0:
        # What DuckDB makes of sum() over whole numbers.
        largest = pc.max(pc.abs(values)).as_py()
        return values.cast(pa.int64()) if largest is None or largest < 2**63 else values
    if (plain := _plain_type(type_)) is None:
        raise PluginError(f'the column "{name}" has the type {type_}. {_advice(type_)}')
    return values if plain == type_ else values.cast(plain)


def _plain_type(type_: pa.DataType) -> pa.DataType | None:
    """The type in which values are kept; None if they cannot be shown."""
    if _is_list(type_):
        item = _plain_type(type_.value_type)
        return item and pa.list_(item)
    if pa.types.is_large_string(type_) or pa.types.is_string_view(type_):
        return pa.string()
    known = (
        pa.types.is_boolean(type_)
        or pa.types.is_integer(type_)
        or pa.types.is_floating(type_)
        or pa.types.is_decimal(type_)
        or pa.types.is_string(type_)
        or pa.types.is_timestamp(type_)
        or pa.types.is_date(type_)
        or pa.types.is_null(type_)
    )
    return type_ if known else None


def _is_list(type_: pa.DataType) -> bool:
    return pa.types.is_list(type_) or pa.types.is_large_list(type_) or pa.types.is_fixed_size_list(type_)


def _advice(type_: pa.DataType) -> str:
    if pa.types.is_struct(type_) or pa.types.is_map(type_):
        return "Make a column of each part, in SQL with column.part"
    if _is_list(type_):
        return "A list may hold numbers, texts, or again lists, such as [longitude, latitude]"
    if pa.types.is_interval(type_) or pa.types.is_duration(type_):
        return "Give a duration as a number of seconds, in SQL with epoch(column)"
    return "Turn it into a text or a number, in SQL with CAST(column AS VARCHAR)"


def _kind(type_: pa.DataType) -> Kind:
    if pa.types.is_boolean(type_):
        return "boolean"
    if pa.types.is_string(type_):
        return "text"
    if pa.types.is_timestamp(type_) or pa.types.is_date(type_):
        return "time"
    return "list" if _is_list(type_) else "number"


def write_csv(source: Path | pa.Table, target: Path) -> None:
    """A table, or the Parquet file of one, as CSV: UTF-8, times in ISO 8601 and UTC, lists in brackets."""
    with duckdb.connect() as con:
        con.execute("SET TimeZone = 'UTC'")
        if isinstance(source, Path):
            data = f"read_parquet({literal(str(source))})"
        else:
            con.register("data", source)
            data = "data"
        con.execute(f"COPY (FROM {data}) TO {literal(str(target))} (FORMAT csv, HEADER)")


def plain_value(value: Any) -> Any:
    """A value for strict JSON. What is not a number, such as NaN and infinity, becomes None."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value if abs(value) <= EXACT else str(value)
    if isinstance(value, float):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, Decimal):
        whole = value.is_finite() and value == value.to_integral_value()
        return plain_value(int(value) if whole else float(value))
    if isinstance(value, dt.datetime):
        return (
            (value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value).astimezone(dt.UTC).isoformat()
        )
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): plain_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_value(item) for item in value]
    if hasattr(value, "tolist"):  # numbers and arrays of NumPy
        return plain_value(value.tolist())
    raise PluginError(
        f"{value!r} cannot be stored. Possible are numbers, texts, true or false, lists and dictionaries"
    )
