"""Exports: what the filters leave of a recording, as files for other programs.

    vz.export(ds, "out", scope=vz.Scope(altitude_max_m=3000), format="csv")

A folder with ``flights`` and ``points``, and with ``README.txt`` and ``about.json``, which say where the data comes from,
whether it may be passed on, what was filtered, and what every column means. Parquet and CSV can be imported again.
"""

from __future__ import annotations

import datetime as dt
import errno
import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, get_args

import duckdb

from .. import limits
from ..dataset import Dataset, Level, version_of
from ..disk import names_in
from ..plugins.context import Cancel, Context, Progress
from ..plugins.errors import ParameterError
from ..plugins.run import prepared
from ..plugins.scope import Scope, in_words
from ..publish import holds_one_of, publish, working_folder
from ..sql import columns_of, ident, is_disk_full
from . import columns as names
from .about import FORMAT, FORMAT_VERSION, LABELS, File, about_of, files_of, sheet_note, write_about
from .columns import Extras
from .files import CsvFile, GeoJsonFile, ParquetFile, Sink, neutral_name
from .rows import Rows, chosen
from .terms import Terms, terms

if TYPE_CHECKING:
    from ..labels.gold import Gold, Wish
    from ..labels.labelset import LabelSet

__all__ = ["FORMATS", "LEVELS", "Format", "Preview", "Terms", "export", "preview", "terms"]

Format = Literal["parquet", "csv", "geojson", "traffic"]
FORMATS: tuple[str, ...] = get_args(Format)
LEVELS: tuple[str, ...] = get_args(Level)
#: These two hold the lines of flights, so there is nothing to write without positions.
_ONLY_WITH_POINTS = ("geojson", "traffic")
#: Bytes for the database, and the largest share of the memory of the computer.
_MEMORY, _MEMORY_SHARE = 4_000_000_000, 1 / 3
#: Bytes per position at the level raw, at the others, and per flight, measured with two real recordings.
_BYTES = {
    "parquet": (24, 21, 65),
    "csv": (160, 140, 205),
    "geojson": (28, 28, 720),
    "traffic": (22, 18, 0),
}

#: Bytes per flight for its lines in the label set and one column of labels.
_LABEL_BYTES = 400
#: Unit and meaning of columns by name.
Meanings = Mapping[str, tuple[str, str]]

_DETAIL = {
    "raw": "every stored position",
    "5s": "at most one position every 5 seconds",
    "30s": "one position every 30 seconds, and more in turns",
}


@dataclass(frozen=True)
class Preview:
    """What an export would have. The files take about ``bytes``. ``without_labels``: flights that meet the filters and are
    left out because of their labels, None for an export without labels. ``label_columns``: for each column of labels its id as
    ``column``, and as ``without_value`` how many of the flights have no value that counts, by the reason. The reasons are
    those of ``about.json``."""

    flights: int
    rows: int
    bytes: int
    without_labels: int | None = None
    label_columns: list[dict[str, Any]] | None = None


def export(
    dataset: Dataset | str | os.PathLike[str],
    out: str | os.PathLike[str],
    *,
    scope: Scope | None = None,
    format: Format = "parquet",
    level: Level = "raw",
    points: bool = True,
    whole_flights: bool | None = None,
    implausible: bool = False,
    overwrite: bool = False,
    filters: Sequence[str] = (),
    progress: Progress | None = None,
    cancel: Cancel | None = None,
    labels: LabelSet | str | os.PathLike[str] | None = None,
    label_columns: Sequence[str] | None = None,
    checked: bool = False,
    carried: bool = False,
    unlabelled: bool = False,
    anonymous: bool = False,
) -> list[Path]:
    """Write what the filters leave into the new folder ``out``, and return the files.

    ``scope``: the filters, as for analyses. The export has exactly the positions that count under them, or with
    ``whole_flights`` all positions of every flight that has one.
    ``format``: "parquet", "csv", "geojson" (one line per flight, for maps), or "traffic" (one Parquet file with the names and
    units of the Python library traffic).
    ``level``: "raw" for every position, or the thinner "5s" and "30s". ``points=False`` writes only the list of flights.
    Positions and altitudes that no aircraft can have had are left out. ``implausible`` keeps them, with a mark (only raw).
    ``filters``: what else to say about the choice of flights in the README, one line each.

    ``labels``: a label set, by its name or folder. Then this is a set of flights for teaching or testing a classifier: only
    flights with a value in all its columns, or in ``label_columns``, and the values are columns of the export. The folder
    ``labels`` in it is a label set with everything that people have said about these flights. ``whole_flights`` is then
    the default. ``checked``: only values on which two people or a decision agree. ``carried``: also values that were
    given for a longer or shorter flight. ``unlabelled``: also flights without a value. ``anonymous``: without the names
    of the people. Labels of rules are never a value.

    The folder appears when it is complete. ``overwrite`` replaces an older export, never another folder, and never one
    to which somebody has added something.
    """
    dataset, scope = _checked(dataset, scope, format, level, points, implausible)
    wish = _wish(labels, label_columns, checked, carried, unlabelled, anonymous)
    whole_flights = whole_flights if whole_flights is not None else wish is not None
    target = Path(out).expanduser().absolute()
    _check_target(target, dataset, overwrite)
    cancel = cancel or Cancel()
    with (
        working_folder(target, "export") as work,
        # Inside, because it looks at the disk before the files are deleted.
        _explained_failures(dataset, target),
        _limited(dataset),
        prepared(dataset, cancel),
        _choosing(dataset, scope, whole_flights, progress, cancel, wish) as (ctx, gold),
    ):
        finished = work / "export"
        finished.mkdir()
        about = {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            **_origin(dataset),
            "content": {
                "format": format,
                "level": level,
                "points": points,
                "whole_flights": whole_flights,
                "implausible": implausible,
            },
            **_filters(ctx, scope, filters, gold),
        }
        _write(ctx, finished, about, gold)
        ctx.progress(1.0, "Done")
        # Both again, because an export can take long.
        _check_recording(dataset)
        _check_target(target, dataset, overwrite)
        publish(finished, target, work, replace=target.exists())
    # With labels there is a folder in it too.
    return sorted(
        (file for file in target.rglob("*") if file.is_file()),
        key=lambda file: file.relative_to(target).as_posix(),
    )


def preview(
    dataset: Dataset | str | os.PathLike[str],
    *,
    scope: Scope | None = None,
    format: Format = "parquet",
    level: Level = "raw",
    points: bool = True,
    whole_flights: bool | None = None,
    implausible: bool = False,
    cancel: Cancel | None = None,
    labels: LabelSet | str | os.PathLike[str] | None = None,
    label_columns: Sequence[str] | None = None,
    checked: bool = False,
    carried: bool = False,
    unlabelled: bool = False,
    anonymous: bool = False,
) -> Preview:
    """How many flights and positions ``export`` would write, exactly, and about how many bytes."""
    dataset, scope = _checked(dataset, scope, format, level, points, implausible)
    wish = _wish(labels, label_columns, checked, carried, unlabelled, anonymous)
    whole_flights = whole_flights if whole_flights is not None else wish is not None
    cancel = cancel or Cancel()
    with (
        prepared(dataset, cancel),
        _choosing(dataset, scope, whole_flights, None, cancel, wish) as (ctx, gold),
    ):
        rows = Rows(ctx, level, implausible).total if points else 0
        raw, coarse, per_flight = _BYTES[format]
        if gold:
            per_flight += _LABEL_BYTES * len(gold.names) // 4
        size = rows * (raw if level == "raw" else coarse) + ctx.flights * per_flight
        if not gold:
            return Preview(ctx.flights, rows, size)
        return Preview(ctx.flights, rows, size, gold.left_out, gold.without_values())


@contextmanager
def _choosing(
    dataset: Dataset,
    scope: Scope,
    whole_flights: bool,
    progress: Progress | None,
    cancel: Cancel,
    wish: Wish | None,
) -> Iterator[tuple[Context, Gold | None]]:
    gold = None
    if wish:
        from ..labels.gold import Gold

        gold = Gold(dataset, wish)
    with chosen(dataset, scope, whole_flights, progress, cancel, gold) as ctx:
        yield ctx, gold


# --- Checks -----------------------------------------------------------------------------------------------------


def _checked(
    dataset: Any, scope: Any, format: str, level: str, points: bool, implausible: bool
) -> tuple[Dataset, Scope]:
    for name, value, known in (("format", format, FORMATS), ("level", level, LEVELS)):
        if value not in known:
            raise ParameterError(f"{name} must be one of {', '.join(known)}, not {value!r}")
    if not points and format in _ONLY_WITH_POINTS:
        raise ParameterError(
            f"The format {format} holds the tracks of the flights. For a list of flights alone, choose parquet or csv."
        )
    if implausible and (level != "raw" or not points):
        raise ParameterError(
            "Implausible positions are stored only at the level raw. Choose it, with positions."
        )
    if implausible and format in _ONLY_WITH_POINTS:
        raise ParameterError(
            f"The format {format} has no mark for implausible positions, so they would look real. Choose parquet or csv."
        )
    if scope is not None and not isinstance(scope, Scope):
        raise ParameterError(f"scope must be a vz.Scope, not {type(scope).__name__}")
    return dataset if isinstance(dataset, Dataset) else Dataset(dataset), scope or Scope()


def _wish(
    labels: Any,
    columns: Sequence[str] | None,
    checked: bool,
    carried: bool,
    unlabelled: bool,
    anonymous: bool,
) -> Wish | None:
    given = {
        "label_columns": columns,
        "checked": checked,
        "carried": carried,
        "unlabelled": unlabelled,
        "anonymous": anonymous,
    }
    if labels is None:
        if name := next((name for name, value in given.items() if value), None):
            raise ParameterError(f"{name} is about labels. Say of which label set: labels=...")
        return None
    from ..labels import LabelSet, open
    from ..labels.gold import Wish

    return Wish(
        labels if isinstance(labels, LabelSet) else open(labels),
        columns,
        checked,
        carried,
        unlabelled,
        anonymous,
    )


def _check_target(target: Path, dataset: Dataset, overwrite: bool) -> None:
    if not target.exists():
        return
    if not target.is_dir():
        raise ParameterError(f"{target} is a file. Choose a folder.")
    if not names_in(target):
        return
    about = about_of(target)
    if about is None:
        raise ParameterError(
            f"{target} is not empty and not an export, so it will not be replaced. Choose another folder."
        )
    if not overwrite:
        raise ParameterError(f"{target} already exists. Choose another folder or allow overwriting.")
    if holds_one_of(target, [dataset.path]):
        raise ParameterError(
            f"The dataset lies inside {target}, which would be replaced. Choose another folder."
        )
    if others := [name for name in names_in(target) if name not in files_of(about)]:
        named = ", ".join(others[:5]) + (f" and {len(others) - 5:,} more" if len(others) > 5 else "")
        raise ParameterError(
            f"{target} holds more than the older export and will not be replaced, because this would be lost: {named}."
            " Move it, or choose another folder."
        )
    if about.get("labels"):
        from ..labels.gold import is_as_written

        if not is_as_written(target):
            raise ParameterError(
                f"The labels in {target / LABELS} have changed since the export, so it will not be replaced. Merge them into"
                f" your label set first, and then remove the folder: visualizair labels merge {target / LABELS} SET"
            )


def _check_recording(dataset: Dataset) -> None:
    if version_of(dataset.path) != dataset.version:
        raise OSError(
            f"The recording {dataset.path} was removed or replaced during the export. Nothing was written."
        )


@contextmanager
def _limited(dataset: Dataset) -> Iterator[None]:
    """What does not fit goes to the disk. Whoever has set a lower limit keeps it."""
    before = dataset.sql("SELECT current_setting('memory_limit')").fetchall()[0][0]
    wish = limits.memory(_MEMORY, _MEMORY_SHARE)
    dataset.sql(f"SET memory_limit = '{wish} B'")
    if dataset.sql(f"SELECT parse_formatted_bytes('{before}') < {wish}").fetchall()[0][0]:
        dataset.sql(f"SET memory_limit = '{before}'")
    try:
        yield
    finally:
        dataset.sql(f"SET memory_limit = '{before}'")


@contextmanager
def _explained_failures(dataset: Dataset, target: Path) -> Iterator[None]:
    try:
        yield
    except (duckdb.Error, OSError) as error:
        _check_recording(dataset)
        if not isinstance(error, duckdb.IOException | OSError):
            raise
        if not is_disk_full(error, target.parent):
            if isinstance(error, OSError):
                raise
            raise OSError(f"Reading or writing a file failed: {error}") from error
        full = OSError(
            f"The disk with {target.parent} is full. Nothing was written. Make room, or export less: stricter filters, the"
            " detail 30s, or the format parquet, which takes the least."
        )
        full.errno = errno.ENOSPC
        raise full from error


# --- Content ----------------------------------------------------------------------------------------------------


def _origin(dataset: Dataset) -> dict[str, Any]:
    from .. import __version__

    found = terms(dataset)
    manifest = dataset.manifest
    areas = [source.get("area") for source in manifest["sources"]]
    return {
        "visualizair_version": __version__,
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "redistributable": found.redistributable,
        "terms": list(found.sentences),
        "sources": list(found.sources),
        "area": manifest["options"].get("area")
        or (areas[0] if areas.count(areas[0]) == len(areas) else None),
    }


def _filters(ctx: Context, scope: Scope, others: Sequence[str], gold: Gold | None) -> dict[str, Any]:
    """The scope for programs, and all filters in words."""
    others = [" ".join("".join(c if c.isprintable() else " " for c in text).split())[:300] for text in others]
    others = [text for text in others if text]
    answer = scope.answer(ctx.flights)
    words = [in_words(answer), *others]
    if scope.flights is not None and not others:  # the page names the filters that have chosen them
        words.append(f"flights chosen one by one: {len(scope.flights):,}")
    if gold and not gold.wish.unlabelled:
        words.append(f"flights with a label: {', '.join(gold.titles)}")
    return {"scope": answer, "filters": others, "filters_in_words": "; ".join(word for word in words if word)}


def _write(ctx: Context, folder: Path, about: dict[str, Any], gold: Gold | None) -> None:
    content = about["content"]
    format, level = content["format"], content["level"]
    columns = ctx.dataset.manifest["extra_columns"]
    labels = gold.names if gold else {}
    extras = Extras(tuple(columns["flights"]), tuple(columns["points"]), labels)
    meanings = gold.explained() if gold else {}
    rows, notes, files = None, [], []
    if content["points"]:
        ctx.progress(0.0, "Counting the positions")
        rows = Rows(ctx, level, content["implausible"])
        notes = _notes(content, ctx)
        if empty := ctx.flights - rows.flights:
            notes.append(
                f"Flights without a position in this export, because they were seen only between two of them: {empty:,}."
            )
    if format == "geojson":
        files.append(_geojson(ctx, folder, rows, extras, notes, meanings))
    else:
        if rows is not None:
            files.append(_points(ctx, folder, rows, extras, format, level, meanings))
        if format != "traffic":
            files.insert(0, _flights(ctx, folder, rows, extras, format, meanings))
    if format == "csv":
        notes += _csv_notes(rows)
    if rows is None:
        period = ctx.sql('SELECT min(start), max("end") FROM scoped_flights').fetchall()[0]
        period = None if None in period else period
    else:
        period = rows.time_range()
    about |= {
        "flights": ctx.flights,
        "positions": rows and rows.total,
        "time_range": period and [moment.isoformat() for moment in period],
    }
    if gold:
        from ..labels.gold import write_sums

        own = [*columns["flights"], *columns["points"]]
        gold.write(folder, terms(ctx.dataset))
        about["labels"] = gold.about(own, {column[0] for file in files for column in file.columns})
        notes += gold.notes(own)
    write_about(folder, about, files, notes)
    if gold:
        write_sums(folder)


def _notes(content: Mapping[str, Any], ctx: Context) -> list[str]:
    """What nobody should have to find out the hard way."""
    notes = [f"Detail {content['level']}: {_DETAIL[content['level']]}."]
    if content["whole_flights"]:
        notes.append(
            "Whole flights: all positions of every flight that meets the filters, also those that do not meet them."
        )
    elif ctx.scope.limits_points:
        notes.append(
            "Only the positions that meet the filters are here, so tracks can begin, end or have holes where the filters cut"
            " them. What is said about a flight as a whole, such as its start, end and distance, counts for all of it."
        )
        if (ctx.scope.altitude_min_m, ctx.scope.altitude_max_m) != (None, None):
            notes.append(
                "Positions without an altitude, such as most of those on the ground, do not meet a filter by altitude and are"
                " left out."
            )
    if content["implausible"]:
        notes.append(
            "POSITIONS AND ALTITUDES THAT NO AIRCRAFT CAN HAVE HAD ARE STILL IN IT, because the export was asked to keep them. Use"
            " only rows in which plausible is true, and altitudes only where altitude_plausible is true."
        )
    else:
        notes.append(
            "Positions that no aircraft can have had, such as errors in the reception, are left out, and so are impossible"
            " altitudes."
        )
    return notes


def _csv_notes(rows: Rows | None) -> list[str]:
    file = "flights.csv" if rows is None else "points.csv"
    notes = [
        "Text files in UTF-8 with commas, points in numbers, and times such as 2026-07-01T06:30:00.000000Z. Times without the Z"
        " are from a source that does not name their zone.",
        "A text that begins with = + - or @ has an apostrophe in front, so that no spreadsheet runs it as a formula.",
        "READ icao24, track_key AND squawk AS TEXT. Many programs take addresses such as 4690e4 and 040060 for numbers and"
        " change them without a word. The next three lines show how. Parquet files do not have this problem.",
        f'Python: pd.read_csv("{file}", dtype={{"icao24": str, "track_key": str, "squawk": str}})',
        f'R: t <- "character"; read.csv("{file}", colClasses = c(icao24=t, track_key=t, squawk=t))',
        "Excel: not by double click, but Data > From Text/CSV > Transform Data, and there the type Text for these columns.",
    ]
    if rows is not None and (note := sheet_note(rows.total + 1)):
        notes.append(note)
    return notes


def _flights(
    ctx: Context, folder: Path, rows: Rows | None, extras: Extras, format: str, meanings: Meanings
) -> File:
    selected = names.flight_columns(extras)
    if rows is None:
        del selected[names.EXPORTED]
    query = _flight_query(_named_for(format, selected), rows is not None)
    sink = _open(ctx, folder / f"flights.{format}", format)
    with _closing(sink):
        sink.add(f"{query} ORDER BY f.flight_id")
    title = "One row per flight."
    if rows is not None:
        title += f" The positions are in points.{format}, with the same flight_id."
    known = {**names.FLIGHTS, **meanings}
    return File(f"flights.{format}", title, ctx.flights, _described(ctx, query, known))


def _flight_query(columns: Mapping[str, str], with_counts: bool) -> str:
    values = ", ".join(f"{sql} AS {ident(name)}" for name, sql in columns.items())
    counts = " LEFT JOIN _exported e USING (flight_id)" if with_counts else ""
    return f"SELECT {values} FROM scoped_flights f{counts}"


def _points(
    ctx: Context, folder: Path, rows: Rows, extras: Extras, format: str, level: str, meanings: Meanings
) -> File:
    if format == "traffic":
        name, selected, known = "traffic.parquet", names.traffic_columns(extras, level), names.TRAFFIC
        title = (
            "One row per position, sorted by flight and time, with the names and units of the Python library traffic:"
            ' Traffic.from_file("traffic.parquet").'
        )
    else:
        name, selected = f"points.{format}", names.point_columns(extras, level, rows.marked)
        known = names.POINTS
        title = (
            "One row per position, sorted by flight and time. This file can be used alone."
            " To use it in visualizAIR again: visualizair import THIS_FOLDER --out NEW_FOLDER"
        )
    selected = _named_for(format, selected)
    sink = _open(ctx, folder / name, format)
    with _closing(sink):
        for done, flights in _each(ctx, rows):
            sink.add(rows.select(selected, flights))
            ctx.progress(done, "Writing the positions")
    known = {**known, **meanings}
    return File(name, title, rows.total, _described(ctx, rows.select(selected, "IS NULL"), known))


def _geojson(
    ctx: Context, folder: Path, rows: Rows, extras: Extras, notes: list[str], meanings: Meanings
) -> File:
    selected = names.flight_columns(extras)
    query = _flight_query(selected, True)
    line = ("flight_id", "timestamp", "latitude", "longitude", "altitude_m", "gap_before")
    sink = GeoJsonFile(ctx._con, folder / "flights.geojson", ctx._cancel.check)
    with _closing(sink):
        for done, flights in _each(ctx, rows):
            sink.add(
                f"{query} WHERE f.flight_id {flights} ORDER BY f.flight_id",
                rows.select({name: f"p.{name}" for name in line}, flights),
            )
            ctx.progress(done, "Writing the tracks")
    notes.append(
        "The third number of a position is the pressure altitude in metres (1013.25 hPa), not the height above the ellipsoid."
        " A position without altitude, as on the ground, has that of the position before it."
    )
    notes.append(
        "Lines are broken where reception was lost, where the filters left something out, and at the 180th meridian."
        " GeoJSON has no place for the time of each position. Parquet and CSV have it."
    )
    if sink.left_out:
        notes.append(
            "Positions that make no line, because they stand alone between two such breaks or the aircraft did not move, are"
            f" missing: {sink.left_out:,}."
        )
    title = "One feature per flight (RFC 7946), for QGIS and other maps. Its properties are:"
    known = {**names.FLIGHTS, **meanings}
    return File("flights.geojson", title, ctx.flights, _described(ctx, query, known))


def _each(ctx: Context, rows: Rows) -> Iterator[tuple[float, str]]:
    """The chunks, each with the share that is done after it. An export without flights has one without rows."""
    chunks = list(rows.chunks()) or [(0.0, "IS NULL")]
    for (_, flights), done in zip(chunks, [*(done for done, _ in chunks[1:]), 1.0], strict=True):
        ctx._cancel.check()
        yield done, flights


def _named_for(format: str, columns: Mapping[str, str]) -> Mapping[str, str]:
    """A spreadsheet runs the name of a column too."""
    return {neutral_name(name): sql for name, sql in columns.items()} if format == "csv" else columns


def _open(ctx: Context, file: Path, format: str) -> CsvFile | ParquetFile:
    return (CsvFile if format == "csv" else ParquetFile)(ctx._con, file, ctx._cancel.check)


@contextmanager
def _closing(sink: Sink | GeoJsonFile) -> Iterator[None]:
    try:
        yield
    except BaseException:
        with suppress(Exception):  # the file is removed anyway, but Windows does not remove an open one
            sink.close()
        raise
    sink.close()


def _described(
    ctx: Context, query: str, known: Mapping[str, tuple[str, str]]
) -> list[tuple[str, str, str, str]]:
    return [
        (name, type_, *names.explained(name, known))
        for name, type_ in columns_of(ctx._con, f"({query})").items()
    ]
