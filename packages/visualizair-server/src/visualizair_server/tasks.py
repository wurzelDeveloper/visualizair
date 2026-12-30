"""What a worker can do: load the plugins, run an analysis, look at files, import them, export, download."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import visualizair as vz
from visualizair import aero, exports, keys, labels, limits, patient, plugins, style
from visualizair.ingest.download import Fetched, fetch_files, import_fetched
from visualizair.ingest.download import estimate as estimate_download
from visualizair.ingest.inputs import make_options
from visualizair.ingest.run import Progress, import_from
from visualizair.plugins.names import split_name
from visualizair.sources.base import Inspection
from visualizair.sources.download import source_answer
from visualizair.sql import is_disk_full

from .lifeline import stay_with_server
from .models import AeroSourceInfo, SourceDescription
from .packing import disk_is_full_text, pack

if TYPE_CHECKING:
    from .worker import Connection

#: Bytes for DuckDB per task, and the largest share of what there is. The engine limits the threads.
MEMORY, MEMORY_SHARE = 4_000_000_000, 1 / 3

_loaded: plugins.Plugins
_settings: dict[str, dict[str, Any]]


def load(
    folders: list[str], fatal: dict[str, dict[str, Any]], begin: Callable[[str, str], None]
) -> dict[str, Any]:
    """Runs the code of all plugins. Returns the answer for the page, and what the server needs besides.

    ``fatal``: plugins that ended the process of an earlier try, with their ``version`` then and the ``problem``. As long
    as their files are the same they are left out. ``begin`` is told name and version of each plugin before its code runs.
    """
    global _loaded, _settings
    started, files = time.time(), plugins.fingerprint(folders)
    skip = {
        name: plugins.Problem(**found["problem"])
        for name, found in fatal.items()
        if files.get(name) == found["version"]
    }
    _loaded = plugins.load(folders, skip, lambda name: begin(name, files.get(name, "")))
    _settings = plugins.style_defaults()
    aero_sources, recordings = _aero_sources(), _sources()  # can find further problems
    return {
        "plugins": _loaded.describe(),
        "aeroSources": aero_sources,
        "sources": recordings,
        "problems": [problem.answer() for problem in _loaded.problems],
        "web": {plugin.id: str(plugin.web_folder) for plugin in _loaded.plugins if plugin.web_folder},
        "settings": _settings,
        "time": started,
        # None if somebody saved a file meanwhile: nobody knows then which version was loaded.
        "files": files if files == plugins.fingerprint(folders) else None,
    }


def _aero_sources() -> list[dict[str, Any]]:
    """Who offers aeronautical data. A mistake in the source of one plugin does not take the others away."""
    found = []
    for id, source in aero.sources().items():
        try:
            found.append(AeroSourceInfo(**aero.source_answer(source)).model_dump(by_alias=True))
        except Exception as error:
            owner = next(plugin for plugin in _loaded.plugins if id in plugin.aero_sources)
            _loaded.problems.append(plugins.problem_of(error, owner.folder, owner.id))
    return found


def _sources() -> list[dict[str, Any]]:
    """Who offers recordings, in the same way."""
    found = []
    for plugin in _loaded.plugins:
        for source in plugin.trajectory_sources.values():
            try:
                answer = source_answer(source, plugin.id)
                answer["licence"] = {name: text or None for name, text in answer["licence"].items()}
                found.append(SourceDescription(**answer).model_dump(by_alias=True))
            except Exception as error:
                _loaded.problems.append(plugins.problem_of(error, plugin.folder, plugin.id))
    return found


class Failure(Exception):
    """``args``: a message that names the place in the plugin, and the traceback."""


def calculate(task: dict[str, Any], connection: Connection) -> dict[str, Any]:
    """An analysis, or attributes of flights. Writes the result into ``task["folder"]``, and returns which version of the
    labels it has read, None if none."""
    cancel = plugins.Cancel()
    connection.on_cancel = cancel.cancel
    dataset = _open(task)
    surroundings = {
        "progress": connection.progress,
        "style": style.load(task["style"], plugins=_settings),
        "cancel": cancel,
    }
    if task["task"] == "attributes":
        of_points = split_name(task["name"])[0] == "points"
        found = (
            plugins.find_attributes(task["name"], dataset) if of_points else _loaded.attributes(task["name"])
        )
        work = partial(plugins.execute_attributes, found, dataset, **surroundings)
    else:
        found = _loaded.analysis(task["name"])
        scope = plugins.Scope.from_page(dataset, task["scope"])
        work = partial(plugins.execute, found, dataset, task["params"], scope, **surroundings)
    try:
        result = work()
        result.save(task["folder"], task["meta"])
        return {"labels": result.labels}
    except (plugins.Cancelled, plugins.ParameterError):
        raise
    except BaseException as error:  # also sys.exit()
        problem = plugins.problem_of(error, found.plugin.folder, found.plugin.id)
        place = f" ({Path(problem.file).name}, line {problem.line})" if problem.file else ""
        raise Failure(problem.message + place, problem.detail) from None


def _open(task: dict[str, Any]) -> vz.Dataset:
    dataset = vz.open(task["dataset"])
    dataset.sql(f"SET memory_limit = '{limits.memory(MEMORY, MEMORY_SHARE)} B'")
    return dataset


def inspect(task: dict[str, Any], connection: Connection) -> dict[str, Any]:
    found = vz.inspect(task["paths"], **task["options"])
    return {
        "reader": found.reader,
        "variant": found.variant,
        "files": len(found.files),
        "rows": found.row_estimate,
        "sourceName": found.source_name,
        "licence": found.licence and found.licence.name,
        "columns": [
            {"role": c.role, "name": c.name, "unit": c.unit, "evidence": c.evidence} for c in found.columns
        ],
        "extras": found.extras,
        "freeColumns": found.free_columns,
        "freeRoles": [{"role": role, "units": list(units)} for role, units in found.free_roles.items()],
        "notes": found.notes,
        "questions": _questions(found),
    }


def _questions(found: Inspection) -> list[dict[str, Any]]:
    return [
        {"option": q.option, "key": q.key, "text": q.text, "choices": list(q.choices)}
        for q in found.questions
    ]


def import_files(task: dict[str, Any], connection: Connection) -> None:
    """The same as in the command line."""

    def work(out: Path, progress: Progress) -> None:
        import_from(
            task["paths"],
            out,
            make_options(task["options"]),
            overwrite=task["overwrite"],
            progress=progress,
            finishing=connection.finish,
        )

    _import(task, connection, work)


def import_downloaded(task: dict[str, Any], connection: Connection) -> None:
    """The second half of a download, which needs no network."""

    def work(out: Path, progress: Progress) -> None:
        import_fetched(
            Fetched.of(task["fetched"]),
            out,
            overwrite=task["overwrite"],
            progress=progress,
            finishing=connection.finish,
        )

    with _explained(task["source"]):
        _import(task, connection, work)


def _import(task: dict[str, Any], connection: Connection, work: Callable[[Path, Progress], None]) -> None:
    stay_with_server(True)
    out = Path(task["out"])
    before = _unfinished(out)
    told = False

    def progress(fraction: float, text: str) -> None:
        nonlocal told
        if not told:
            told = True
            for folder in _unfinished(out) - before:
                connection.tell_folder(folder)
        connection.progress(fraction, text)

    try:
        work(out, progress)
    except vz.OpenQuestions as error:  # its own message says how to answer in Python
        texts = " ".join(question.text for question in error.questions)
        raise vz.ReaderError(f"The import needs answers first. {texts}") from None


def _unfinished(out: Path) -> set[Path]:
    """The hidden folders in which imports into ``out`` work until they are complete."""
    beginning = f".{out.name}.import-"
    return {path for path in out.parent.iterdir() if path.name.startswith(beginning)}


# --- Downloads ------------------------------------------------------------------------------------------------


def sources(task: dict[str, Any], connection: Connection) -> list[dict[str, Any]]:
    """What the sources say about themselves today."""
    return _sources()


def estimate(task: dict[str, Any], connection: Connection) -> dict[str, Any]:
    """What a download would cost, or ``problem``: what is wrong with the choices, and where."""
    with _explained(task["source"]):
        try:
            found = estimate_download(task["source"], task["options"], task["area"])
        except vz.DownloadError as error:
            return {"problem": {"message": keys.mask(str(error)), "field": error.field}}
        return keys.mask_all({"text": found.text, "size": found.size, "name": found.name})


def download(task: dict[str, Any], connection: Connection) -> dict[str, Any]:
    """The first half: the files, for ``import_downloaded``. The keys are found here, so nobody has to send them."""
    with _cancellable(connection), _explained(task["source"]), keys.telling(connection.tell_secret):
        return fetch_files(
            task["source"],
            task["out"],
            task["options"],
            area=task["area"],
            overwrite=task["overwrite"],
            accept_terms=task["terms"],
            progress=connection.progress,
            sign_in=connection.tell_sign_in,
        ).answer()


@contextmanager
def _explained(source: str) -> Iterator[None]:
    """For the code of a source: whatever it prints or raises comes out without the keys of the user."""
    try:
        with keys.masked_output():
            yield
    except plugins.Cancelled:
        raise
    except (vz.ReaderError, OSError) as error:
        failure = str(error), getattr(error, "detail", None)
    except BaseException as error:  # also sys.exit()
        owner = next((plugin for plugin in _loaded.plugins if source in plugin.trajectory_sources), None)
        problem = plugins.problem_of(error, owner and owner.folder, source)
        place = f" ({Path(problem.file).name}, line {problem.line})" if problem.file else ""
        failure = problem.message + place, problem.detail
    else:
        return
    # Out here nothing leads back to the error itself.
    raise Failure(*keys.mask_all(failure))


# --- Exports ----------------------------------------------------------------------------------------------------

#: With all processors an export of a country takes 15 seconds instead of 19, but the playback of the map loses a fifth of
#: its frames meanwhile.
EXPORT_THREADS = 2
#: What the engine writes takes most of the time, except where a lot of text has to be packed.
WRITING_SHARE = 0.8
#: So much smaller texts become in the zip file, as measured with real recordings.
TEXT_SHRINKS = {"csv": 5.3, "geojson": 3.2}


def export_preview(task: dict[str, Any], connection: Connection) -> dict[str, Any]:
    with _cancellable(connection) as cancel:
        dataset, choice = _export_choice(task)
        found = exports.preview(dataset, **choice, cancel=cancel)
        terms = exports.terms(dataset)
    return {
        "flights": found.flights,
        "rows": found.rows,
        "bytes": int(found.bytes / TEXT_SHRINKS.get(task["format"], 1)),
        "unpacked": found.bytes,
        "withoutLabels": found.without_labels,
        "labelColumns": found.label_columns
        and [{"column": one["column"], "withoutValue": one["without_value"]} for one in found.label_columns],
        "redistributable": terms.redistributable is True,
        "licence": terms.sentences,
    }


def export_files(task: dict[str, Any], connection: Connection) -> str:
    """Writes the files into ``task["folder"]`` and packs them there. Returns the path of the zip file."""
    folder, name = Path(task["folder"]), task["name"]
    # Short names: Windows allows 260 characters for a path, and the name can have 100 of them.
    files, packed = folder / "files", folder / "export.zip"

    def writing(fraction: float, text: str) -> None:
        connection.progress(WRITING_SHARE * fraction, text)

    def packing(fraction: float) -> None:
        cancel.check()
        connection.progress(WRITING_SHARE + (1 - WRITING_SHARE) * fraction, "Packing")

    with _cancellable(connection) as cancel:
        try:
            dataset, choice = _export_choice(task)
            dataset.sql(f"SET threads = {min(EXPORT_THREADS, limits.processors())}")
            exports.export(dataset, files, **choice, filters=task["filters"], progress=writing, cancel=cancel)
            pack(files, packed, name, packing)
        except BaseException as error:
            # In here, because without the server the system may end this process as soon as nothing is to be cancelled.
            _remove(folder)
            if isinstance(error, OSError) and is_disk_full(error):
                raise Failure(disk_is_full_text(folder.parent.parent), None) from None
            raise
    return str(packed)


def _remove(folder: Path) -> None:
    """The server does this too, but it may be gone."""
    # The interruption of a cancel can come as late as now, and another one when the server ends after that.
    for _ in range(3):
        with suppress(plugins.Cancelled):
            patient.remove_folder(folder)
            return


def _export_choice(task: dict[str, Any]) -> tuple[vz.Dataset, dict[str, Any]]:
    """The recording, and what of it is wanted."""
    dataset, gold = _open(task), task["gold"]
    if gold:
        # By name only: what comes from the page must not become a folder.
        found = labels.named(gold["set"])
        if found is None:
            raise vz.ReaderError(f'The label set "{gold["set"]}" is no longer there.')
        gold = {
            "labels": found,
            "label_columns": gold["columns"],
            **{name: gold[name] for name in ("checked", "carried", "anonymous")},
        }
    return dataset, {
        **(gold or {}),
        "scope": plugins.Scope.from_page(dataset, task["scope"]),
        "format": task["format"],
        "level": task["level"],
        "points": task["points"],
        "whole_flights": task["wholeFlights"],
    }


# --- Aeronautical data ------------------------------------------------------------------------------------------


def aero_inspect(task: dict[str, Any], connection: Connection) -> dict[str, Any]:
    with _cancellable(connection):
        return aero.inspect(task["paths"], task["options"], task["replace"]).answer()


def aero_fetch(task: dict[str, Any], connection: Connection) -> str:
    """Downloads one country. Returns the id of the set."""
    with _cancellable(connection) as cancel:
        return aero.fetch(task["source"], task["country"], connection.progress, cancel).id


def aero_import(task: dict[str, Any], connection: Connection) -> str:
    with _cancellable(connection) as cancel:
        given = task["paths"], task["options"], task["set"]
        return aero.add(*given, connection.progress, cancel, task["replace"]).id


@contextmanager
def _cancellable(connection: Connection) -> Iterator[plugins.Cancel]:
    stay_with_server(True)
    cancel = plugins.Cancel()
    connection.on_cancel = cancel.cancel
    try:
        yield cancel
    finally:
        cancel.release()
        stay_with_server(False)  # the next task may be one that nothing else can stop


TASKS = {
    "analysis": calculate,
    "attributes": calculate,
    "inspect": inspect,
    "import": import_files,
    "import-downloaded": import_downloaded,
    "sources": sources,
    "estimate": estimate,
    "download": download,
    "export-preview": export_preview,
    "export": export_files,
    "aero-inspect": aero_inspect,
    "aero-fetch": aero_fetch,
    "aero-import": aero_import,
}
