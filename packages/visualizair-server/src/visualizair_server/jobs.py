"""Analyses, attributes of flights and imports that wait, run or have ended. ``aeronautics.py`` and ``exports.py`` add theirs."""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import time
import traceback
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from visualizair import aero, labels, patient, plugins, style
from visualizair.dataset import is_dataset
from visualizair.ingest.download import clean_downloads
from visualizair.plugins.names import split_name

from . import models
from .catalog import Catalog
from .imports import Imports, Refused
from .library import Entry, Library, version_of
from .results import ABANDONED_SECONDS, Results
from .worker import FAREWELL_SECONDS
from .workers import Outcome, StartFailure, Worker, Workers, print_text, with_text

#: Analyses and attributes at the same time. The others wait in order.
ANALYSES = 2
#: From the wish to cancel to the end of the process.
CANCEL_SECONDS = 2
#: Also for downloads: these too have files to remove.
CANCEL_IMPORT_SECONDS = FAREWELL_SECONDS
#: Jobs that have ended are remembered up to this number, for pages that were not connected.
REMEMBERED = 100
TELL_INTERVAL = 0.25

Tell = Callable[[dict[str, Any]], None]
Work = Callable[[], Coroutine[Any, Any, None]]
#: Where a part of a job begins, its share, and a text to put in front of what it says.
Part = tuple[float, float, str]


@dataclass(frozen=True)
class Question:
    """What is to be calculated. Attributes are always for the whole recording, so they have no scope."""

    kind: Literal["analysis", "attributes"]
    #: "density.map", "airports.runways", "points.squawk"
    name: str
    dataset: str
    params: dict[str, Any] = field(default_factory=dict)
    scope: models.AnalysisScope | None = None

    @property
    def scope_json(self) -> dict[str, Any] | None:
        return self.scope and self.scope.model_dump(by_alias=True)


@dataclass(eq=False)
class Job:
    kind: Literal["analysis", "import", "attributes", "aero", "export"]
    title: str
    #: Equal for requests with the same outcome: they share one job.
    key: str = ""
    id: str = field(default_factory=lambda: secrets.token_hex(8))
    state: Literal["waiting", "running", "done", "failed", "cancelled"] = "waiting"
    progress: float = 0.0
    text: str = ""
    result: str | None = None
    error: models.JobError | None = None
    #: Only of a download: who is asked, and where the user has to sign in before it goes on.
    source: str | None = None
    sign_in: models.SignIn | None = None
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

    def succeed(self, result: str | None = None) -> None:
        """All at once, because somebody may ask while the server still tidies up."""
        self.state, self.progress, self.text, self.result = "done", 1.0, "", result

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
        label_folders: Sequence[str] = (),
    ):
        self._library = library
        self._workers = workers
        self._catalog = catalog
        self._results = results
        self._imports = imports
        self._style = style_file
        self._tell_pages = tell
        self._label_folders = list(label_folders)
        self._jobs: dict[str, Job] = {}
        self._analyses = asyncio.Semaphore(ANALYSES)
        #: For recordings and aeronautical data together.
        self.one_import = asyncio.Semaphore(1)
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
            job.state, job.text = "cancelled", ""
            job.task.cancel()
        elif job.state == "running" and not job.cancelled:
            job.cancelled, job.text, job.sign_in = True, "Stopping", None
            if job.worker:  # else it is between two tasks, or about to end
                writes = job.kind in ("import", "aero")
                job.worker.cancel(CANCEL_IMPORT_SECONDS if writes else CANCEL_SECONDS)
        else:
            return
        self._tell(job)

    def clean(self) -> None:
        """Remove what servers that were killed have left. Only what is old, because somebody else may be importing."""
        self._results.clean()
        aero.clean(ABANDONED_SECONDS)
        target = self._imports.target
        if target:
            clean_downloads(target)
        for folder in target.glob(".*.import-*") if target else ():
            if time.time() - folder.stat().st_mtime > ABANDONED_SECONDS:
                _clean_up(folder, target / folder.name[1:].rpartition(".import-")[0])

    async def close(self) -> None:
        """Ends everything. Imports and exports get the time to remove their unfinished files."""
        for job in self._jobs.values():
            self.cancel(job)
        writing = ("import", "aero", "export")
        tasks = [job.task for job in self._jobs.values() if job.kind in writing and not job.ended]
        if tasks:
            await asyncio.wait(tasks, timeout=CANCEL_IMPORT_SECONDS + 1)
        self._workers.close()

    # --- Analyses and attributes --------------------------------------------------------------------------------

    async def calculate(self, question: Question) -> Job:
        """Starts a calculation, unless the result is stored or the same one is running already."""
        found = self._library.get(question.dataset)
        if found is None:
            raise Refused(404, f"There is no dataset {question.dataset!r}")
        await self._catalog.watch()  # who saves a plugin and runs it at once must not get the old one
        loaded = await self._catalog.current()
        title = (await asyncio.to_thread(_find, loaded, question, found))["title"]
        id = await self._id(loaded, question, found.version, await asyncio.to_thread(labels.version))
        stored = await asyncio.to_thread(self._results.is_intact, id)
        if same := self.running(id):
            return same
        job = Job(question.kind, title, id)
        if stored:
            job.succeed(id)
            self._remember(job)
        else:
            self.start(job, lambda: self._calculate(job, question))
        return job

    async def _id(
        self, loaded: dict[str, Any], question: Question, dataset_version: str, labels_version: str
    ) -> str:
        """The same for requests that must have the same result: its name in the store.

        Made from the description of the plugins, because their code must not run in the server.
        """

        def digest() -> str:
            # A plugin can read its settings, also those that the user has changed.
            look = style.load(self._style, plugins=self._catalog.settings)
            return plugins.result_key(
                question.kind,
                question.name,
                loaded["plugins"],
                dataset_version,
                params=question.params,
                scope=question.scope_json,
                settings=look.values["plugins"],
                labels=labels_version,
            )

        return await asyncio.to_thread(digest)

    async def _calculate(self, job: Job, question: Question) -> None:
        async with self._analyses:
            worker = await self._workers.take()
            work = self._results.work_folder()
            try:
                # Both may have changed while the job was waiting.
                found = self._library.get(question.dataset)
                if found is None:
                    raise Refused(404, f"The dataset {question.dataset!r} is no longer there.")
                await asyncio.to_thread(_find, worker.plugins, question, found)
                labels_version = await asyncio.to_thread(labels.version)
                id = await self._id(worker.plugins, question, found.version, labels_version)
                await asyncio.to_thread(self._results.make, work)
                task = {
                    "task": question.kind,
                    "name": question.name,
                    "dataset": str(found.path),
                    "params": question.params,
                    "scope": question.scope_json,
                    "style": self._style and str(self._style),
                    "folder": str(work / "result"),
                    "meta": {"id": id, "dataset": found.id, "datasetVersion": found.version},
                }
                outcome = await self.run(job, worker, task)
                if await asyncio.to_thread(version_of, found.path) != found.version:
                    if outcome.kind != "cancelled":
                        raise Refused(409, "The dataset was replaced during the calculation. Run it again.")
                elif outcome.kind == "done":
                    if outcome.answer["labels"] not in (None, labels_version):
                        # Somebody has labelled meanwhile. The result is right, but not the one that has this name.
                        id = await asyncio.to_thread(self._results.name_anew, work)
                    await asyncio.to_thread(self._results.publish, work, id)
                    job.succeed(id)
                self.note(job, question.name, outcome)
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
        self.check_free(target)
        job = Job("import", f"Import {target.name}", str(target))
        task = {
            "task": "import",
            "paths": paths,
            "options": options,
            "out": str(target),
            "overwrite": overwrite,
        }
        self.start(job, lambda: self.import_into(job, target, task))
        return job

    def check_free(self, target: Path) -> None:
        if same := next((j for j in self._jobs.values() if j.key == str(target) and not j.ended), None):
            # Not 409: after that the page offers to replace a dataset, and there may be none.
            doing = "downloaded" if same.source else "imported"
            raise Refused(423, f"{target.name} is being {doing} already.")

    async def import_into(
        self, job: Job, target: Path, task: dict[str, Any], part: Part = (0.0, 1.0, "")
    ) -> None:
        async with self.one_import:
            worker = await self._workers.take()
            try:
                outcome = await self.run(job, worker, task, part)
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
                job.succeed(new.id)
            self.note(job, job.title, outcome)

    async def inspect(
        self, request: models.ImportRequest, is_given_up: Callable[[], Awaitable[bool]]
    ) -> models.InspectionAnswer:
        options, paths = await self._checked(request)
        task = {"task": "inspect", "paths": paths, "options": options}
        return models.InspectionAnswer(**await self.look_at_files(task, is_given_up))

    async def look_at_files(
        self, task: dict[str, Any], is_given_up: Callable[[], Awaitable[bool]]
    ) -> dict[str, Any]:
        return await self.ask(task, is_given_up, self._one_inspection)

    async def ask(
        self, task: dict[str, Any], is_given_up: Callable[[], Awaitable[bool]], turn: asyncio.Semaphore
    ) -> dict[str, Any]:
        """Waits for the answer to a question about files, as long as somebody else waits for it too."""
        job = Job("import", "Question")
        found: list[dict[str, Any]] = []

        async def look() -> None:
            async with turn:
                worker = await self._workers.take()
                try:
                    outcome = await self.run(job, worker, task)
                finally:
                    await clean_up_after(worker)
                    self._workers.give_back(worker)
                self.note(job, job.title, outcome)
                if outcome.kind == "done":
                    job.succeed()
                    found.append(outcome.answer)

        job.task = asyncio.create_task(self._finish(job, look))
        while not (await asyncio.wait({job.task}, timeout=0.5))[0]:
            if await is_given_up():
                self.cancel(job)
        if job.error:
            raise Refused(422, job.error.message)
        if not found:
            raise Refused(499, "Nobody waits for this answer any more")
        return found[0]

    async def _checked(self, request: models.ImportRequest) -> tuple[dict[str, Any], list[str]]:
        self._imports.check_enabled()
        options = self._imports.options(request.options)
        paths = await asyncio.to_thread(self._imports.files, request.paths)
        return options, [str(path) for path in paths]

    # --- All jobs -----------------------------------------------------------------------------------------------

    def running(self, key: str) -> Job | None:
        """The job that is already doing the same. One that was asked to stop does not count."""
        for job in self._jobs.values():
            if job.key == key and not job.ended and not job.cancelled:
                return job
        return None

    def start(self, job: Job, work: Work) -> None:
        self._remember(job)
        self._tell(job)
        job.task = asyncio.create_task(self._finish(job, work))

    def say(self, job: Job, text: str) -> None:
        """Why the job does not go on at the moment."""
        job.text = text
        self._tell(job)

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
        self._tell(job)

    async def run(
        self,
        job: Job,
        worker: Worker,
        task: dict[str, Any],
        part: Part = (0.0, 1.0, ""),
    ) -> Outcome:
        """``part``: if the task is only a part of the job."""
        begin, share, beginning = part

        def progress(fraction: float, text: str) -> None:
            if not job.cancelled:
                job.progress = begin + share * min(max(fraction, 0.0), 1.0)
                job.text = beginning + text
                self._tell(job)

        def sign_in(url: str | None, text: str) -> None:
            if not job.cancelled:
                job.sign_in = models.SignIn(url=url, text=text) if url else None
                self._tell(job)

        job.worker, job.state = worker, "running"
        job.progress, job.text = begin, beginning.removesuffix(": ")
        self._tell(job)
        try:
            # A process lives for many tasks, and does not know with which options the server was started.
            return await worker.run({**task, "labels": self._label_folders}, progress, sign_in)
        finally:
            job.worker = None  # from now on it may work for another job
            job.sign_in = None  # also if the process ended before it could take it back

    def note(self, job: Job, name: str, outcome: Outcome) -> None:
        """The state after an outcome that is not a success, and what was printed.

        A download that was cancelled can have something to say, for example that its query still runs at the source.
        """
        if outcome.kind == "failed":
            job.fail(outcome.message, with_text(outcome.detail, outcome.text))
        else:
            print_text(name, outcome.text)
            if outcome.kind == "cancelled":
                job.state = "cancelled"
                if job.source:
                    job.text = outcome.text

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


def _find(loaded: dict[str, Any], question: Question, dataset: Entry) -> dict[str, Any]:
    """The description of the analysis or attributes."""
    wanted, id = split_name(question.name)
    if question.kind == "attributes" and wanted == "labels":
        raise Refused(
            404,
            "Labels are not calculated. Read their tables at /api/datasets/{dataset}/labels/{set}/{column}.arrow",
        )
    if question.kind == "attributes" and wanted == "points":
        try:
            # This runs no code of a plugin, so the server may do it itself.
            return plugins.find_attributes(question.name, dataset.dataset).answer()
        except plugins.PluginError as error:
            raise Refused(404, str(error)) from None
    kinds = {"analysis": "analyses", "attributes": "attributes"}
    for plugin in loaded["plugins"]:
        for found in plugin[kinds[question.kind]]:
            if (plugin["id"], found["id"]) == (wanted, id):
                return found
    reasons = [problem["message"] for problem in loaded["problems"] if problem["plugin"] == wanted]
    what = "is no analysis" if question.kind == "analysis" else "are no attributes"
    raise Refused(404, f"There {what} {question.name!r}{'. ' + reasons[0] if reasons else ''}")


async def clean_up_after(worker: Worker) -> None:
    """Deletes what the process has left of aeronautical data. It does so itself, unless it was ended or the interruption
    of a cancel came while it did."""
    await asyncio.to_thread(aero.clean, process=worker.pid)


def _clean_up(unfinished: Path, target: Path) -> None:
    """After an import whose process has ended. The dataset that it was about to replace comes back, and a new one that is
    complete stays: it could not take its place, and the user was told where it is."""
    replaced = unfinished / "replaced"
    if replaced.exists() and not target.exists():
        with contextlib.suppress(OSError):
            patient.rename(replaced, target)
    # The manifest is written last, so a folder with one is a complete dataset.
    if not replaced.exists() and not is_dataset(unfinished / "dataset"):
        patient.remove_folder(unfinished)
