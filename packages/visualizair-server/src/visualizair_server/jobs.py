"""Analyses and imports that wait, run or have ended."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import secrets
import shutil
import time
import traceback
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import visualizair as vz
from visualizair import style

from . import models
from .catalog import Catalog
from .imports import Imports, Refused
from .library import Library, version_of
from .results import ABANDONED_SECONDS, Results
from .worker import FAREWELL_SECONDS
from .workers import Outcome, StartFailure, Worker, Workers, print_text, with_text

#: At the same time. The others wait in order.
ANALYSES = 2
#: From the wish to cancel to the end of the process.
CANCEL_SECONDS = 2
CANCEL_IMPORT_SECONDS = FAREWELL_SECONDS
#: Jobs that have ended are remembered up to this number, for pages that were not connected.
REMEMBERED = 100
TELL_INTERVAL = 0.25

Tell = Callable[[dict[str, Any]], None]
Work = Callable[[], Coroutine[Any, Any, None]]


@dataclass(eq=False)
class Job:
    kind: Literal["analysis", "import"]
    title: str
    #: Equal for requests with the same outcome: they share one job.
    key: str = ""
    id: str = field(default_factory=lambda: secrets.token_hex(8))
    state: Literal["waiting", "running", "done", "failed", "cancelled"] = "waiting"
    progress: float = 0.0
    text: str = ""
    result: str | None = None
    error: models.JobError | None = None
    task: asyncio.Task[None] | None = None
    worker: Worker | None = None
    cancelled: bool = False
    told: float = 0.0
    telling: asyncio.TimerHandle | None = None

    @property
    def ended(self) -> bool:
        return self.state in ("done", "failed", "cancelled")

    def answer(self) -> models.Job:
        return models.Job(**{name: getattr(self, name) for name in models.Job.model_fields})

    def fail(self, message: str, detail: str | None = None) -> None:
        self.state, self.error = "failed", models.JobError(message=message, detail=detail)


class Jobs:
    def __init__(
        self,
        library: Library,
        workers: Workers,
        catalog: Catalog,
        results: Results,
        imports: Imports,
        style_file: Path | None,
        tell: Tell,
    ):
        self._library = library
        self._workers = workers
        self._catalog = catalog
        self._results = results
        self._imports = imports
        self._style = style_file
        self._tell_pages = tell
        self._jobs: dict[str, Job] = {}
        self._analyses = asyncio.Semaphore(ANALYSES)
        self._one_import = asyncio.Semaphore(1)
        self._one_inspection = asyncio.Semaphore(1)

    def all(self) -> list[Job]:
        """The newest first."""
        return list(reversed(self._jobs.values()))

    def get(self, id: str) -> Job:
        if id not in self._jobs:
            raise Refused(
                404, "There is no such job. It may have ended long ago, or before the server was started."
            )
        return self._jobs[id]

    def cancel(self, job: Job) -> None:
        """A job that waits ends at once, one that runs when its process has stopped."""
        if job.state == "waiting":
            job.state = "cancelled"
            job.task.cancel()
        elif job.worker and not job.cancelled:
            job.cancelled, job.text = True, "Stopping"
            job.worker.cancel(CANCEL_SECONDS if job.kind == "analysis" else CANCEL_IMPORT_SECONDS)
        else:
            return
        self._tell(job)

    def clean(self) -> None:
        """Remove what servers that were killed have left. Only what is old, because somebody else may be importing."""
        self._results.clean()
        target = self._imports.target
        for folder in target.glob(".*.import-*") if target else ():
            if time.time() - folder.stat().st_mtime > ABANDONED_SECONDS:
                _clean_up(folder, target / folder.name[1:].rpartition(".import-")[0])

    async def close(self) -> None:
        """Ends everything. An import gets the time to remove its unfinished files."""
        for job in self._jobs.values():
            self.cancel(job)
        imports = [job.task for job in self._jobs.values() if job.kind == "import" and not job.ended]
        if imports:
            await asyncio.wait(imports, timeout=CANCEL_IMPORT_SECONDS + 1)
        self._workers.close()

    # --- Analyses -----------------------------------------------------------------------------------------------

    async def analyse(self, name: str, request: models.AnalysisRequest) -> Job:
        """Starts an analysis, unless the result is stored or the same one is running already."""
        found = self._library.get(request.dataset)
        if found is None:
            raise Refused(404, f"There is no dataset {request.dataset!r}")
        await self._catalog.watch()  # who saves a plugin and runs it at once must not get the old one
        plugin, analysis = self._find(await self._catalog.current(), name)
        id = await self._id(plugin, analysis, request, found.version)
        stored = await asyncio.to_thread(self._results.is_intact, id)
        for job in self._jobs.values():
            if job.key == id and not job.ended and not job.cancelled:
                return job
        job = Job("analysis", analysis["title"], id)
        if stored:
            job.state, job.progress, job.result = "done", 1.0, id
            self._remember(job)
        else:
            self._start(job, lambda: self._analyse(job, name, request))
        return job

    def _find(self, loaded: dict[str, Any], name: str) -> tuple[dict[str, Any], dict[str, Any]]:
        wanted, _, id = name.partition(".")
        for plugin in loaded["plugins"]:
            for analysis in plugin["analyses"]:
                if (plugin["id"], analysis["id"]) == (wanted, id):
                    return plugin, analysis
        reasons = [problem["message"] for problem in loaded["problems"] if problem["plugin"] == wanted]
        raise Refused(404, f"There is no analysis {name!r}{'. ' + reasons[0] if reasons else ''}")

    async def _id(
        self,
        plugin: dict[str, Any],
        analysis: dict[str, Any],
        request: models.AnalysisRequest,
        dataset_version: str,
    ) -> str:
        """The same for requests that must have the same result: its name in the store.

        Made from the description of the plugin, because its code must not run in the server.
        """

        def digest() -> str:
            # An analysis can read the settings of its plugin, also those that the user has changed.
            look = style.load(self._style, plugins=self._catalog.settings)
            parts = [
                vz.__version__,
                analysis["id"],
                plugin["id"],
                plugin["version"],
                _all_parameters(analysis["parameters"], request.params),
                dataset_version,
                request.scope.model_dump(),
                look.values["plugins"].get(plugin["id"]),
            ]
            return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()

        return await asyncio.to_thread(digest)

    async def _analyse(self, job: Job, name: str, request: models.AnalysisRequest) -> None:
        async with self._analyses:
            worker = await self._workers.take()
            work = self._results.work_folder()
            try:
                # Both may have changed while the job was waiting.
                found = self._library.get(request.dataset)
                if found is None:
                    raise Refused(404, f"The dataset {request.dataset!r} is no longer there.")
                plugin, analysis = self._find(worker.plugins, name)
                id = await self._id(plugin, analysis, request, found.version)
                await asyncio.to_thread(self._results.make, work)
                task = {
                    "task": "analysis",
                    "analysis": name,
                    "dataset": str(found.path),
                    "params": request.params,
                    "scope": request.scope.model_dump(by_alias=True),
                    "style": self._style and str(self._style),
                    "folder": str(work / "result"),
                    "meta": {"id": id, "dataset": found.id, "datasetVersion": found.version},
                }
                outcome = await self._run(job, worker, task)
                if await asyncio.to_thread(version_of, found.path) != found.version:
                    if outcome.kind != "cancelled":
                        raise Refused(409, "The dataset was replaced during the analysis. Run it again.")
                elif outcome.kind == "done":
                    await asyncio.to_thread(self._results.publish, work, id)
                    job.state, job.result = "done", id
                self._note(job, name, outcome)
            finally:
                self._workers.give_back(worker)
                await asyncio.to_thread(self._results.discard, work)

    # --- Imports ------------------------------------------------------------------------------------------------

    async def import_files(self, request: models.ImportRequest) -> Job:
        if request.name is None:
            raise Refused(422, "The new dataset needs a name")
        overwrite = bool(request.overwrite)
        options, paths = await self._checked(request)
        target = await asyncio.to_thread(self._imports.folder_of, request.name, overwrite)
        if any(job.key == str(target) and not job.ended for job in self._jobs.values()):
            raise Refused(409, f"{target.name} is being imported already.")
        job = Job("import", f"Import {target.name}", str(target))
        task = {
            "task": "import",
            "paths": paths,
            "options": options,
            "out": str(target),
            "overwrite": overwrite,
        }
        self._start(job, lambda: self._import(job, target, task))
        return job

    async def _import(self, job: Job, target: Path, task: dict[str, Any]) -> None:
        async with self._one_import:
            worker = await self._workers.take()
            try:
                outcome = await self._run(job, worker, task)
            finally:
                worker.end()  # it may have used a lot of memory
                self._workers.give_back(worker)
            if outcome.kind != "done" and worker.unfinished:
                await asyncio.to_thread(_clean_up, Path(worker.unfinished), target)
            if outcome.kind == "done":
                if await asyncio.to_thread(self._library.refresh):
                    self._tell_pages({"type": "datasets"})
                new = await asyncio.to_thread(self._library.at, target)
                if new is None:
                    raise Refused(500, f"{target} was imported, but cannot be shown. The terminal says why.")
                job.state, job.result = "done", new.id
            self._note(job, job.title, outcome)

    async def inspect(
        self, request: models.ImportRequest, is_given_up: Callable[[], Awaitable[bool]]
    ) -> models.InspectionAnswer:
        """Waits for the answer, as long as somebody else waits for it too."""
        options, paths = await self._checked(request)
        job = Job("import", "Inspection")
        found: list[Any] = []

        async def look() -> None:
            async with self._one_inspection:
                worker = await self._workers.take()
                try:
                    outcome = await self._run(
                        job, worker, {"task": "inspect", "paths": paths, "options": options}
                    )
                finally:
                    self._workers.give_back(worker)
                self._note(job, job.title, outcome)
                if outcome.kind == "done":
                    job.state = "done"
                    found.append(outcome.answer)

        job.task = asyncio.create_task(self._finish(job, look))
        while not (await asyncio.wait({job.task}, timeout=0.5))[0]:
            if await is_given_up():
                self.cancel(job)
        if job.error:
            raise Refused(422, job.error.message)
        if not found:
            raise Refused(499, "Nobody waits for this answer any more")
        return models.InspectionAnswer(**found[0])

    async def _checked(self, request: models.ImportRequest) -> tuple[dict[str, Any], list[str]]:
        options = self._imports.options(request.options)
        paths = await asyncio.to_thread(self._imports.files, request.paths)
        return options, [str(path) for path in paths]

    # --- All jobs -----------------------------------------------------------------------------------------------

    def _start(self, job: Job, work: Work) -> None:
        self._remember(job)
        self._tell(job)
        job.task = asyncio.create_task(self._finish(job, work))

    async def _finish(self, job: Job, work: Work) -> None:
        """Whatever happens, the job ends and the pages are told."""
        try:
            await work()
        except asyncio.CancelledError:
            return  # ``cancel`` has said so already
        except StartFailure as failure:
            job.fail(failure.args[0], failure.detail)
        except Refused as refusal:
            job.fail(str(refusal))
        except OSError as error:  # the folder for results or datasets cannot be used, or the disk is full
            place = f": {error.filename}" if error.filename else ""
            job.fail(f"Reading or writing a file failed: {error.strerror or error}{place}")
        except Exception as error:
            traceback.print_exc()
            job.fail(f"The server made a mistake ({type(error).__name__}). Its terminal shows the details.")
        if job.state == "done":
            job.progress, job.text = 1.0, ""
        self._tell(job)

    async def _run(self, job: Job, worker: Worker, task: dict[str, Any]) -> Outcome:
        def progress(fraction: float, text: str) -> None:
            if not job.cancelled:
                job.progress, job.text = min(max(fraction, 0.0), 1.0), text
                self._tell(job)

        job.worker, job.state = worker, "running"
        self._tell(job)
        try:
            return await worker.run(task, progress)
        finally:
            job.worker = None  # from now on it may work for another job

    def _note(self, job: Job, name: str, outcome: Outcome) -> None:
        """The state after an outcome that is not a success, and what was printed."""
        if outcome.kind == "failed":
            job.fail(outcome.message, with_text(outcome.detail, outcome.text))
        else:
            print_text(name, outcome.text)
            if outcome.kind == "cancelled":
                job.state = "cancelled"

    def _remember(self, job: Job) -> None:
        self._jobs[job.id] = job
        ended = [id for id, other in self._jobs.items() if other.ended]
        for id in ended[: max(0, len(ended) - REMEMBERED)]:
            del self._jobs[id]

    def _tell(self, job: Job) -> None:
        """Changes of the state at once, progress only now and then."""
        if job.id not in self._jobs:  # an inspection is no job for the pages
            return
        loop = asyncio.get_running_loop()
        wait = 0.0 if job.ended else job.told + TELL_INTERVAL - loop.time()
        if wait > 0:
            if job.telling is None:
                job.telling = loop.call_later(wait, self._tell_again, job)
            return
        if job.telling:
            job.telling.cancel()
            job.telling = None
        job.told = loop.time()
        self._tell_pages({"type": "job", "job": job.answer().model_dump(by_alias=True)})

    def _tell_again(self, job: Job) -> None:
        job.telling, job.told = None, 0.0
        self._tell(job)


def _all_parameters(schema: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    """With those that were left out, so that naming a default makes no difference."""
    fields = schema.get("properties", {})
    found = {name: field.get("default") for name, field in fields.items()} | given
    for name, value in found.items():
        if type(value) is int and fields.get(name, {}).get("type") == "number":
            found[name] = float(value)  # JavaScript writes 5.0 as 5
    return found


def _clean_up(unfinished: Path, target: Path) -> None:
    """After an import whose process had to be ended. The dataset that it was about to replace comes back."""
    replaced = unfinished / "replaced"
    if replaced.exists() and not target.exists():
        with contextlib.suppress(OSError):
            replaced.rename(target)
    if not replaced.exists():
        shutil.rmtree(unfinished, ignore_errors=True)
