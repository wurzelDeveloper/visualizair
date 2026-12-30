"""Who makes a table of attributes: "airports.runways" a plugin, "labels.eddh-rules.rules" a label set, "points.squawk" the
column of the positions. Every place that takes the name of such a table asks here."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import TYPE_CHECKING

from .errors import PluginError

if TYPE_CHECKING:
    from ..dataset import Dataset
    from .define import FlightAttributes

#: Owners that are no plugins: the module whose ``attributes_for(rest of the name, dataset)`` gives their tables.
BUILT_IN = {"labels": "visualizair.labels.attributes", "points": "visualizair.plugins.points"}


def split_name(name: str) -> tuple[str, str]:
    """Owner and the rest. The name of a column of the positions can have dots and spaces itself."""
    owner, _, rest = name.partition(".")
    return owner, rest


def find_attributes(name: str, dataset: Dataset) -> FlightAttributes:
    """The attributes with this name. Which there are in label sets and positions depends on more than the plugins."""
    owner, rest = split_name(name)
    if owner in BUILT_IN:
        made: Callable[[str, Dataset], FlightAttributes] = import_module(BUILT_IN[owner]).attributes_for
        return made(rest, dataset)
    from .load import current

    return current().attributes(name)


def check_not_built_in(id: str) -> None:
    """For the id of a whole plugin."""
    if id in BUILT_IN:
        what = "labels" if id == "labels" else "columns of the positions"
        raise PluginError(
            f'"{id}" cannot be the id of a plugin any more, because visualizAIR uses it for {what}. Give the plugin another'
            f' one, such as "my-{id}": in plugin.py with vz.Plugin(id="my-{id}", ...), in web/index.js, and in the name of its'
            " folder"
        )
