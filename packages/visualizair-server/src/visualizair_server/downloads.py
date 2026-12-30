"""Recordings from sources: who offers them, what a download would cost, the job that does it, and the keys of the user.

The code of the sources comes from plugins, so it runs only in the workers. This side knows no source and no address of
one: it repeats what plugins say about themselves. A key is never part of a request, a task or an answer. The process
that downloads finds it by itself, and here only is known whether there is one.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from visualizair import keys
from visualizair.ingest.download import FETCHING

from . import models
from .catalog import Catalog
from .container import in_container, key_command
from .imports import Imports, Refused, WrongChoice
from .jobs import Job, Jobs
from .workers import Outcome, Workers

_OFFLINE = "The server was started with --offline, so nothing is downloaded."


class Downloads:
    def __init__(
        self,
        jobs: Jobs,
        workers: Workers,
        catalog: Catalog,
        imports: Imports,
        online: bool,
        only_here: bool,
        plugins: Sequence[Path] = (),
    ):
        """``only_here``: no other computer can reach the server."""
        self._jobs = jobs
        self._workers = workers
        self._catalog = catalog
        self._imports = imports
        self._online = online
        self._only_here = only_here
        self._plugins = plugins
        self._one_download = asyncio.Semaphore(1)
        self._one_estimate = asyncio.Semaphore(1)
        #: What the sources have said on a later day than that on which they were loaded, and when that was.
        self._renewed: tuple[tuple[int, float], list[dict[str, Any]]] | None = None

    async def answer(self, client: str | None) -> models.SourcesAnswer:
        sources = await self._sources()
        states, problem = await asyncio.to_thread(_states, sources)
        for source in sources:
            source["keys"] = [{**key, "state": states[key["variable"]]} for key in source["keys"]]
        reason = self._imports.no_target_reason if self._online else _OFFLINE
        return models.SourcesAnswer(
            online=self._online,
            enabled=reason is None,
            reason=reason,
            keys_here=self._why_no_keys(client) is None,
            key_command=key_command(self._plugins),
            keys_problem=problem,
            sources=sources,
        )

    async def _sources(self) -> list[dict[str, Any]]:
        """A copy that may be changed.

        The default of an option can be "yesterday", so a server that runs for days asks again on each of them.
        """
        loaded = await self._catalog.current()
        found, today = loaded["sources"], _day(time.time())
        if found and _day(loaded["time"]) != today:
            wanted = today, loaded["time"]
            if self._renewed is None or self._renewed[0] != wanted:
                self._renewed = wanted, await self._jobs.ask({"task": "sources"}, _never, self._one_estimate)
            found = self._renewed[1]
        return [dict(source) for source in found]

    async def _source(self, id: str) -> dict[str, Any]:
        await self._catalog.watch()  # who saves a plugin and uses it at once must not get the old one
        for source in await self._sources():
            if source["id"] == id:
                return source
        raise Refused(404, f"There is no source {id!r}. The plugin that brings it may have been removed.")

    # --- Estimate and download ----------------------------------------------------------------------------------

    async def estimate(
        self, id: str, request: models.EstimateRequest, is_given_up: Callable[[], Awaitable[bool]]
    ) -> models.SourceEstimate:
        """What the download would cost. It needs no network, no keys and no folder."""
        await self._source(id)
        task = {
            "task": "estimate",
            "source": id,
            "options": request.options,
            "area": request.area and request.area.model_dump(),
        }
        answer = await self._jobs.ask(task, is_given_up, self._one_estimate)
        if problem := answer.get("problem"):
            raise WrongChoice(problem["message"], problem["field"])
        return models.SourceEstimate(**answer)

    async def start(
        self, id: str, request: models.DownloadRequest, is_given_up: Callable[[], Awaitable[bool]]
    ) -> Job:
        """All that can be wrong without the network is found before there is a job."""
        if not self._online:
            raise Refused(403, _OFFLINE)
        if reason := self._imports.no_target_reason:
            raise Refused(403, reason)
        source = await self._source(id)
        if source["terms"] and not request.terms:
            raise WrongChoice(f"{source['title']} has terms that you have to agree to first.", "terms")
        await asyncio.to_thread(self._check_keys, source)
        await self.estimate(id, request, is_given_up)
        try:
            target = await asyncio.to_thread(self._imports.folder_of, request.name, request.overwrite)
        except Refused as refusal:
            if refusal.status != 422:
                raise
            raise WrongChoice(str(refusal), "name") from None
        self._jobs.check_free(target)
        job = Job("import", f"Download {target.name}", str(target), source=source["title"])
        task = {
            "task": "download",
            "source": id,
            "options": request.options,
            "area": request.area and request.area.model_dump(),
            "terms": request.terms,
            "out": str(target),
            "overwrite": request.overwrite,
        }
        self._jobs.start(job, lambda: self._download(job, target, task))
        return job

    async def _download(self, job: Job, target: Path, task: dict[str, Any]) -> None:
        """Two tasks, so that a download that waits for the network does not keep the imports of others waiting."""
        if self._one_download.locked():
            self._jobs.say(job, "Waits for another download")
        async with self._one_download:
            worker = await self._workers.take()
            try:
                outcome = await self._jobs.run(job, worker, task, (0.0, FETCHING, ""))
            finally:
                worker.end()  # it has had the keys, and the next task may be of another plugin
                self._workers.give_back(worker)
        outcome = await asyncio.to_thread(_masked, outcome)
        if job.cancelled and outcome.kind == "done":  # the wish came with the last bytes
            outcome = replace(outcome, kind="cancelled")
        self._jobs.note(job, job.title, outcome)
        if outcome.kind != "done":
            return
        # Waiting, so that a cancel ends it at once.
        job.state, job.progress = "waiting", FETCHING
        if self._jobs.one_import.locked():
            self._jobs.say(job, "Waits for another import")
        following = {**task, "task": "import-downloaded", "fetched": outcome.answer}
        await self._jobs.import_into(job, target, following, (FETCHING, 1 - FETCHING, ""))

    # --- Keys ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _check_keys(source: dict[str, Any]) -> None:
        # From now on this process knows them, and ``mask`` finds them in what the worker says.
        missing = [key["title"] for key in source["keys"] if keys.find(key["variable"]) is None]
        if missing:
            raise WrongChoice(f"{source['title']} needs your own key. Not set yet: {', '.join(missing)}.")

    def _why_no_keys(self, client: str | None) -> str | None:
        """Why a page at the address ``client`` must not save keys."""
        if in_container():
            why = "This server runs in a container, so keys are not saved in the page."
        elif not self._only_here or not _is_here(client):
            why = "Other computers can reach this server, so keys are not saved in the page."
        else:
            return None
        command = key_command(self._plugins)
        return f"{why} Type this on the computer of the server, with the name of the key: {command}"

    async def save_keys(self, body: bytes, client: str | None) -> None:
        """Saves and deletes keys: {"VARIABLE": "value" or null}. No message repeats anything of the body."""
        if reason := self._why_no_keys(client):
            raise Refused(403, reason)
        given = _keys_in(body)
        known = {key["variable"] for source in await self._sources() for key in source["keys"]}
        if not given.keys() <= known:
            raise Refused(422, "No source asks for a key of this name. Nothing was saved.")
        # First all of them, because "nothing was saved" has to be true.
        for variable, value in given.items():
            if value is None:
                continue
            if not value.strip():
                raise Refused(422, f"{variable} is empty. Nothing was saved.")
            if len(value) > keys.MAX_LENGTH:
                raise Refused(
                    422,
                    f"{variable} can have at most {keys.MAX_LENGTH:,} characters. Nothing was saved.",
                )
            if not value.strip().isprintable():
                raise Refused(
                    422, f"{variable} holds line breaks or other control characters. Nothing was saved."
                )
        await asyncio.to_thread(_keep, given)


def _day(seconds: float) -> int:
    """Of UTC, as the days of the sources."""
    return int(seconds // 86_400)


async def _never() -> bool:
    return False


def _keep(given: dict[str, str | None]) -> None:
    for variable, value in given.items():
        if value is None:
            keys.forget(variable)
        else:
            keys.store(variable, value)


def _keys_in(body: bytes) -> dict[str, str | None]:
    """Read by hand: an error of Pydantic would repeat the key."""
    try:
        given = json.loads(body)
    except (ValueError, RecursionError):
        given = None
    if not isinstance(given, dict) or not all(
        value is None or isinstance(value, str) for value in given.values()
    ):
        raise Refused(422, "Keys are sent as a JSON object of names and texts, or null to delete one.")
    return given


def _states(sources: list[dict[str, Any]]) -> tuple[dict[str, str | None], str | None]:
    """Where each key is, and what is wrong if the file with them cannot be read. The sources without a key still work."""
    states: dict[str, str | None] = {}
    problem = None
    for variable in {key["variable"] for source in sources for key in source["keys"]}:
        try:
            states[variable] = keys.where(variable)
        except keys.KeyProblem as error:
            states[variable], problem = None, str(error)
    return states, problem


def _masked(outcome: Outcome) -> Outcome:
    """The worker has done this already. Twice is safer, and here every token of the source is known as well."""
    return replace(
        outcome,
        message=keys.mask(outcome.message),
        detail=outcome.detail and keys.mask(outcome.detail),
        text=keys.mask(outcome.text),
    )


def _is_here(client: str | None) -> bool:
    try:
        address = ipaddress.ip_address(client or "")
    except ValueError:
        return False
    return address.is_loopback
