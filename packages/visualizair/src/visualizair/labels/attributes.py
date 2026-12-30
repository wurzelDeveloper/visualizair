"""Label sets as attributes of flights: ``labels.<set>.<column>``, wherever attributes of plugins can be used."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from ..dataset import Dataset
from ..plugins.context import Context
from ..plugins.define import FlightAttributes, Plugin
from ..plugins.errors import PluginError
from ..plugins.tables import Table
from ..style.colors import suggest
from . import files, places
from .matching import schema_of, table_of
from .model import LabelError

if TYPE_CHECKING:
    from .labelset import LabelSet, State

OWNER = "labels"


class _Owner(Plugin):
    """Stands where the attributes of plugins have their plugin."""

    def __init__(self) -> None:
        super().__init__("label-sets", api=1, title="Labels")
        self.id = OWNER
        self.bundled = True


_owner = _Owner()
#: What was asked for while there are no labels, None in normal times.
_asked: list[str] | None = None


class Reading:
    """The labels as one calculation sees them: those of the moment in which it first asks, whatever people do meanwhile."""

    def __init__(self) -> None:
        #: Of all sets, as ``labels.version()``. None as long as nobody has asked.
        self.version: str | None = None
        self._sets: dict[str, tuple[LabelSet, State]] = {}

    def begin(self) -> str:
        if self.version is None:
            self._sets = {name: (found, found.state()) for name, found in places.sets().items()}
            stats = {name: files.stats_of(folder) for name, folder in places.find().folders.items()}
            stats |= {name: state.stats for name, (_, state) in self._sets.items()}  # what was really read
            self.version = places.version_of(stats)
        return self.version

    def table(self, set: str, column: str, dataset: Dataset) -> Table:
        self.begin()
        if set not in self._sets:
            raise LabelError(_no_set(set, list(self._sets)))
        found, state = self._sets[set]
        return found.table_at(state, column, dataset)


def attributes_for(rest: str, dataset: Dataset) -> FlightAttributes:
    """The attributes ``labels.<rest>``. Raises ``PluginError`` with the known names if there are none with this one."""
    set, _, column = rest.partition(".")
    name = f"{OWNER}.{rest}"
    if not (set and column):
        raise PluginError(f'"{name}" needs a label set and a column of it, such as "labels.eddh-rules.rules"')
    title = name
    if _asked is None:
        try:
            known = places.sets()
            if set not in known:
                raise LabelError(_no_set(set, list(known)))
            title = known[set]._column(column).title
        except LabelError as error:
            raise PluginError(str(error)) from None

    def of_labels(ctx: Context) -> Table:
        if _asked is not None:
            _asked.append(name)
            return table_of(name, None, schema_of().empty_table())
        try:
            return ctx._reading.table(set, column, dataset)
        except LabelError as error:
            raise PluginError(str(error)) from None

    return FlightAttributes(_owner, rest, title, "What people have said about the flights.", of_labels, True)


def _no_set(name: str, known: list[str]) -> str:
    text = f'There is no label set "{name}"'
    return f"{text}{suggest(name, known)}" if known else f"{text}, and no other one yet"


@contextmanager
def without_labels() -> Iterator[list[str]]:
    """Inside of it every set and column exists and is empty, for trying a plugin. Collects the names that it asks for."""
    global _asked
    before, _asked = _asked, []
    try:
        yield _asked
    finally:
        _asked = before
