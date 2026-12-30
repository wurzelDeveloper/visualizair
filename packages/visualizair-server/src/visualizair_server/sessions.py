"""Saved views: one small JSON file per view, in the user's data folder.

They are not in the folder of the dataset, because that can be read-only and is replaced by a new import.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import secrets
import sys
import unicodedata
from pathlib import Path
from typing import Any

from visualizair import patient
from visualizair.plugins.folders import data_folder

MAX_NAME = 80
#: What reading a file can raise that is not a saved view. RecursionError: brackets nested thousands of times.
_DAMAGED = (ValueError, KeyError, TypeError, RecursionError)


class BadName(ValueError):
    """The message is for the user."""


def default_folder() -> Path:
    return data_folder() / "views"


class Sessions:
    def __init__(self, folder: Path | None = None):
        self._folder = folder or default_folder()

    def names(self, dataset: Path) -> list[tuple[str, dt.datetime]]:
        """Name and time of the last change, by name."""
        found = []
        for file in self._of(dataset).glob("*.json"):
            try:
                content = json.loads(file.read_bytes())
                found.append((str(content["name"]), _modified(file)))
            except (OSError, *_DAMAGED):
                continue  # not one of ours, or just deleted
        return sorted(found, key=lambda view: view[0].casefold())

    def load(self, dataset: Path, name: str) -> dict[str, Any] | None:
        try:
            content = patient.patiently(self._file(dataset, name).read_bytes)
            return json.loads(content)["state"]
        except (FileNotFoundError, *_DAMAGED):
            return None

    def save(self, dataset: Path, name: str, state: dict[str, Any]) -> dt.datetime:
        file = self._file(dataset, name)
        make_private(self._folder)
        make_private(file.parent)
        write_beside(file, {"name": _checked(name), "dataset": str(dataset), "state": state})
        return _modified(file)

    def delete(self, dataset: Path, name: str) -> bool:
        try:
            patient.patiently(self._file(dataset, name).unlink)
        except FileNotFoundError:
            return False
        return True

    def _of(self, dataset: Path) -> Path:
        """One folder per dataset. Two datasets may have the same name in different places."""
        key = _key(dataset)
        folder = self._folder / dataset_digest(dataset)
        if key != str(dataset):  # what the first versions took, for as long as somebody has views from then
            for typed in (dataset, settled(dataset), dataset.resolve()):
                _take_over(self._folder / _digest(str(typed)), folder)
        return folder

    def _file(self, dataset: Path, name: str) -> Path:
        """The name is in the file; its file name is a hash, so no name can lead to another place."""
        return self._of(dataset) / f"{_digest(_checked(name))}.json"


def dataset_digest(dataset: Path) -> str:
    """Names the folder or file of a dataset."""
    return _digest(_key(dataset))


def settled(path: Path) -> Path:
    """Without "..", as a person would write it. Links stay as typed."""
    return path.resolve() if ".." in path.parts else path


def make_private(folder: Path) -> None:
    """What somebody looks at is nothing for the other users of the computer."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)


def write_beside(file: Path, content: dict[str, Any]) -> None:
    """Written beside it first, so that a full disk does not destroy the old file, and nobody reads half of the new one.

    Not with ``tempfile``: on Windows it takes a missing right for a taken name, and tries thousands of others.
    """
    text = json.dumps(content, allow_nan=False)
    new = file.with_name(f".{file.stem}-{secrets.token_hex(8)}.new")
    try:
        # Only for the user, wherever the folder is.
        with open(
            new, "x", encoding="ascii", opener=lambda name, flags: os.open(name, flags, 0o600)
        ) as stream:
            stream.write(text)
        patient.replace(new, file)
    except BaseException:
        with contextlib.suppress(OSError):
            new.unlink(missing_ok=True)
        raise


def _key(dataset: Path) -> str:
    """The same for all ways that lead to one folder, also through a link. Linux tells capitals apart."""
    if sys.platform == "win32":
        return os.path.normcase(dataset.resolve())
    if sys.platform == "darwin":
        return unicodedata.normalize("NFC", unicodedata.normalize("NFC", str(dataset.resolve())).casefold())
    return str(dataset.resolve())


def _take_over(old: Path, new: Path) -> None:
    """Moves the views. One whose name exists there already stays where it is, so that none is lost."""
    if old == new or not old.is_dir():
        return
    with contextlib.suppress(OSError):  # a view that is in use follows next time
        new.mkdir(parents=True, exist_ok=True)
        for file in old.glob("*.json"):
            if not (new / file.name).exists():
                file.rename(new / file.name)
        old.rmdir()


def _checked(name: str) -> str:
    name = unicodedata.normalize("NFC", name).strip()
    if not name or len(name) > MAX_NAME:
        raise BadName(f"The name of a view needs 1 to {MAX_NAME} characters")
    if name in (".", "..") or any(c in "/\\" or unicodedata.category(c)[0] == "C" for c in name):
        raise BadName("The name of a view cannot contain slashes or control characters")
    return name


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _modified(file: Path) -> dt.datetime:
    return dt.datetime.fromtimestamp(file.stat().st_mtime, dt.UTC)
