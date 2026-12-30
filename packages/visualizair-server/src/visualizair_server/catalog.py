"""Which plugins there are now. Their code runs only in the workers; the server itself just watches the files."""

from __future__ import annotations

import asyncio
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import Any

from visualizair import plugins

from .workers import RETRY_SECONDS, StartFailure, Workers

_VERSION = re.compile(r"[0-9a-f]{16}")


class Catalog:
    def __init__(self, folders: list[str], workers: Workers, tell: Callable[[dict[str, Any]], None]):
        self._folders = folders
        self._workers = workers
        self._tell = tell
        #: The files that the loaded plugins were made from.
        self._fingerprint: dict[str, str] | None = {}
        self._loading: asyncio.Task[dict[str, Any]] | None = None
        self._failed = 0.0
        #: Folder ``web`` by plugin, also of those whose Python part has a mistake at the moment.
        self._web: dict[str, str] = {}
        #: What plugins declare in their style.toml, for ``style.load``. None until they have been loaded.
        self.settings: dict[str, dict[str, Any]] | None = None
        #: Who offers aeronautical data. None until they have been loaded.
        self._aero_sources: list[dict[str, Any]] | None = None
        #: What is wrong with plugins and stands in the terminal already.
        self._printed: set[str] = set()

    async def current(self) -> dict[str, Any]:
        """What ``tasks.load`` found. The first call takes as long as a process needs to start."""
        if self._loading is None:
            self._fingerprint = await self._look()
        if self._loading is None or (self._failed and time.monotonic() - self._failed > RETRY_SECONDS):
            self._reload()
        return await asyncio.shield(self._loading)

    async def watch(self) -> None:
        """Called again and again. As long as nobody has asked for plugins, there is nothing to do."""
        if self._loading is None:
            return
        now = await self._look()
        if now != self._fingerprint:
            self._fingerprint = now
            self._workers.renew()
            self._reload().add_done_callback(self._loaded)

    async def file(self, plugin: str, version: str, path: str) -> tuple[Path, bool] | None:
        """A file for the page, and whether it is certainly the one of this version. None if there is none.

        A page that asks for the version before a change gets the file as it is now, and soon hears of the new version.
        Only from the folder ``web`` of the plugin, and no link leads out of there.
        """
        found = await self.current()
        is_current = version in [p["version"] for p in found["plugins"] if p["id"] == plugin]
        if not is_current and not _VERSION.fullmatch(version):
            return None
        folder = self._web.get(plugin)
        if folder is None:
            return None

        # Windows would look at another disk or computer, or at a second content of a file, before it is refused below.
        if PureWindowsPath(path).anchor or ":" in path:
            return None

        def find() -> tuple[Path, bool] | None:
            root = Path(folder).resolve()
            try:
                file = (root / path).resolve()
                if not file.is_relative_to(root) or not file.is_file():
                    return None
                return file, is_current and file.stat().st_mtime < found["time"]
            except (OSError, ValueError, RuntimeError):
                return None

        return await asyncio.to_thread(find)

    def _look(self) -> Any:
        return asyncio.to_thread(plugins.fingerprint, self._folders)

    def _reload(self) -> asyncio.Task[dict[str, Any]]:
        self._failed = 0.0
        self._loading = asyncio.create_task(self._load())
        return self._loading

    async def _load(self) -> dict[str, Any]:
        try:
            worker = await self._workers.take()
        except StartFailure as failure:
            self._failed = time.monotonic()
            problem = plugins.Problem("all plugins", failure.args[0], detail=failure.detail).answer()
            self._print([problem])
            return {"plugins": [], "aeroSources": [], "sources": [], "problems": [problem]}
        self._workers.give_back(worker)
        self._web |= worker.plugins["web"]
        if asyncio.current_task() is self._loading:
            # What the process has read, which can be newer than what was seen before it started. Otherwise a mistake
            # that is saved and taken back within this time would stay.
            self._fingerprint = worker.plugins["files"]
        if worker.plugins["settings"] != self.settings:
            self.settings = worker.plugins["settings"]
            self._tell({"type": "style"})
        if worker.plugins["aeroSources"] != self._aero_sources:
            if self._aero_sources is not None:
                self._tell({"type": "aero"})
            self._aero_sources = worker.plugins["aeroSources"]
        self._print(worker.plugins["problems"])
        return worker.plugins

    def _print(self, problems: list[dict[str, Any]]) -> None:
        """Whoever looks for a plugin that the page does not offer may look into the terminal first."""
        found = {str(plugins.Problem(**problem)) for problem in problems if not problem["hint"]}
        for text in sorted(found - self._printed):
            print(f"Note: a plugin cannot be used. {text}", file=sys.stderr, flush=True)
        self._printed = found

    def _loaded(self, task: asyncio.Task[dict[str, Any]]) -> None:
        if task is self._loading and not task.cancelled():  # not replaced by a newer one
            self._tell({"type": "plugins"})
