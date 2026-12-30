"""Which flights and positions an export has, as SQL on the connection of a ``Context`` with its filters."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING

from ..dataset import VIEWS, Dataset
from ..plugins.context import Cancel, Context, Progress
from ..plugins.scope import MARKED_POINTS, Scope
from ..sql import ident

if TYPE_CHECKING:
    from ..labels.gold import Gold

#: So many positions are read, sorted and written at once. They need some hundred megabytes, whatever the export has.
CHUNK_ROWS = 1_500_000


@contextmanager
def chosen(
    dataset: Dataset,
    scope: Scope,
    whole_flights: bool,
    progress: Progress | None,
    cancel: Cancel,
    gold: Gold | None = None,
) -> Iterator[Context]:
    """The context with the rows of the export in its views ``scoped_*``. ``gold``: labels, which say too which flights are
    in it, and become columns of ``scoped_flights``."""
    with Context(dataset, scope, progress=progress, cancel=cancel) as ctx:
        if not (gold or whole_flights and scope.limits_points):
            yield ctx
            return
        ids = ctx.sql("SELECT flight_id FROM scoped_flights").to_arrow_table()["flight_id"].to_pylist()
    if gold:
        ids = gold.choose(ids)
    # All positions of these flights are those within a filter that says nothing but which flights.
    narrow = Scope(flights=ids) if whole_flights else replace(scope, flights=ids, where=None, attributes=None)
    with Context(dataset, narrow, progress=progress, cancel=cancel) as ctx:
        if gold:
            _add_labels(ctx, gold)
        yield ctx


def _add_labels(ctx: Context, gold: Gold) -> None:
    ctx._con.register("_given_labels", gold.table())
    ctx._con.execute("CREATE TEMP TABLE _labels AS FROM _given_labels")
    ctx._con.unregister("_given_labels")
    ctx._con.execute("""
        CREATE OR REPLACE TEMP VIEW scoped_flights AS
        SELECT flights.*, _labels.* EXCLUDE (flight_id) FROM flights JOIN _labels USING (flight_id)""")


class Rows:
    """The positions of an export. Creates the table ``_exported``: flight_id, number of positions, first and last."""

    def __init__(self, ctx: Context, level: str, implausible: bool):
        self._ctx = ctx
        view = VIEWS[level]
        #: Whether positions and altitudes that are marked as implausible stay in.
        self.marked = implausible
        self._chosen = MARKED_POINTS if implausible else f"scoped_{view}"
        self._stored = f"(FROM {view} WHERE plausible)" if level == "raw" else view
        # Only these filters leave out single positions of a flight.
        self._has_holes = ctx.scope.limits_points
        ctx._con.execute(f"""
            CREATE TEMP TABLE _exported AS
            SELECT flight_id, count(*) AS n, min(timestamp) AS first, max(timestamp) AS last
            FROM {self._chosen} WHERE flight_id IN (SELECT flight_id FROM scoped_flights) GROUP BY flight_id""")
        #: ``flights``: those with at least one position at this level.
        self.flights, self.total, self.first, self.last = ctx._con.execute(
            "SELECT count(*), coalesce(sum(n), 0)::BIGINT, min(first), max(last) FROM _exported"
        ).fetchall()[0]

    def time_range(self) -> tuple[dt.datetime, dt.datetime] | None:
        return None if self.first is None else (self.first, self.last)

    def chunks(self) -> Iterator[tuple[float, str]]:
        """Which part is done, and the condition for the ``flight_id`` of the next one.

        Flights are numbered by time and stored in this order, so a range of numbers is read without the others.
        """
        flights = self._ctx._con.execute("""
            SELECT flight_id, coalesce(n, 0) FROM scoped_flights LEFT JOIN _exported USING (flight_id)
            ORDER BY flight_id""").fetchall()
        done = rows = 0
        first = None
        for number, (flight, n) in enumerate(flights, 1):
            first = flight if first is None else first
            rows += n
            if rows >= CHUNK_ROWS or number == len(flights):
                yield done / max(1, self.total), f"BETWEEN {first} AND {flight}"
                done, rows, first = done + rows, 0, None

    def select(self, columns: Mapping[str, str], flights: str) -> str:
        """The rows of a chunk in order. ``columns``: name -> SQL, with positions as ``p`` and flights as ``f``."""
        chosen = f"SELECT * FROM {self._chosen} WHERE flight_id {flights}"
        if self._has_holes:
            chosen = self._with_holes(chosen, flights)
        values = ", ".join(f"{sql} AS {ident(name)}" for name, sql in columns.items())
        return f"""
            SELECT {values} FROM ({chosen}) p JOIN scoped_flights f USING (flight_id)
            ORDER BY p.flight_id, p.timestamp"""

    def _with_holes(self, chosen: str, flights: str) -> str:
        """The stored ``gap_before`` knows nothing of the filters: where they leave something out, a line would go
        straight through. The first position of a flight has nothing before it."""
        flight = "WINDOW flight AS (PARTITION BY flight_id ORDER BY timestamp)"
        plausible = " WHERE plausible" if self.marked else ""
        return f"""
            WITH chosen AS ({chosen}), stored AS (
                SELECT flight_id, timestamp, row_number() OVER flight AS number
                FROM {self._stored}
                WHERE flight_id {flights} AND flight_id IN (SELECT flight_id FROM _exported) {flight}
            ), steps AS (
                SELECT flight_id, timestamp, true AS is_step, number - lag(number) OVER flight AS step
                FROM stored SEMI JOIN (FROM chosen{plausible}) USING (flight_id, timestamp) {flight}
            )
            SELECT chosen.* REPLACE (CASE WHEN is_step IS NULL THEN gap_before
                                          WHEN step IS NULL THEN false
                                          ELSE gap_before OR step > 1 END AS gap_before)
            FROM chosen LEFT JOIN steps USING (flight_id, timestamp)"""
