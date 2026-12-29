"""Aeronautical data: airspaces, navaids, points and procedures, from downloads and own files.

from visualizair import aero

aero.fetch("openaip", "DE")                    # download a country
aero.inspect(["ED_Airspace.xml"])              # what is in this file?
aero.add(["ED_Airspace.xml"])                  # keep it
for found in aero.sets(): print(found)
ds.sql("SELECT name, kind FROM airspaces WHERE name LIKE '%HAMBURG%'")   # in every dataset and analysis

Each download or file becomes a set: ``<data folder>/aero/<source>/<country or name>/<date>/``. Own sources and readers:
``AeroSource`` and ``AeroReader``, added by a plugin with ``@plugin.aero_source`` and ``@plugin.aero_reader``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from .model import (
    ACTIVITIES,
    CLASSES,
    GROUPS,
    KINDS,
    PART_ROLES,
    PROCEDURE_KINDS,
    RULES,
    Activation,
    AeroError,
    AeroMissing,
    AeroReader,
    AeroSource,
    Airspace,
    Document,
    FetchContext,
    Hold,
    Issue,
    Leg,
    Licence,
    Limit,
    Match,
    Navaid,
    NoOptions,
    Period,
    Point,
    Probe,
    Procedure,
    ProcedurePart,
    Progress,
    Record,
    SetFields,
    Volume,
)

# shapely, pyproj and lxml are loaded only by the functions that need them: opening a dataset must not wait for them.
if TYPE_CHECKING:
    import duckdb
    import pyarrow as pa

    from ..plugins import Cancel
    from .imports import Inspection
    from .page import SearchVolume
    from .store import AeroSet

__all__ = [
    "ACTIVITIES",
    "CLASSES",
    "GROUPS",
    "KINDS",
    "PART_ROLES",
    "PROCEDURE_KINDS",
    "RULES",
    "Activation",
    "AeroError",
    "AeroMissing",
    "AeroReader",
    "AeroSource",
    "Airspace",
    "Document",
    "FetchContext",
    "Hold",
    "Issue",
    "Leg",
    "Licence",
    "Limit",
    "Match",
    "Navaid",
    "NoOptions",
    "Period",
    "Point",
    "Probe",
    "Procedure",
    "ProcedurePart",
    "Record",
    "SetFields",
    "Volume",
    "add",
    "fetch",
    "inspect",
    "issues",
    "open_set",
    "readers",
    "remove",
    "sets",
    "sources",
    "volumes_of",
]


#: What ``page_table`` has.
PageTable = Literal["airspaces", "navaids", "points", "procedures", "procedure_legs", "procedure_lines"]


def _nothing(fraction: float, text: str) -> None:
    pass


# ---------------------------------------------------------------- what there is


def sets() -> list[AeroSet]:
    """What is stored on this computer, the newest of a source and country first. ``AeroSet.answer()`` is ``AeroSetInfo``."""
    from .store import stored

    return stored()


def open_set(id: str) -> AeroSet:
    """One set by its id, such as "openaip/DE/2026-12-28". ``AeroMissing`` if there is none."""
    from .store import open_set

    return open_set(id)


def issues(id: str) -> list[dict[str, str]]:
    """What the import could not use or had to change, as ``AeroIssue``. The rejected ones come first."""
    return open_set(id).issues()


def remove(id: str) -> None:
    """Deletes a set from this computer, with the files it was made from."""
    from .store import remove

    remove(id)


def sources() -> dict[str, AeroSource]:
    """Who offers data for download, by id, with those of plugins."""
    from .registry import sources

    return sources()


def readers() -> dict[str, AeroReader]:
    """The readers for files, by id, with those of plugins."""
    from .registry import readers

    return readers()


# ---------------------------------------------------------------- new data


def fetch(source: str, country: str, progress: Progress = _nothing, cancel: Cancel | None = None) -> AeroSet:
    """Downloads one country and stores it. Files that have not changed on the server are not sent again.

    ``cancel`` is a ``visualizair.plugins.Cancel``: ``Cancelled`` is raised soon after ``cancel.cancel()``, also in the middle
    of a download, and nothing is left behind.
    """
    from .imports import fetch

    return fetch(source, country, progress, cancel)


def inspect(
    paths: Sequence[str | Path], options: Mapping[str, Any] | None = None, replace: str | None = None
) -> Inspection:
    """What files are and what is unclear, without storing anything. ``answer()`` is ``AeroInspection``.

    ``replace`` is the id of a set of own files that they are to replace: its options are proposed again where they fit.
    """
    from .imports import inspect

    return inspect(paths, options or {}, replace)


def add(
    paths: Sequence[str | Path],
    options: Mapping[str, Any] | None = None,
    fields: SetFields | Mapping[str, Any] | None = None,
    progress: Progress = _nothing,
    cancel: Cancel | None = None,
    replace: str | None = None,
) -> AeroSet:
    """Reads files of the user and stores them as a set.

    ``fields`` replaces what the files say about themselves: a ``SetFields``, or a dict with names like ``title`` or
    ``effectiveFrom``. ``AeroError`` if an option that has to be confirmed is not in ``options``.

    ``replace`` is the id of a set of own files that the new one takes the place of. Its title, country, publisher and
    licence are kept if ``fields`` does not say something else. If anything fails, it stays as it was.
    """
    from .imports import add

    return add(paths, options or {}, fields, progress, cancel, replace)


def volumes_of(set: AeroSet | str, uid: str, match_key: str | None = None) -> list[SearchVolume]:
    """The volumes of one airspace, for the search for flights through it.

    If the set is gone, the newest one of the same source and country takes its place. There the airspace is found by
    ``uid``, else by ``match_key``. ``AeroMissing`` if it is not there.
    """
    from .page import volumes_of

    return volumes_of(set, uid, match_key)


# ---------------------------------------------------------------- for the engine and the server, may change at any time


def damaged() -> list[dict[str, str]]:
    """``id`` and ``reason`` of what lies there but cannot be used. ``remove`` works for them, too."""
    from .store import damaged

    return damaged()


def clean(older_than_s: float = 3600, process: int | None = None) -> None:
    """Deletes what an import or download left behind when it was killed. Finished sets stay.

    With ``process``, the number of a process that has ended, everything that this one left, however old it is.
    """
    from .store import clean

    clean(older_than_s, process)


def source_answer(source: AeroSource) -> dict[str, Any]:
    """``AeroSourceInfo`` in web/sdk/src/aero/types.ts."""
    from .registry import source_answer

    return source_answer(source)


def page_table(set: AeroSet | str, name: PageTable) -> pa.Table:
    """What the page loads. The columns are in ``page``: ``AIRSPACES`` with one row per volume, ``PROCEDURE_LEGS``, ..."""
    from .page import page_table

    return page_table(open_set(set) if isinstance(set, str) else set, name)


def views(con: duckdb.DuckDBPyConnection) -> None:
    """Creates the views ``airspaces``, ``airspace_volumes``, ``navaids``, ``aero_points``, ``procedures``,
    ``procedure_legs`` and ``procedure_turns`` in a DuckDB connection.

    They cover the newest date of every source and country; the column ``set`` says which. No file is opened before a
    query needs it.
    """
    from .store import create_views

    create_views(con)


def fingerprint() -> str:
    """Changes when what the views show changes. Part of the key of stored results."""
    from .store import fingerprint

    return fingerprint()
