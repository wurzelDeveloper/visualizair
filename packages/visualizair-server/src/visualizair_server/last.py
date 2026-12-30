"""What was open last, so that the next start goes on there: small JSON files in the user's data folder.

They are here and not in the browser, so that another browser and another port find them too, and in a container whoever
keeps its volume. What the page puts in is given back as it is: only the page knows how to read it.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from visualizair import patient
from visualizair.disk import make_private, write_beside
from visualizair.plugins.folders import data_folder

from .sessions import dataset_digest, settled

#: Of start.json. A file of another version counts as none.
VERSION = 1
Place = Literal["recording", "airspace"]
#: What reading a file can raise that is not ours, or that nobody can send on. RecursionError: thousands of brackets.
_DAMAGED = (ValueError, RecursionError)
#: What a computer that lost its power has left. A younger one may be on its way.
_LEFT_AFTER_S = 3600
#: The page waits for the answer before it shows anything, so on Windows a file in use counts as none soon.
_PATIENCE_S = 0.5


@dataclass(frozen=True)
class Start:
    """Everything that is missing or not understood is None or empty."""

    place: Place | None = None
    dataset: str | None = None
    folders: tuple[str, ...] = ()
    general: dict[str, Any] | None = None


class Last:
    """Two servers may share the folder. The last one to write wins, and nobody sees half a file."""

    def __init__(self, folder: Path | None = None, fresh: bool = False):
        """``fresh``: what was kept before counts as nothing, but stays until something else takes its place."""
        #: Another one with every start. A browser tab outlives the server, and what it shows may be from another folder.
        self.run = secrets.token_hex(8)
        #: Folders of last time that are not there now, such as a disk that is not plugged in. They are not forgotten.
        self.missing: tuple[Path, ...] = ()
        self._folder = folder or data_folder() / "last"
        self._fresh = fresh
        #: What was written since the start: files of states, and the parts "place" and "general" of start.json.
        self._written: set[Path | str] = set()
        self._tidy = False
        self._lock = threading.Lock()

    def start(self) -> Start:
        kept = self._read_start()
        general = kept.general if self._counts("general") else None
        return replace(kept, general=general) if self._counts("place") else Start(general=general)

    def folders(self) -> tuple[list[Path], list[Path]]:
        """The folders served when a recording was opened last: those that are there, and those that are gone."""
        there, gone = [], []
        for folder in map(Path, self.start().folders):
            (there if os.path.isdir(folder) else gone).append(folder)
        return there, gone

    def state(self, dataset: Path | None) -> dict[str, Any] | None:
        """Of a recording, or without one of the airspaces alone."""
        file = self._state(dataset)
        return _object(_content(file).get("state")) if self._counts(file) else None

    def save(
        self,
        dataset: Path | None,
        served: Sequence[Path],
        general: dict[str, Any] | None,
        state: dict[str, Any] | None,
    ) -> None:
        """Without ``general`` or ``state``, what is kept of it stays: something was opened, and nothing changed there.

        Raises OSError if the folder cannot be written to, and ValueError if JSON has no words for a value.
        """
        with self._lock:
            if self._fresh and not self._written and general is None and state is None:
                return  # somebody only looks
            before = self._read_start()
            opened = (str(settled(folder)) for folder in (*served, *self.missing))
            folders = tuple(dict.fromkeys(opened)) if dataset else before.folders
            path = str(settled(dataset)) if dataset else None
            if state is not None:
                file = self._state(dataset)
                self._write(file, {"dataset": path, "state": state})
                self._written.add(file)
            self._write(
                self._start,
                {
                    "version": VERSION,
                    "place": "recording" if dataset else "airspace",
                    "dataset": path,
                    "folders": folders,
                    "general": before.general if general is None else general,
                },
            )
            self._written |= {"place"} if general is None else {"place", "general"}

    @property
    def _start(self) -> Path:
        return self._folder / "start.json"

    def _state(self, dataset: Path | None) -> Path:
        return self._folder / f"{dataset_digest(dataset) if dataset else 'airspace'}.json"

    def _counts(self, part: Path | str) -> bool:
        return not self._fresh or part in self._written

    def _read_start(self) -> Start:
        content = _content(self._start)
        if content.get("version") != VERSION:
            return Start()
        place, dataset, folders = (content.get(name) for name in ("place", "dataset", "folders"))
        texts = [folder for folder in folders if isinstance(folder, str)] if isinstance(folders, list) else []
        return Start(
            place=place if place in ("recording", "airspace") else None,
            dataset=dataset if isinstance(dataset, str) else None,
            folders=tuple(text for text in texts if os.path.isabs(text)),
            general=_object(content.get("general")),
        )

    def _write(self, file: Path, content: dict[str, Any]) -> None:
        make_private(self._folder)
        if not self._tidy:
            self._tidy = True
            _remove_leftovers(self._folder)
        write_beside(file, content)


def _content(file: Path) -> dict[str, Any]:
    """Empty if there is no such file, or if it is not one of ours."""
    try:
        content = json.loads(patient.patiently(file.read_bytes, _PATIENCE_S))
        json.dumps(content, allow_nan=False)  # Python reads NaN and 1e999, and no page understands them
    except (OSError, *_DAMAGED):
        return {}
    return _object(content) or {}


def _object(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _remove_leftovers(folder: Path) -> None:
    for file in folder.glob(".*.new"):
        with contextlib.suppress(OSError):
            if time.time() - file.stat().st_mtime > _LEFT_AFTER_S:
                file.unlink()
