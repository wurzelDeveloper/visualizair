"""What an analysis gets: the data within the current filters, SQL, progress and style."""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Callable
from functools import cached_property
from typing import TYPE_CHECKING, Any

import duckdb

from .. import style as styles
from .errors import Cancelled, ParameterError, PluginError
from .names import find_attributes, split_name
from .scope import Scope, create_views
from .tables import Table, table_of

if TYPE_CHECKING:
    from ..dataset import Dataset
    from ..labels.attributes import Reading
    from .define import Analysis, FlightAttributes, Plugin

Progress = Callable[[float, str], None]

#: A query ends soon after it is interrupted, but an interruption between two queries has no effect.
_INTERRUPT_EVERY_S = 0.05
_VIEW = re.compile(r"[A-Za-z_]\w{0,62}")


class Cancel:
    """Cancels a running analysis from another thread: pass it to ``execute`` and call ``cancel()``.

    A query that runs is interrupted, and ``ctx.progress`` and ``ctx.sql`` raise ``Cancelled``. Python code that calls
    none of them goes on; only the end of its process stops it.
    """

    def __init__(self) -> None:
        self.requested = False
        self._connections: tuple[duckdb.DuckDBPyConnection, ...] = ()
        self._finished = threading.Event()
        self._lock = threading.Lock()
        self._interrupter = threading.Thread(target=self._interrupt, daemon=True)

    def cancel(self) -> None:
        with self._lock:
            if self.requested:
                return
            self.requested = True
            self._interrupter.start()

    def check(self) -> None:
        if self.requested:
            raise Cancelled("The analysis was cancelled")

    def watch(self, *connections: duckdb.DuckDBPyConnection) -> None:
        """From now on these are interrupted too, until ``unwatch`` or ``release``."""
        with self._lock:
            self._connections += connections
        self.check()

    def unwatch(self, connection: duckdb.DuckDBPyConnection) -> None:
        with self._lock:  # an interruption that is under way must not hit a connection that is closed
            self._connections = tuple(known for known in self._connections if known is not connection)

    def release(self) -> None:
        with self._lock:  # an interruption that is under way must not hit the next user of the connection
            self._connections = ()
            self._finished.set()
        if self.requested:
            # Python must not end while this thread is in DuckDB: before 3.12 that is a crash.
            self._interrupter.join()

    def _interrupt(self) -> None:
        while not self._finished.wait(_INTERRUPT_EVERY_S):
            with self._lock:
                for connection in self._connections:
                    connection.interrupt()


class Context:
    """The first argument of every analysis."""

    def __init__(
        self,
        dataset: Dataset,
        scope: Scope | None = None,
        *,
        plugin: Plugin | None = None,
        style: styles.Style | None = None,
        progress: Progress | None = None,
        cancel: Cancel | None = None,
        asked: tuple[str, ...] = (),
        part: Analysis | FlightAttributes | None = None,
        reading: Reading | None = None,
    ):
        """``asked``: the attributes that are being calculated and need this, from the outside in. ``part``: what is being
        calculated. ``reading``: the labels as the whole calculation sees them, although somebody may be labelling."""
        #: The whole dataset, without filters.
        self.dataset = dataset
        #: The filters as numbers. The views ``scoped_*`` have applied them already.
        self.scope = scope or Scope()
        self._plugin = plugin
        self._style = style
        self._report = progress
        self._cancel = cancel or Cancel()
        self._asked = asked
        self._part = part
        self._reading = reading or new_reading()
        self._share = 0.0  # the last progress
        #: Views made by ``attributes``, with the full name of the table that each one shows.
        self._named: dict[str, str] = {}
        # A connection of its own, so that the views of two analyses do not get into each other's way.
        self._con = dataset._database.cursor()
        self._con.execute("SET TimeZone = 'UTC'")
        self._con.execute("SET python_scan_all_frames = true")  # "FROM frame" finds a variable of the plugin
        self._cancel.watch(self._con)
        tables = {name: self._table_for_filter(name) for name in self.scope.attributes or ()}
        #: How many flights pass the filters.
        self.flights = create_views(self._con, self.scope, tables)

    def close(self) -> None:
        self._cancel.unwatch(self._con)
        self._con.close()

    def __enter__(self) -> Context:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @cached_property
    def style(self) -> styles.Style:
        """Colours and scales for own charts: ``ctx.style.color("orange")``, ``ctx.style.cmap("density")``."""
        plugin = self._plugin
        return self._style or styles.load(plugins={plugin.id: plugin.settings} if plugin else None)

    @property
    def settings(self) -> dict[str, Any]:
        """The values of ``style.toml`` of the plugin, with what the user has changed in ``[plugins.<id>]``.

        A colour of the palette comes as its name: a layer that gets the name follows the dark and the light page. For
        figures, ``ctx.style.color(name)`` gives "#rrggbb".
        """
        if self._plugin is None:
            return {}
        dark, light = self.style.dark, self.style.light
        names = {(dark["palette"][name], light["palette"][name]): name for name in light["palette"]}
        dark, light = (part["plugins"].get(self._plugin.id, {}) for part in (dark, light))
        return {name: names.get((dark[name], value), value) for name, value in light.items()}

    def sql(self, query: str, /, **params: Any) -> duckdb.DuckDBPyRelation:
        """Run SQL. The result is calculated when it is used: pass it to ``ctx.table``, or fetch it.

        Views: those of ``Dataset.sql``, and with the current filters ``scoped_points``, ``scoped_points_5s``,
        ``scoped_points_30s``, ``scoped_flights`` and ``scoped_times``. Values are named parameters:
        ``ctx.sql("FROM scoped_flights WHERE typecode = $type", type="A320")``.
        """
        if not isinstance(query, str):
            raise PluginError(f"ctx.sql needs SQL text, not {type(query).__name__}")
        self._cancel.check()
        relation = self._con.sql(query, params=params or None)
        if relation is None:
            raise PluginError("ctx.sql needs a query that has a result, such as SELECT ...")
        return relation

    def table(self, name: str, data: Any, /, **params: Any) -> Table:
        """Calculate a table of the result.

        ``data`` is SQL (with ``params``), a DuckDB relation, an Arrow table, a pandas or Polars frame, or a list of
        dictionaries. Add titles and units with ``.describe(...)``.
        """
        if isinstance(data, str):
            try:
                data = self.sql(data, **params)
            except duckdb.InterruptException:
                raise
            except (duckdb.Error, PluginError) as error:
                raise PluginError(f'Table "{name}": {error}') from error
        elif params:
            raise PluginError(
                f'Table "{name}": parameters such as {next(iter(params))} are only for SQL text'
            )
        table = table_of(name, data)
        self._cancel.check()
        return table

    def attributes(self, attributes: str, /, *, name: str | None = None) -> Table:
        """What a plugin knows about the flights, such as "airports.runways": one row per event, with ``flight_id``.

        From now on SQL knows the table by ``name``; without one it is ``airports_runways``. It holds all flights of the
        recording: join it with ``scoped_flights`` for those within the filters.

        "labels.<set>.<column>" are labels of people, and "points.<column>" what changes during a flight, such as
        "points.squawk". For labels the decorator needs ``labels=True``.
        """
        if self._part is not None and not self._part.labels and split_name(str(attributes))[0] == "labels":
            decorator = "flight_attributes" if self._asked else "analysis"
            raise PluginError(
                f"{self._part.name} reads labels ({attributes}), but does not say so. Write @plugin.{decorator}(id="
                f'"{self._part.id}", ..., labels=True). Then the result is calculated again after somebody has labelled'
            )
        table = self._table_of_attributes(attributes)
        name = name or re.sub(r"\W", "_", attributes)
        if not isinstance(name, str) or not _VIEW.fullmatch(name):
            raise PluginError(f"{name!r} cannot be the name of a view: use letters, digits and _")
        # With the name of a view of the dataset, nobody could tell which one a query means.
        taken = self._con.execute("SELECT count(*) FROM duckdb_views() WHERE view_name = $1", [name])
        if name.startswith("scoped_") or taken.fetchall()[0][0] and name not in self._named:
            raise PluginError(f"There is already a view {name}. Choose another name: name=...")
        if self._named.get(name, attributes) != attributes:
            raise PluginError(
                f"The view {name} shows {self._named[name]} already. Choose another name for {attributes}: name=..."
            )
        self._con.register(name, table.arrow)
        self._named[name] = attributes
        return table

    def _table_for_filter(self, name: str) -> Table:
        try:
            find_attributes(name, self.dataset)
        except PluginError as error:  # a wrong name is a wrong filter
            raise ParameterError(str(error)) from None
        return self._table_of_attributes(name)

    def _table_of_attributes(self, name: str) -> Table:
        from .flight_attributes import table_for

        return table_for(name, self)

    def progress(self, fraction: float, text: str = "") -> None:
        """Say how far the calculation is, from 0 to 1. Call it now and then: here the user can cancel."""
        self._cancel.check()
        fraction = float(fraction)
        self._share = min(1.0, max(0.0, fraction)) if math.isfinite(fraction) else 0.0
        if self._report is not None:
            self._report(self._share, str(text))


def new_reading() -> Reading:
    from ..labels.attributes import Reading

    return Reading()
