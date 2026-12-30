"""Inspect and import: the order of the steps, the working folder and the manifest."""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import duckdb

from .. import __version__, limits, patient
from ..dataset import FORMAT, FORMAT_VERSION, MANIFEST, Dataset, is_dataset
from ..disk import files_in
from ..publish import holds_one_of, publish, working_folder
from ..sources.base import (
    ImportOptions,
    Inspection,
    Licence,
    Question,
    ReadContext,
    ReaderError,
    TrajectoryReader,
    find_reader,
)
from ..sql import MACROS, is_disk_full, literal, switch_off_progress_bar
from . import write
from .clean import keep_rows, mark_implausible
from .edges import Edges, find_edges, note_extent, reason_sql
from .flights import collect_flights, constant_extras, finish_flights, register_source_tables
from .inputs import PathLike, expand_paths, group_by_folder, make_options
from .kept import Kept, as_downloaded
from .levels import build_points
from .split import split_flights
from .stage import Extra, Group, Stage, inspect_groups

Progress = Callable[[float, str], None]

#: For DuckDB, if the user does not say it: so much, but at most half of what there is. The rest is for readers.
MEMORY = 4_000_000_000
#: Memory that one row of a batch needs in the most demanding step, measured with some room to spare.
BYTES_PER_ROW = 800
#: DuckDB needs memory per thread, above all for writing partitions.
MEMORY_PER_THREAD = 500_000_000
#: The staged points are cut into at most so many slots of days, because each open slot costs memory.
MAX_SLOTS = 48


@dataclass(frozen=True)
class Origin:
    """Where files are from that were downloaded for this import."""

    #: For the manifest, under ``download``. JSON.
    facts: dict[str, Any]
    #: Name and licence of the source, in case that the files do not know them.
    name: str
    licence: Licence
    #: What to write for the path of a file, because the folder of the download does not stay where it is.
    path_of: Callable[[Path], str]


class OpenQuestions(ReaderError):
    """The import needs answers from the user first. ``questions`` holds them one by one."""

    def __init__(self, questions: Sequence[Question]):
        self.questions = list(questions)
        lines = [f"- {q.text} Answer with {_answer_in_python(q)}" for q in self.questions]
        super().__init__("The import needs answers to these questions:\n" + "\n".join(lines))


def _answer_in_python(question: Question) -> str:
    value = " or ".join(repr(choice) for choice in question.choices) or "'...'"
    return (
        f"{question.option}={{{question.key!r}: {value}}}" if question.key else f"{question.option}={value}"
    )


def inspect_tracks(paths: PathLike | Iterable[PathLike], **options: Any) -> Inspection:
    """Find out what the files are, without writing anything: reader, columns, units, open questions."""
    kept = as_downloaded(expand_paths(paths), make_options(options))
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    switch_off_progress_bar(con)
    con.execute("SET temp_directory = ''")  # otherwise DuckDB may write a folder .tmp where the user works
    try:
        _, found, _ = _inspected(con, kept.inputs, kept.options, _origin_of(kept))
        found.notes = [*kept.notes, *found.notes]
        return found
    finally:
        con.close()


def import_tracks(
    paths: PathLike | Iterable[PathLike],
    out: PathLike,
    *,
    overwrite: bool = False,
    progress: Progress | None = None,
    **options: Any,
) -> Dataset:
    """Import trajectories into a new dataset folder and open it.

    ``paths`` are files, folders or wildcards; ``options`` are the fields of ``ImportOptions``. The folder ``out``
    appears only when the import is complete. ``overwrite`` replaces an existing dataset, never another folder.
    Raises ``OpenQuestions`` if the files leave something open that only you can know.

    Files that ``download`` has kept lie beside an ``import-options.json``, which is used. Your own ``options`` go first.
    """
    return import_from(paths, out, make_options(options), overwrite=overwrite, progress=progress)


def import_from(
    paths: PathLike | Iterable[PathLike],
    out: PathLike,
    settings: ImportOptions,
    *,
    overwrite: bool = False,
    progress: Progress | None = None,
    origin: Origin | None = None,
    finishing: Callable[[], None] = lambda: None,
) -> Dataset:
    """The same with checked options, and for files that were downloaded with their ``origin``.

    ``finishing`` is called when the new dataset is about to take its place. From then on nothing may interrupt the import,
    because it could no longer say that nothing was written.
    """
    inputs, notes = expand_paths(paths), []
    if origin is None:
        kept = as_downloaded(inputs, settings)
        inputs, settings, notes, origin = kept.inputs, kept.options, kept.notes, _origin_of(kept)
    target = Path(out).expanduser().resolve()
    check_target(target, inputs, overwrite)
    report = progress or (lambda fraction, text: None)
    with working_folder(target, "import") as work, _connection(settings, work) as con:
        finished = work / "dataset"
        finished.mkdir()
        with _explained_failures(settings, target):
            _import(con, inputs, settings, work, finished, report, origin, notes)
        check_target(target, inputs, overwrite)  # again, because an import can take long
        finishing()
        publish(finished, target, work, overwrite)
    report(1.0, "Done")
    return Dataset(target)


def _origin_of(kept: Kept) -> Origin | None:
    return Origin(kept.facts, kept.facts["title"], kept.licence, str) if kept.facts else None


def _inspected(
    con: duckdb.DuckDBPyConnection, inputs: Sequence[Path], options: ImportOptions, origin: Origin | None
) -> tuple[TrajectoryReader, Inspection, ImportOptions]:
    """Whoever has downloaded the files knows whose they are, so the reader need neither ask the user nor guess."""
    reader, found = find_reader(con, inputs, options)
    if origin is None or found.origins:
        return reader, found, options
    known: dict[str, str] = {}
    if not options.source_name:
        known["source_name"] = found.source_name or origin.name
    if not (options.licence or found.licence):
        known["licence"] = origin.licence.name
    if not known:
        return reader, found, options
    informed = options.model_copy(update=known)
    reader, again = find_reader(con, inputs, informed)
    if found.licence and not again.licence:  # several licences that belong to no single name
        return reader, found, options
    return reader, again, informed


# --- Folders and connection -------------------------------------------------------------------------------------


def check_target(target: Path, inputs: Sequence[Path], overwrite: bool) -> None:
    """Whether an import may write there. Whoever has to fetch the input first can ask before that."""
    if not target.exists():
        return
    if not overwrite:
        raise ReaderError(f"{target} already exists. Choose another folder or allow overwriting.")
    if not is_dataset(target):
        raise ReaderError(
            f"{target} is not a visualizair dataset and will not be replaced. Choose another folder."
        )
    if holds_one_of(target, inputs):
        raise ReaderError(f"The input lies inside {target}, which would be replaced. Choose another folder.")


@contextmanager
def _explained_failures(options: ImportOptions, target: Path) -> Iterator[None]:
    """Say what to do when the computer is too small. Other errors of DuckDB are mistakes of ours and stay as they are."""
    try:
        yield
    except duckdb.OutOfMemoryException as error:
        raise ReaderError(
            f"The import ran out of memory at {options.memory_limit or f'{_memory(options) / 1e9:.2g}GB'}. Raise memory_limit or lower threads. ({error})"
        ) from error
    except duckdb.IOException as error:
        if is_disk_full(error, target.parent):
            raise OSError(
                f"The disk with {target.parent} is full. An import needs free space of three to six times the size of the "
                f"finished dataset. ({error})"
            ) from error
        raise OSError(f"Reading or writing a file failed: {error}") from error


@contextmanager
def _connection(options: ImportOptions, work: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    memory = _memory(options)
    threads = options.threads or max(1, min(limits.processors(), memory // MEMORY_PER_THREAD))
    con = duckdb.connect()
    try:
        con.execute("SET TimeZone = 'UTC'")
        switch_off_progress_bar(con)
        con.execute(f"SET memory_limit = '{memory} B'")
        con.execute(f"SET threads = {threads}")
        con.execute(f"SET temp_directory = {literal(str(work / 'spill'))}")
        for macro in MACROS:
            con.execute(macro)
        yield con
    finally:
        con.close()


def _memory(options: ImportOptions) -> int:
    return _bytes(options.memory_limit) if options.memory_limit else limits.memory(MEMORY, 1 / 2)


def _bytes(text: str) -> int:
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([KMGT]?)(i?)B\s*", text, re.IGNORECASE)
    if not match or float(match[1]) == 0:
        raise ReaderError(f"memory_limit is {text!r}, but must be a size such as '4GB' or '800MB'")
    number, prefix, binary = match.groups()
    return int(float(number) * (1024 if binary else 1000) ** " KMGT".index(prefix.upper() or " "))


# --- The import -------------------------------------------------------------------------------------------------


def _import(
    con: duckdb.DuckDBPyConnection,
    inputs: Sequence[Path],
    options: ImportOptions,
    work: Path,
    dataset: Path,
    progress: Progress,
    origin: Origin | None = None,
    notes: Sequence[str] = (),
) -> None:
    progress(0.0, "Inspecting the input")
    reader, inspection, options = _inspected(con, inputs, options, origin)
    _require_answers(inspection)
    folders = group_by_folder(inspection.files)
    if origin and len(folders) == 1:  # the name of its hidden folder says nothing
        folders = {origin.name: inspection.files}
    groups = inspect_groups(reader, con, inspection, folders, options)
    for group in groups:
        _require_answers(group.inspection)
    groups[0].inspection.notes[:0] = notes

    reported: Counter[str] = Counter()
    stage = Stage(con, work / "input", options)
    stage.folder.mkdir()
    threads = con.execute("SELECT current_setting('threads')").fetchall()[0][0]
    for number, group in enumerate(groups):
        share = _part(progress, 0.02 + 0.18 * number / len(groups), 0.18 / len(groups))
        share(0.0, f"Reading {len(group.inspection.files):,} files from {group.name}")
        scratch = work / f"reader-{number}"
        scratch.mkdir()
        context = ReadContext(
            con,
            scratch,
            threads,
            lambda name, n: reported.update({name: n}),
            share,
            group.inspection.notes.append,
        )
        stage.add(number, reader.read(group.inspection, options, context))
        patient.remove_folder(scratch)

    _require_rows(stage, reported)
    extras = stage.extras()
    slot = _days_per_slot(con, stage, options)
    counts = _process(con, stage, extras, options, work / "points", slot, _part(progress, 0.2, 0.55))
    edges = find_edges(con, stage.files(), options, len(groups))
    patient.remove_folder(stage.folder)  # a third of the disk space needed from here on
    of_flights = constant_extras(con, extras)
    areas = {number: group.inspection.area for number, group in enumerate(groups)}
    reasons = (reason_sql("first", edges, options, areas), reason_sql("last", edges, options, areas))
    counts["removed"].update(finish_flights(con, options, reasons, of_flights))
    if not con.execute("SELECT count(*) FROM flights").fetchall()[0][0]:
        raise ReaderError("No flights are left after leaving out vehicles and aircraft that never fly.")

    of_points = [extra for extra in extras if extra not in of_flights]
    write.write_points(
        con, work / "points", dataset, slot, _batch_rows(options), of_points, _part(progress, 0.75, 0.24)
    )
    progress(0.99, "Checking the result")
    write.check_points(con, dataset)
    write.write_flights(con, dataset, of_flights)
    write.write_coverage(con, dataset, [group.name for group in groups])
    manifest = _manifest(con, options, groups, edges, counts, reported, of_points, of_flights, origin)
    manifest["files"] = write.file_list(dataset)
    (dataset / MANIFEST).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _require_answers(inspection: Inspection) -> None:
    if not inspection.ready:
        raise OpenQuestions(inspection.questions)


def _require_rows(stage: Stage, reported: Counter[str]) -> None:
    if stage.usable_rows():
        return
    left_out = reported + stage.removed()
    reasons = ", ".join(f"{rule.replace('_', ' ')} {n:,}" for rule, n in left_out.items()) or "none"
    raise ReaderError(
        f"No usable positions are left in the input. Rows left out: {reasons}. If you set an area or a time range, check "
        "it: an area is west, south, east, north in degrees, times are UTC, and end is the first moment not to keep."
    )


def _days_per_slot(con: duckdb.DuckDBPyConnection, stage: Stage, options: ImportOptions) -> int:
    """So many days are staged together that a slot has about as many rows as a batch."""
    rows, days = con.execute(
        f"""SELECT count(*), date_diff('day', min(timestamp)::DATE, max(timestamp)::DATE) + 1
            FROM {stage.files()} WHERE removed_by IS NULL"""
    ).fetchall()[0]
    return max(1, days * _batch_rows(options) // rows, -(-days // MAX_SLOTS))


def _batch_rows(options: ImportOptions) -> int:
    return max(100_000, _memory(options) // BYTES_PER_ROW)


def _process(
    con: duckdb.DuckDBPyConnection,
    stage: Stage,
    extras: Sequence[Extra],
    options: ImportOptions,
    folder: Path,
    days_per_slot: int,
    progress: Progress,
) -> dict[str, Counter[str]]:
    """Clean, split and thin the tracks batch by batch. Fills ``flight_facts`` and writes staged points."""
    register_source_tables(con, stage.aircraft, stage.flights)
    folder.mkdir()
    removed, marked = stage.removed(), Counter()
    batches = stage.batches(_batch_rows(options))
    next_flight = 1
    for number, (_, files) in enumerate(batches):
        progress(number / len(batches), f"Cleaning and splitting, part {number + 1} of {len(batches)}")
        removed.update(keep_rows(con, files, extras, stage.settled))
        marked.update(mark_implausible(con, options))
        next_flight = split_flights(con, options, next_flight, stage.settled)
        build_points(con, options)
        note_extent(con)
        collect_flights(con, extras)
        write.stage_points(con, folder, number, days_per_slot)
        con.execute("DROP TABLE points")
    return {"removed": removed, "marked": marked}


def _manifest(
    con: duckdb.DuckDBPyConnection,
    options: ImportOptions,
    groups: Sequence[Group],
    edges: dict[int, Edges],
    counts: dict[str, Counter[str]],
    reported: Counter[str],
    of_points: Sequence[Extra],
    of_flights: Sequence[Extra],
    origin: Origin | None,
) -> dict[str, Any]:
    total, *levels, start, end = con.execute("""
        SELECT count(*), sum(n_points_raw)::BIGINT, sum(n_points_5s)::BIGINT, sum(n_points_30s)::BIGINT,
            min(start), max("end") FROM flights""").fetchall()[0]
    rows = dict(zip(("raw", "5s", "30s"), levels, strict=True))
    removed = {rule: n for rule, n in counts["removed"].items() if not rule.endswith("_flights")}
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "visualizair_version": __version__,
        "libraries": write.library_versions(),
        "time_range": [start.isoformat(), end.isoformat()],
        "box": _box(con),
        "rows": rows,
        "counts": {
            "input_rows": sum(removed.values()) + rows["raw"],
            "removed": removed,
            "marked": dict(counts["marked"]),
            "reported_by_reader": dict(reported),
            "flights": _flight_counts(con, total, counts["removed"]),
        },
        "extra_columns": {
            "points": {e.name: e.type for e in of_points},
            "flights": {e.name: e.type for e in of_flights},
        },
        # Only in recordings that visualizAIR has downloaded itself. Older versions pass over it.
        **({"download": origin.facts} if origin else {}),
        "sources": [
            _source(group, options, edges.get(number), origin) for number, group in enumerate(groups)
        ],
        "options": options.model_dump(mode="json"),
    }


def _box(con: duckdb.DuckDBPyConnection) -> dict[str, float | None]:
    """The box around all flights. Like that of a flight, it has west > east if it crosses the 180th meridian."""
    crosses_180, crosses_0, west, east, west_360, east_360, south, north = con.execute("""
        SELECT coalesce(bool_or(west > east), false), coalesce(bool_or(west <= east AND west < 0 AND east >= 0), false),
            min(west), max(east), min((west + 360) % 360), max((east + 360) % 360), min(south), max(north)
        FROM flights""").fetchall()[0]
    if crosses_180 and crosses_0:
        west, east = -180.0, 180.0
    elif crosses_180:  # counted from 0 to 360 degrees, none of the flights is cut in two
        west, east = ((degrees + 180) % 360 - 180 for degrees in (west_360, east_360))
    return {"west": west, "south": south, "east": east, "north": north}


def _flight_counts(con: duckdb.DuckDBPyConnection, total: int, removed: Counter[str]) -> dict[str, Any]:
    def per(column: str) -> dict[str, int]:
        return dict(con.execute(f"SELECT {column}, count(*) FROM flights GROUP BY 1 ORDER BY 1").fetchall())

    left_out = {rule.removesuffix("_flights"): n for rule, n in removed.items() if rule.endswith("_flights")}
    columns = ("kind", "split_by", "start_reason", "end_reason")
    return {"total": total, "left_out": left_out, **{column: per(column) for column in columns}}


def _source(
    group: Group, options: ImportOptions, edges: Edges | None, origin: Origin | None = None
) -> dict[str, Any]:
    """What is known about one input group. What the user states about origin and licence wins, unless the files know it."""
    inspection = group.inspection
    licence = inspection.licence
    if options.licence and not inspection.origins:
        licence = Licence(options.licence)
        if origin and origin.licence.name == options.licence:
            licence = origin.licence  # with the attribution, which an option cannot hold
    path_of = origin.path_of if origin else str
    return {
        "input_group": group.name,
        "name": options.source_name or inspection.source_name,
        "licence": asdict(licence) if licence else None,
        "origins": [asdict(origin) for origin in inspection.origins],
        "area": inspection.area and inspection.area.model_dump(),
        "reader": inspection.reader,
        "variant": inspection.variant,
        "columns": [asdict(column) for column in inspection.columns],
        "extras": inspection.extras,
        "notes": inspection.notes,
        "edges": edges.as_dict() if edges else None,
        "files": [{"path": path_of(file), "bytes": _size(file)} for file in inspection.files],
    }


def _size(path: Path) -> int:
    """Bytes of a file, or of all files in a folder: readers name an unpacked archive by its folder."""
    if path.is_dir():
        return sum(file.stat().st_size for file in files_in(path))
    return path.stat().st_size


def _part(progress: Progress, start: float, length: float) -> Progress:
    return lambda fraction, text: progress(start + length * min(max(fraction, 0.0), 1.0), text)
