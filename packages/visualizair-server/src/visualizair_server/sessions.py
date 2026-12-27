"""Saved views: one small JSON file per view, in the user's data folder.

They are not in the folder of the dataset, because that can be read-only and is replaced by a new import.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

MAX_NAME = 80
#: What reading a file can raise that is not a saved view. RecursionError: brackets nested thousands of times.
_DAMAGED = (ValueError, KeyError, TypeError, RecursionError)


class BadName(ValueError):
    """The message is for the user."""


def default_folder() -> Path:
    if sys.platform == "win32":
        folder = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        folder = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return folder / "visualizair" / "views"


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
            return json.loads(self._file(dataset, name).read_bytes())["state"]
        except (FileNotFoundError, *_DAMAGED):
            return None

    def save(self, dataset: Path, name: str, state: dict[str, Any]) -> dt.datetime:
        file = self._file(dataset, name)
        file.parent.mkdir(parents=True, exist_ok=True)
        content = {"name": _checked(name), "dataset": str(dataset), "state": state}
        # Written beside it first, so that a full disk does not destroy the old view.
        with tempfile.NamedTemporaryFile("w", dir=file.parent, delete=False, encoding="utf-8") as new:
            try:
                json.dump(content, new, ensure_ascii=False)
                new.close()
                os.replace(new.name, file)
            except BaseException:
                new.close()
                Path(new.name).unlink(missing_ok=True)
                raise
        return _modified(file)

    def delete(self, dataset: Path, name: str) -> bool:
        try:
            self._file(dataset, name).unlink()
        except FileNotFoundError:
            return False
        return True

    def _of(self, dataset: Path) -> Path:
        """One folder per dataset. Two datasets may have the same name in different places."""
        return self._folder / _digest(str(dataset))

    def _file(self, dataset: Path, name: str) -> Path:
        """The name is in the file; its file name is a hash, so no name can lead to another place."""
        return self._of(dataset) / f"{_digest(_checked(name))}.json"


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
