"""Exports of recordings: the jobs that make them, and the finished files until the browser has fetched them.

The engine writes the files in a worker, which packs them as one zip file (``tasks.export_files``). This file is a copy
that nobody keeps: it goes when newer ones need the room, after a day, and with the end of the server.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import os
import re
import secrets
import shutil
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from visualizair import patient, plugins
from visualizair.sql import is_disk_full

from . import models
from .imports import Refused
from .jobs import Job, Jobs
from .labels import Labels
from .library import Entry, Library, version_of
from .packing import disk_is_full_text
from .workers import Workers

#: Of all finished files together. The newest one stays, however large it is.
MAX_BYTES = 10_000_000_000
MAX_AGE_SECONDS = 24 * 3600
#: How often files that have become too old are looked for, and how often a server says that it still runs.
TIDY_SECONDS = 60
#: The folder of a server that has not said so for this long is what a killed one has left.
SILENT_SECONDS = 3600
#: Names of what a server makes here: its folder, and in it finished files and unfinished exports.
_FOLDER, _CONTENT = re.compile("[0-9a-f]{16}"), re.compile(r"[0-9a-f]{32}\.zip|\.work-[0-9a-f]{16}")


@dataclass(frozen=True)
class Finished:
    path: Path
    #: For the browser: "germany-day-export-2026-12-28-1530.zip".
    name: str
    bytes: int
    made: float


class ExportFiles:
    """Finished files in a folder of this server alone, which it makes with the first export."""

    def __init__(
        self,
        folder: Path | None = None,
        max_bytes: int = MAX_BYTES,
        max_age: float = MAX_AGE_SECONDS,
    ):
        self._all = folder or plugins.cache_folder() / "exports"
        self._own = self._all / secrets.token_hex(8)
        self._max_bytes = max_bytes
        self._max_age = max_age
        #: By id. Addresses name only what is in here, so nothing in an address ever becomes a path.
        self._finished: dict[str, Finished] = {}
        self._lock = threading.Lock()

    @property
    def folder(self) -> Path:
        return self._all

    def find(self, id: str) -> Finished | None:
        found = self._finished.get(id)
        return found if found and found.path.exists() else None

    def make_work_folder(self) -> Path:
        work = self._own / f".work-{secrets.token_hex(8)}"
        # The mode holds for the last folder only. Nobody else on this computer may read the files.
        self._own.mkdir(parents=True, exist_ok=True, mode=0o700)
        work.mkdir(mode=0o700)
        return work

    def publish(self, file: Path, name: str) -> str:
        id = secrets.token_hex(16)
        size = file.stat().st_size
        path = patient.rename(file, self._own / f"{id}.zip")
        with self._lock:
            self._finished[id] = Finished(path, name, size, time.time())
        self.tidy()
        return id

    def tidy(self) -> None:
        """Removes the oldest files until the rest fits, those that are too old, and what killed servers have left."""
        with self._lock:
            total = 0
            for number, (id, file) in enumerate(reversed(list(self._finished.items()))):
                total += file.bytes
                too_old = time.time() - file.made > self._max_age
                if too_old or (number > 0 and total > self._max_bytes):
                    total -= file.bytes
                    # Windows does not remove a file that is being sent. It is tried again with the next look.
                    with contextlib.suppress(OSError):
                        file.path.unlink(missing_ok=True)
                        del self._finished[id]
        with contextlib.suppress(OSError):
            os.utime(self._own)
        with contextlib.suppress(OSError):
            for other in self._all.iterdir():
                if other != self._own and _is_left_over(other):
                    shutil.rmtree(other, ignore_errors=True)

    def close(self) -> None:
        patient.remove_folder(self._own)
        with contextlib.suppress(OSError):
            self._all.rmdir()  # only if no other server uses it


def _is_left_over(folder: Path) -> bool:
    """The user can have led this place to a larger disk with other things on it. Only what is certainly from a server
    of ours is removed."""
    if not _FOLDER.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():
        return False
    is_ours = all(_CONTENT.fullmatch(inner.name) for inner in folder.iterdir())
    return is_ours and time.time() - folder.stat().st_mtime > SILENT_SECONDS


class Exports:
    def __init__(self, library: Library, jobs: Jobs, workers: Workers, files: ExportFiles, labels: Labels):
        self._library = library
        self._jobs = jobs
        self._workers = workers
        self._files = files
        self._labels = labels
        self._one_export = asyncio.Semaphore(1)
        self._one_preview = asyncio.Semaphore(1)

    async def preview(
        self, dataset: str, request: models.ExportRequest, is_given_up: Callable[[], Awaitable[bool]]
    ) -> models.ExportPreview:
        """What the export would contain, as long as somebody waits for the answer."""
        found = self._entry(dataset, request)
        await self._check_labels(request)
        task = {"task": "export-preview", **_question(found, request)}
        answer = await self._jobs.ask(task, is_given_up, self._one_preview)
        return models.ExportPreview(**answer)

    async def start(self, dataset: str, request: models.ExportRequest) -> Job:
        found = self._entry(dataset, request)
        await self._check_labels(request)
        job = Job("export", f"Export {found.summary.title}")
        self._jobs.start(job, lambda: self._export(job, dataset, request))
        return job

    def find(self, id: str) -> Finished | None:
        return self._files.find(id)

    async def _export(self, job: Job, dataset: str, request: models.ExportRequest) -> None:
        async with self._one_export:
            found = self._entry(dataset, request)  # it may have changed while the job was waiting
            worker = await self._workers.take()
            work = None
            try:
                work = await asyncio.to_thread(self._files.make_work_folder)
                name = f"{found.id}-export-{dt.datetime.now():%Y-%m-%d-%H%M}"
                task = {"task": "export", **_question(found, request), "folder": str(work), "name": name}
                outcome = await self._jobs.run(job, worker, task)
                # Also after a failure, because this is then the reason.
                if outcome.kind != "cancelled" and (
                    await asyncio.to_thread(version_of, found.path) != found.version
                ):
                    raise Refused(
                        409, "The recording was removed or replaced during the export. Export it again."
                    )
                if outcome.kind == "done":
                    file = Path(outcome.answer)
                    id = await asyncio.to_thread(self._files.publish, file, f"{name}.zip")
                    job.state, job.progress, job.result = "done", 1.0, id
                self._jobs.note(job, job.title, outcome)
            except OSError as error:
                if is_disk_full(error):
                    raise Refused(507, disk_is_full_text(self._files.folder)) from None
                raise
            finally:
                worker.end()  # it may have used a lot of memory
                self._workers.give_back(worker)
                if work:
                    await asyncio.to_thread(patient.remove_folder, work)

    def _entry(self, dataset: str, request: models.ExportRequest) -> Entry:
        found = self._library.get(dataset)
        if found is None:
            raise Refused(404, f"There is no dataset {dataset!r}")
        # The flights of the filter are numbers, which mean others in another version.
        if found.version != request.version:
            raise Refused(
                409, "The recording was replaced in the meantime. Reload the page and export again."
            )
        return found

    async def _check_labels(self, request: models.ExportRequest) -> None:
        if wish := request.labels:
            await asyncio.to_thread(self._labels.check, wish.set, wish.columns)

    async def watch(self) -> None:
        """Runs until it is cancelled."""
        while True:
            await asyncio.to_thread(self._files.tidy)
            await asyncio.sleep(TIDY_SECONDS)

    def close(self) -> None:
        self._files.close()


def _question(found: Entry, request: models.ExportRequest) -> dict[str, Any]:
    return {
        "dataset": str(found.path),
        "scope": request.scope.model_dump(by_alias=True),
        "format": request.format,
        "level": request.level,
        "points": request.points,
        "wholeFlights": request.whole_flights,
        "filters": request.filters,
        "gold": request.labels and request.labels.model_dump(),
    }
