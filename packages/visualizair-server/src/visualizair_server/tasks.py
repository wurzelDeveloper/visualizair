"""What a worker can do: load the plugins, run an analysis, look at files, import them."""

from __future__ import annotations

import signal
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import visualizair as vz
from visualizair import plugins, style
from visualizair.sources.base import Inspection

if TYPE_CHECKING:
    from .worker import Connection

#: For DuckDB, per analysis. The engine limits the threads.
MEMORY = "4GB"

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
    return {
        "plugins": _loaded.describe(),
        "problems": [problem.answer() for problem in _loaded.problems],
        "web": {plugin.id: str(plugin.web_folder) for plugin in _loaded.plugins if plugin.web_folder},
        "settings": _settings,
        "time": started,
        # None if somebody saved a file meanwhile: nobody knows then which version was loaded.
        "files": files if files == plugins.fingerprint(folders) else None,
    }


class Failure(Exception):
    """``args``: a message that names the place in the plugin, and the traceback."""


def analyse(task: dict[str, Any], connection: Connection) -> None:
    """Writes the result into ``task["folder"]``."""
    analysis = _loaded.analysis(task["analysis"])
    cancel = plugins.Cancel()
    connection.on_cancel = cancel.cancel
    dataset = vz.open(task["dataset"])
    dataset.sql(f"SET memory_limit = '{MEMORY}'")
    scope = plugins.Scope.from_page(dataset, task["scope"])
    look = style.load(task["style"], plugins=_settings)
    try:
        result = plugins.execute(
            analysis,
            dataset,
            task["params"],
            scope,
            progress=connection.progress,
            style=look,
            cancel=cancel,
        )
        result.save(task["folder"], task["meta"])
    except (plugins.Cancelled, plugins.ParameterError):
        raise
    except BaseException as error:  # also sys.exit()
        found = plugins.problem_of(error, analysis.plugin.folder, analysis.plugin.id)
        place = f" ({Path(found.file).name}, line {found.line})" if found.file else ""
        raise Failure(found.message + place, found.detail) from None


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
    """The same call as the command line makes."""
    if hasattr(signal, "SIGIO"):
        # If the server is killed, this process first removes its files: see Connection._listen.
        signal.signal(signal.SIGIO, signal.SIG_IGN)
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
        vz.import_tracks(
            task["paths"], out, overwrite=task["overwrite"], progress=progress, **task["options"]
        )
    except vz.OpenQuestions as error:  # its own message says how to answer in Python
        texts = " ".join(question.text for question in error.questions)
        raise vz.ReaderError(f"The import needs answers first. {texts}") from None


def _unfinished(out: Path) -> set[Path]:
    """The hidden folders in which imports into ``out`` work until they are complete."""
    beginning = f".{out.name}.import-"
    return {path for path in out.parent.iterdir() if path.name.startswith(beginning)}


TASKS = {"analysis": analyse, "inspect": inspect, "import": import_files}
