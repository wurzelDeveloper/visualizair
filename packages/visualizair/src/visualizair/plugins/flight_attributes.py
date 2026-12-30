"""Attributes of flights: tables of plugins by which flights can be filtered, such as "airports.runways".

They are always calculated for the whole recording, so each is calculated once and stored in the cache folder, for
notebooks, analyses and the server alike. ``result_key`` says when a stored one, or a stored result, is still right.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc

from .. import aero
from .. import style as styles
from ..dataset import Dataset, version_of
from .context import Cancel, Context, Progress, new_reading
from .define import FlightAttributes
from .errors import ParameterError, PluginError, message_of
from .folders import cache_folder
from .names import find_attributes, split_name
from .parameters import all_parameters
from .result import Result
from .run import find, finished, prepared
from .tables import Table

if TYPE_CHECKING:
    from ..labels.attributes import Reading

#: Changes when the same plugin and data give another result, because views, functions or filters mean something else.
_MEANING = 2
MAX_COLUMNS, MAX_ROWS = 60, 5_000_000
#: What the stored tables may take. The ones that were not used for longest go first.
MAX_BYTES = 1_000_000_000
_ABANDONED_S = 24 * 3600


def attributes(
    attributes: Callable[..., Any] | str,
    dataset: Dataset | str | os.PathLike[str],
    /,
    progress: Progress | None = None,
) -> Table:
    """What a plugin knows about the flights: ``vz.attributes("airports.runways", ds)``.

    Beside those of plugins there are "labels.<set>.<column>", what people have said, and "points.<column>", what changes
    during a flight, such as "points.squawk". The table has the column ``flight_id`` and one row per event, such as a
    landing: a flight can have none, one or several. ``attributes`` is the name, or the function itself. A table that was
    calculated before is taken from the disk.
    """
    if not isinstance(dataset, Dataset):
        dataset = Dataset(dataset)
    if isinstance(attributes, str):
        found = find_attributes(attributes, dataset)
    else:
        found = find(attributes, FlightAttributes)
    (table,) = execute_attributes(found, dataset, progress).tables
    return table


def execute_attributes(
    attributes: FlightAttributes,
    dataset: Dataset,
    progress: Progress | None = None,
    *,
    style: styles.Style | None = None,
    cancel: Cancel | None = None,
) -> Result:
    """The attributes as a result with one table, sorted by ``flight_id``, calculated or from the disk.

    Errors, ``style`` and ``cancel`` are as in ``execute``.
    """
    cancel = cancel or Cancel()
    cancel.check()
    with prepared(dataset, cancel):
        return _stored_or_new(attributes, dataset, progress, _complete(style), cancel, (), new_reading())


def table_for(name: str, ctx: Context) -> Table:
    """For an analysis, a filter, or other attributes that need these. It cancels and reports together with ``ctx``."""
    found = find_attributes(name, ctx.dataset)
    chain = (*ctx._asked, name)
    if name in ctx._asked:
        raise PluginError(f"These attributes need each other in a circle: {' > '.join(chain)}")
    ctx._cancel.check()

    def progress(_: float, text: str) -> None:
        ctx.progress(ctx._share, f"{found.title}: {text}" if text else found.title)

    try:
        result = _stored_or_new(
            found, ctx.dataset, progress, _complete(ctx._style), ctx._cancel, ctx._asked, ctx._reading
        )
    except (PluginError, ParameterError):
        raise
    except Exception as error:
        ctx._cancel.check()
        raise PluginError(f"The attributes {name} cannot be calculated. {message_of(error)}") from error
    return result.tables[0]


def result_key(
    kind: str,
    name: str,
    described: Sequence[Mapping[str, Any]],
    dataset_version: str,
    params: Mapping[str, Any] = {},  # noqa: B006
    scope: Mapping[str, Any] | None = None,
    settings: Mapping[str, Any] = {},  # noqa: B006
    labels: str = "",
) -> str:
    """The same for calculations that must have the same result: 64 hexadecimal digits, the name of a stored result.

    ``kind`` is "analysis" or "attributes", ``name`` such as "density.map". ``described`` is what ``Plugins.describe``
    returns, so that a server need not run the code of plugins. ``scope`` is the JSON of the page, None for all.
    ``settings`` are those of all plugins, with the changes of the user: ``style.values["plugins"]``. ``labels`` is
    ``labels.version()``. It counts only if the calculation can read labels, so all others stay valid while somebody labels.

    What an analysis asks for with ``ctx.attributes`` is known only when it runs. So every plugin that has attributes
    counts, but for a bundled plugin only the bundled ones.
    """
    from .. import __version__
    from .points import VERSION as POINTS

    id, part = split_name(name)
    if id == "points":  # no plugin, and nothing of a plugin has a part in it
        own, others = {"id": id, "version": str(POINTS)}, []
    else:
        own, others = _that_count(id, described)
    if kind == "analysis":
        (schema,) = [found["parameters"] for found in own["analyses"] if found["id"] == part]
        params = all_parameters(schema, params)
    parts = [
        _MEANING,
        __version__,
        kind,
        name,
        [
            (plugin["id"], plugin["version"], settings.get(plugin["id"]))
            for plugin in [own, *sorted(others, key=lambda plugin: plugin["id"])]
        ],
        params,
        dataset_version,
        scope,
        aero.fingerprint(),
    ]
    if labels and reads_labels(kind, name, described):
        parts.append(labels)
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def reads_labels(kind: str, name: str, described: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the calculation, or attributes that it may ask for, declare ``labels=True``."""
    id, part = split_name(name)
    if id == "points":
        return False
    own, others = _that_count(id, described)
    parts = [found for plugin in (own, *others) for found in plugin["attributes"]]
    if kind == "analysis":
        parts += [found for found in own["analyses"] if found["id"] == part]
    return any(found.get("labels") for found in parts)


def _that_count(
    id: str, described: Sequence[Mapping[str, Any]]
) -> tuple[Mapping[str, Any], list[Mapping[str, Any]]]:
    """The plugin with this id, and the others that a calculation of it may ask for attributes."""
    (own,) = [plugin for plugin in described if plugin["id"] == id]
    others = [
        plugin
        for plugin in described
        if plugin["attributes"] and plugin is not own and (plugin["bundled"] or not own["bundled"])
    ]
    return own, others


# --- Calculating ------------------------------------------------------------------------------------------------


def _complete(style: styles.Style | None) -> styles.Style:
    """With the settings of all plugins, because attributes can ask for those of another plugin."""
    from .load import style_defaults

    return style or styles.load(plugins=style_defaults())


def _stored_or_new(
    attributes: FlightAttributes,
    dataset: Dataset,
    progress: Progress | None,
    style: styles.Style,
    cancel: Cancel,
    asked: tuple[str, ...],
    reading: Reading,
) -> Result:
    folder = _folder_for(attributes, dataset, style, reading)
    result = folder and _load(folder)
    if not result:
        clock = time.monotonic()
        with Context(
            dataset,
            plugin=attributes.plugin,
            style=style,
            progress=progress,
            cancel=cancel,
            asked=(*asked, attributes.name),
            part=attributes,
            reading=reading,
        ) as ctx:
            result = finished(attributes, ctx, _checked(attributes, attributes.function(ctx), ctx), clock)
        if folder and version_of(dataset.path) == dataset.version:
            _store(result, folder)
    result._page_rows = MAX_ROWS
    result.labels = reading.version
    return result


def _checked(attributes: FlightAttributes, returned: Any, ctx: Context) -> Result:
    """A result with one table that is fit for filtering."""
    name = attributes.function.__name__
    result = Result(tables=[returned]) if isinstance(returned, Table) else returned
    if not isinstance(result, Result):
        what = "nothing" if returned is None else type(returned).__name__
        raise PluginError(f"{name} returned {what}. End it with: return ctx.table(name, data)")
    if len(result.tables) != 1 or result.layers or result.charts:
        raise PluginError(f"{name} must return one table, and no layers and charts. Notes and facts are fine")
    (table,) = result.tables
    columns = [column for column in table.arrow.column_names if column != "flight_id"]
    table.check_whole_numbers("flight_id", "flight ids")
    if not columns:
        raise PluginError(f"{name}: the table needs at least one column beside flight_id")
    if len(columns) > MAX_COLUMNS:
        raise PluginError(f"{name}: the table has {len(columns)} columns; at most {MAX_COLUMNS} are possible")
    if len(table) > MAX_ROWS:
        raise PluginError(
            f"{name}: the table has {len(table):,} rows; at most {MAX_ROWS:,} are possible. Give one row per event, not"
            " per position"
        )
    if lists := [column for column in columns if table.kind(column) == "list"]:
        raise PluginError(
            f"{name}: the column {lists[0]} holds lists, by which nobody can filter. Give each value its own row"
        )
    flights = ctx.sql("SELECT flight_id FROM flights").to_arrow_table()["flight_id"]
    ids = table.arrow["flight_id"].cast(pa.int64())
    unknown = pc.filter(ids, pc.invert(pc.is_in(ids, flights)))  # also null
    if len(unknown):
        raise PluginError(
            f"{name}: {len(unknown):,} rows have a flight_id that is not in flights, such as {unknown[0]}"
        )
    arrow = pa.table(
        {**{name: _exact(table.arrow[name]) for name in table.arrow.column_names}, "flight_id": ids}
    )
    table.arrow = arrow.take(pc.sort_indices(ids))
    result.facts = {"Rows": len(table), "Flights with a row": pc.count_distinct(ids).as_py(), **result.facts}
    return result


def _exact(values: pa.ChunkedArray) -> pa.ChunkedArray:
    """Values for which a condition means the same in the page, in SQL and to people.

    The page has only 64 bit numbers, in which a 32 bit 0.1 is a little more than 0.1: it becomes the number with the same
    digits. And an empty text is no value, like null: two choices with the name "No value" help nobody.
    """
    if pa.types.is_floating(values.type) and values.type != pa.float64():
        return values.cast(pa.float32()).cast(pa.string()).cast(pa.float64())
    if pa.types.is_string(values.type):
        return pc.if_else(pc.equal(values, ""), pa.scalar(None, pa.string()), values)
    return values


# --- Storing ----------------------------------------------------------------------------------------------------


def _folder_for(
    attributes: FlightAttributes, dataset: Dataset, style: styles.Style, reading: Reading
) -> Path | None:
    """None if nobody can say later whether the stored table is still right: for a function of a notebook. Labels keep
    their tables themselves."""
    from .load import current

    loaded, owner = current(), attributes.plugin
    if (owner.id != "points" and owner not in loaded.plugins) or not dataset.version:
        return None
    described = loaded.describe()
    key = result_key(
        "attributes",
        attributes.name,
        described,
        dataset.version,
        settings=style.values["plugins"],
        # Of the labels that will be read, so that nothing is stored under the version of others.
        labels=reading.begin() if reads_labels("attributes", attributes.name, described) else "",
    )
    return cache_folder() / "attributes" / key


def _load(folder: Path) -> Result | None:
    try:
        result = Result.load(folder)
        os.utime(folder / "result.json")  # the time of the last use
    except (OSError, ValueError, KeyError, pa.ArrowException):  # not there, or damaged
        return None
    return result


def _store(result: Result, folder: Path) -> None:
    """Without a place to store it, it is calculated again the next time."""
    with contextlib.suppress(OSError):
        result.save(folder, {"id": folder.name})
        _tidy(folder.parent, keep=folder)


def _tidy(store: Path, keep: Path) -> None:
    found, total = [], 0
    for folder in store.iterdir():
        try:
            used = (folder / "result.json").stat().st_mtime
        except OSError:  # not finished, perhaps for ever
            if time.time() - folder.stat().st_mtime > _ABANDONED_S:
                shutil.rmtree(folder, ignore_errors=True)
            continue
        size = sum(file.stat().st_size for file in folder.iterdir())
        found.append((used, size, folder))
        total += size
    for _, size, folder in sorted(found):
        if total > MAX_BYTES and folder != keep:
            shutil.rmtree(folder, ignore_errors=True)
            total -= size
