"""What changes during a flight as attributes: "points.squawk", and the further columns that a source gives each position.

They belong to no plugin, but work like the tables of one: calculated once for the whole recording when somebody asks for
them, stored, and used by the page, by ``vz.Scope(attributes=...)`` and by ``ctx.attributes``.
"""

from __future__ import annotations

import re
from functools import partial

from ..dataset import Dataset
from ..sql import ident
from ..style.colors import suggest
from .context import Context
from .define import FlightAttributes, Plugin
from .errors import PluginError
from .result import Result
from .tables import Column, Table

#: Changes when the same recording gives another table.
VERSION = 1
OWNER = "points"
#: Whole numbers with more different values than this are measurements and not categories. As in the page
#: (web/app/src/filters/columnIndex.ts).
MOST_VALUES = 500
#: As for the attributes of plugins, ``flight_attributes.MAX_ROWS``.
MAX_ROWS = 5_000_000

#: The columns of the engine whose values change during a flight and that no other filter has.
_OF_THE_ENGINE = {"squawk": "Squawk", "callsign": "Callsign during the flight"}
_WHOLE = re.compile(r"U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?|DECIMAL\(\d+,\s*0\)")
_FRACTION = re.compile(r"FLOAT|DOUBLE|DECIMAL\(.*\)")
_TIME = re.compile(r"DATE|TIMESTAMP.*")
#: Lists, structures and bytes, by which nobody can filter.
_NO_VALUE = re.compile(r".*\[\d*\]|(STRUCT|MAP|UNION|BLOB|BIT|VARIANT|GEOMETRY).*", re.DOTALL)


class _Owner(Plugin):
    """Stands where the attributes of plugins have their plugin. No plugin of a user can have this id."""

    def __init__(self) -> None:
        super().__init__("columns-of-positions", api=1, title="Columns of the positions")
        self.id = OWNER
        self.version = str(VERSION)
        self.bundled = True


_owner = _Owner()


def columns_of(dataset: Dataset) -> dict[str, str]:
    """The columns that have such a table, with their type in DuckDB: squawk, callsign and those of the source.

    A column of the source with one value for each flight is not among them: it is a column of the table ``flights``.
    """
    own = dataset.manifest.get("extra_columns", {}).get("points", {})
    of_the_source = {name: type_ for name, type_ in own.items() if not _NO_VALUE.fullmatch(type_)}
    return dict.fromkeys(_OF_THE_ENGINE, "VARCHAR") | of_the_source


def attributes_for(column: str, dataset: Dataset) -> FlightAttributes:
    """The attributes ``points.<column>`` of this recording."""
    known = columns_of(dataset)
    if column not in known:
        raise PluginError(_not_known(column, dataset, known))
    title = _OF_THE_ENGINE.get(column, column)

    def of_column(ctx: Context) -> Result:
        return _calculate(ctx, column, known[column], title)

    description = f"The values that each flight has in the column {column} of its positions."
    return FlightAttributes(_owner, column, title, description, of_column)


def _not_known(column: str, dataset: Dataset, known: dict[str, str]) -> str:
    own = dataset.manifest.get("extra_columns", {})
    if column in own.get("points", {}):
        return f"There are no attributes points.{column}: the column holds lists, by which nobody can filter"
    if column in own.get("flights", {}):
        return (
            f"There are no attributes points.{column}: the column has one value for each flight, so it belongs to the"
            f" table of flights. Use it there, such as where={ident(column) + ' = ...'!r}"
        )
    return f'This recording has no attributes "points.{column}"{suggest(column, list(known))}'


def _calculate(ctx: Context, column: str, type_: str, title: str) -> Result:
    value, is_time = ident(column), _TIME.fullmatch(type_) is not None
    is_whole = _WHOLE.fullmatch(type_) is not None
    is_measured = is_time or (not is_whole and _FRACTION.fullmatch(type_) is not None)
    if type_ in ("FLOAT", "DOUBLE"):
        value = f"CASE WHEN isfinite({value}) THEN {value} END"
    elif not (is_measured or is_whole or type_ == "BOOLEAN"):
        value = f"nullif(trim({value}::VARCHAR), '')"
    ctx.progress(0.05, "Reading the positions")
    count = partial(_count, ctx, value)
    if is_measured or (is_whole and count(MOST_VALUES) > MOST_VALUES):
        table, notes = _limits(ctx, value, title, is_time)
    else:
        if count(MAX_ROWS, "flight_id") > MAX_ROWS:
            raise PluginError(
                f"The flights have more than {MAX_ROWS:,} different values in the column {column}, which is too many for a"
                " filter. It is not lost: ctx.sql and ds.sql find it in the view points"
            )
        table, notes = _shares(ctx, value, title)
    return Result(tables=[table], notes=notes)


def _count(ctx: Context, value: str, most: int, *beside: str) -> int:
    """How many different ones there are. It stops soon after ``most``, whatever the size of the recording."""
    columns = ", ".join((*beside, f"{value} AS value"))
    ((found,),) = ctx.sql(f"""
        SELECT count(*) FROM (SELECT DISTINCT {columns} FROM points
            WHERE plausible AND ({value}) IS NOT NULL LIMIT {most + 1})""").fetchall()
    return found


def _shares(ctx: Context, value: str, title: str) -> tuple[Table, list[str]]:
    """One row per flight and value."""
    table = ctx.table(
        "values",
        f"""WITH counts AS (
                SELECT flight_id, {value} AS value, count(*) AS positions FROM points WHERE plausible GROUP BY ALL
            ), shares AS (
                SELECT flight_id, value, 100 * positions / sum(positions) OVER (PARTITION BY flight_id) AS share
                FROM counts
            )
            FROM shares WHERE value IS NOT NULL ORDER BY flight_id, share DESC, value""",
    ).describe(title, value=Column(title), share=Column("Share of the flight", "%", decimals=1))
    note = (
        "The share says how many of the positions of the flight have this value. Positions that are marked as implausible do"
        " not count, and those without a value count only for the whole."
    )
    return table, [note]


def _limits(ctx: Context, value: str, title: str, is_time: bool) -> tuple[Table, list[str]]:
    """One row per flight: a measurement hardly has the same value twice."""
    table = ctx.table(
        "values",
        f"""SELECT flight_id, min({value}) AS lowest, max({value}) AS highest,
                arg_min({value}, timestamp) AS first, arg_max({value}, timestamp) AS last
            FROM points WHERE plausible AND ({value}) IS NOT NULL GROUP BY flight_id ORDER BY flight_id""",
    ).describe(
        title,
        lowest=Column("Earliest" if is_time else "Lowest"),
        highest=Column("Latest" if is_time else "Highest"),
        first=Column("At the first position" if is_time else "First"),
        last=Column("At the last position" if is_time else "Last"),
    )
    return table, ["Positions that are marked as implausible do not count, nor do those without a value."]
