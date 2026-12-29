"""Aeronautical data: what is on this computer, and the jobs that download or add some.

The code of sources and readers can come from plugins, so it runs only in the workers. The server itself reads and removes
stored sets. It takes only ids of sets that exist, so nothing in an address ever becomes a path.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from visualizair import aero, airports, render
from visualizair.aero.countries import NAMES

from . import models
from .catalog import Catalog
from .imports import Imports, Refused
from .jobs import Job, Jobs, Tell, clean_up_after
from .workers import Worker, Workers, print_text, with_text

#: The lists for the map that come with the program.
BY_NAME = sorted(NAMES.items(), key=lambda country: country[1])
PLACES = {"airports": airports.FILE, "runways": airports.RUNWAYS}


class Aeronautics:
    def __init__(
        self, jobs: Jobs, workers: Workers, catalog: Catalog, imports: Imports, online: bool, tell: Tell
    ):
        self._jobs = jobs
        self._workers = workers
        self._catalog = catalog
        self._imports = imports
        self._online = online
        self._tell_pages = tell
        self._looking = asyncio.Lock()
        self._seen = aero.fingerprint()

    async def answer(self) -> models.AeroAnswer:
        sources, sets, damaged = await asyncio.gather(
            self._sources(), asyncio.to_thread(aero.sets), asyncio.to_thread(aero.damaged)
        )
        return models.AeroAnswer(
            online=self._online,
            sources=sources,
            sets=[one.answer() for one in sets],
            damaged=damaged,
            countries=[{"code": code, "name": name} for code, name in BY_NAME],
        )

    async def _sources(self) -> list[dict[str, Any]]:
        return (await self._catalog.current())["aeroSources"]

    async def look(self) -> None:
        """Tells the pages if sets came, went or changed, also if a shell or a notebook did it."""
        async with self._looking:
            now = await asyncio.to_thread(aero.fingerprint)
            if now != self._seen:
                self._seen = now
                self._tell_pages({"type": "aero"})

    # --- Stored sets --------------------------------------------------------------------------------------------

    def find(self, id: str) -> aero.AeroSet:
        for found in aero.sets():
            if found.id == id:
                return found
        raise Refused(
            404, f"There is no aeronautical data {id!r} on this computer. It may have been removed."
        )

    def issues(self, id: str) -> list[dict[str, str]]:
        return aero.issues(self.find(id).id)

    def table(self, found: aero.AeroSet, name: str) -> pa.Buffer:
        return render.to_ipc(_one_batch(aero.page_table(found, name)))

    def places_version(self, name: str) -> str:
        info = PLACES[name].stat()
        return f"{info.st_mtime_ns:x}-{info.st_size:x}"

    @lru_cache(maxsize=2)  # noqa: B019  there is one object as long as the server runs
    def places(self, name: str, version: str) -> pa.Buffer:
        """With float64 numbers, as everything for the map."""
        table = pq.read_table(PLACES[name])
        fields = [
            field.with_type(pa.float64()) if pa.types.is_floating(field.type) else field
            for field in table.schema
        ]
        return render.to_ipc(_one_batch(table.cast(pa.schema(fields))))

    async def remove(self, id: str) -> None:
        """Also a damaged one, which ``find`` does not find."""
        await asyncio.to_thread(aero.remove, id)
        await self.look()

    # --- Downloads ----------------------------------------------------------------------------------------------

    async def fetch(self, request: models.AeroFetchRequest) -> Job:
        """Downloads countries, one after the other. Those that cannot be loaded do not stop the others."""
        if not self._online:
            raise Refused(403, "The server was started with --offline, so nothing is downloaded.")
        await self._catalog.watch()
        source = next((one for one in await self._sources() if one["id"] == request.source), None)
        if source is None:
            raise Refused(404, f"There is no source {request.source!r}")
        offered = {country["code"]: country["name"] for country in source["countries"]}
        names = {}
        for code in request.countries:
            if code not in offered:
                raise Refused(422, f"{source['title']} does not offer the country {code!r}")
            names[code] = offered[code]
        key = json.dumps(["fetch", source["id"], sorted(names)])
        if same := self._jobs.running(key):
            return same
        title = f"{source['title']}: {', '.join(names.values())}"
        job = Job("aero", title if len(names) <= 3 else f"{source['title']}: {len(names)} countries", key)
        self._jobs.start(job, lambda: self._fetch(job, source["id"], names))
        return job

    async def _fetch(self, job: Job, source: str, names: dict[str, str]) -> None:
        loaded, problems, details = [], [], []
        async with self._jobs.one_import:
            worker = await self._workers.take()
            try:
                for number, (code, name) in enumerate(names.items()):
                    if not worker.reusable:  # it ended in the middle of the country before
                        await self._give_back(worker)
                        worker = await self._workers.take()
                    if job.cancelled:
                        break
                    task = {"task": "aero-fetch", "source": source, "country": code}
                    part = (number / len(names), 1 / len(names), f"{name}: " if len(names) > 1 else "")
                    outcome = await self._jobs.run(job, worker, task, part)
                    if outcome.kind == "failed":
                        problems.append(f"{name}: {_sentence(outcome.message)}")
                        details.append(with_text(outcome.detail, outcome.text))
                        continue
                    print_text(job.title, outcome.text)
                    if outcome.kind == "done":
                        loaded.append(name)
                        job.result = outcome.answer
                        await self.look()
            finally:
                await self._give_back(worker)
        if job.cancelled and len(loaded) < len(names):
            job.state = "cancelled"
        elif problems:
            if loaded:
                problems.append(f"Loaded: {', '.join(loaded)}.")
            job.fail(" ".join(problems), "\n\n".join(filter(None, details)) or None)
        else:
            job.state = "done"

    async def _give_back(self, worker: Worker) -> None:
        """The process is not used again, because it may have a lot of memory."""
        await clean_up_after(worker)
        worker.end()
        self._workers.give_back(worker)

    # --- Files of the user --------------------------------------------------------------------------------------

    async def inspect(
        self, request: models.AeroInspectRequest, is_given_up: Callable[[], Awaitable[bool]]
    ) -> dict[str, Any]:
        """What is in the files, and what only the user can know. Nothing is stored."""
        task = {
            "task": "aero-inspect",
            "paths": await self._files(request),
            "options": request.options,
            "replace": request.replace or None,
        }
        return await self._jobs.look_at_files(task, is_given_up)

    async def add(self, request: models.AeroImportRequest) -> Job:
        fields = request.set
        if not fields.title.strip():
            raise Refused(422, "The data needs a title")
        if fields.effective_from:
            _check_date(fields.effective_from)
        if request.replace:
            replaced = await asyncio.to_thread(self.find, request.replace)
            if not replaced.answer()["added"]:
                raise Refused(422, "Only sets of own files can be replaced by a file")
        paths = await self._files(request)
        task = {
            "task": "aero-import",
            "paths": paths,
            "options": request.options,
            "set": fields.model_dump(by_alias=True),
            "replace": request.replace or None,
        }
        key = json.dumps(task, sort_keys=True)
        if same := self._jobs.running(key):
            return same
        job = Job("aero", f"Import {fields.title.strip()}", key)
        self._jobs.start(job, lambda: self._add(job, task))
        return job

    async def _add(self, job: Job, task: dict[str, Any]) -> None:
        async with self._jobs.one_import:
            worker = await self._workers.take()
            try:
                outcome = await self._jobs.run(job, worker, task)
            finally:
                await self._give_back(worker)
            if outcome.kind == "done":
                await self.look()
                job.state, job.result = "done", outcome.answer
            self._jobs.note(job, job.title, outcome)

    async def _files(self, request: models.AeroInspectRequest) -> list[str]:
        return [str(path) for path in await asyncio.to_thread(self._imports.files, request.paths)]


def _one_batch(table: pa.Table) -> pa.RecordBatch:
    batches = table.combine_chunks().to_batches()
    return batches[0] if batches else pa.RecordBatch.from_pylist([], schema=table.schema)


def _check_date(text: str) -> None:
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        raise Refused(422, f"There is no day {text}") from None


def _sentence(text: str) -> str:
    return text if text.endswith((".", "!", "?")) else f"{text}."
