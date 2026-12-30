"""What the page may import: from which folders, with which options, and where to.

Everything here is checked in the server, before a process gets to see it. Other programs of the user are not kept out,
but whoever has only the page, for example on another computer, gets no further than these folders.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from visualizair.disk import is_device
from visualizair.ingest.inputs import make_options
from visualizair.sources.base import ReaderError

from .container import in_container
from .models import FileEntry, FolderAnswer, FolderEntry
from .places import (
    can_write,
    is_elsewhere,
    is_hidden,
    is_junction,
    is_link,
    no_folder,
    way_down,
)

#: More files or folders than this are not listed.
MAX_ENTRIES = 2000
MAX_NAME = 80
_NO_FOLDERS = (
    "Other computers can reach this server, so it needs to know which files may be imported: "
    "start it with --import-from FOLDER"
)
_NO_TARGET = (
    "The server shows single datasets and has no folder for new ones. Start it with a folder that contains datasets: "
    "visualizair serve FOLDER"
)
_ANOTHER_FOLDER = "The option --import-from of visualizair serve allows another folder."
_MOUNT = "Mount the folder with your files at /import when you start the container."
#: The fields of ``ImportOptions`` that the page may set. The others decide how much of the computer an import takes.
OPTIONS = frozenset(
    (
        *("reader", "profile", "columns", "units", "key", "area", "start", "end", "source_name", "licence"),
        *("max_position_age_s", "max_speed_ms", "max_altitude_m", "gap_s", "slow_factor", "max_gap_s"),
        *("stop_s", "line_gap_s", "include_vehicles", "include_never_airborne", "turn_deg"),
    )
)


class Refused(Exception):
    """The message is for the user, ``status`` for the program, and ``field``, where there is one, says what it is about."""

    def __init__(self, status: int, message: str, field: str | None = None):
        super().__init__(message)
        self.status = status
        self.field = field


class WrongChoice(Refused):
    """``field`` names what the user has to change: an option of the source, "area", "name" or "terms"."""

    def __init__(self, message: str, field: str | None = None):
        super().__init__(422, message, field)


@dataclass(frozen=True)
class Imports:
    """``folders`` are those from which files may be chosen, for recordings and for aeronautical data.

    ``target`` is None if there is no place for new recordings. ``reason`` says why none can be imported, which is either
    that or that there are no ``folders``. Downloads need only a target, and aeronautical data only folders.
    """

    target: Path | None
    folders: tuple[Path, ...]
    reason: str | None = None

    @classmethod
    def allowed(
        cls, target: Path | None, served: Sequence[Path], only_here: bool, given: Sequence[str | Path] = ()
    ) -> Imports:
        """``given`` are the folders of ``--import-from``. They replace the usual ones."""
        folders = [Path(folder).expanduser().resolve() for folder in given]
        for folder in folders:
            if not folder.is_dir():
                raise ReaderError(f"--import-from: {no_folder(folder)}")
        reason = None
        if not folders and only_here:
            folders = [*_home(), *(folder.resolve() for folder in served)]
        if target is None:
            reason = _NO_TARGET
        elif not can_write(target):
            reason = f"The folder for new datasets, {target}, cannot be written to."
        if reason:
            target = None
        elif not folders:
            reason = _NO_FOLDERS
        return cls(target, tuple(dict.fromkeys(folders)), reason)

    @property
    def no_target_reason(self) -> str | None:
        """Why nothing can be downloaded either."""
        return self.reason if self.target is None else None

    def check_enabled(self) -> None:
        if self.reason:
            raise Refused(403, self.reason)

    def _check_folders(self) -> None:
        if not self.folders:
            raise Refused(403, _NO_FOLDERS)

    # --- Files --------------------------------------------------------------------------------------------------

    def file(self, text: str) -> Path:
        """The real place of a file or folder that the page has named, if it may be used."""
        self._check_folders()
        try:
            if "\0" in text:  # Windows does not mind before the file is opened
                raise ValueError
            given = Path(text).expanduser()
            if not given.is_absolute():
                raise Refused(422, f"{text!r} is not a complete path. It has to begin at the top, or with ~")
            path = None if is_elsewhere(given, self.folders) else given.resolve()
        except (OSError, ValueError, RuntimeError):  # a null character, an unknown ~user, links in a circle
            raise Refused(422, f"{text!r} is not a usable path") from None
        if path is None or not self._is_allowed(path):  # the same answer whether it exists or not
            raise Refused(
                403,
                f"{text} cannot be used. Files can be imported from {_list(self.folders)}, but not from hidden folders. "
                + (_MOUNT if in_container() else _ANOTHER_FOLDER),
            )
        if not path.exists():
            raise Refused(404, f"{text} does not exist")
        return path

    def files(self, texts: Sequence[str]) -> list[Path]:
        """The same for everything that is to be imported, also for what lies in chosen folders."""
        paths = list(dict.fromkeys(self.file(text) for text in texts))
        places, seen = list(paths), set()
        # A link that leads back to them is the only kind that the engine never follows.
        above = set.intersection(*({path, *path.parents} for path in paths)) if paths else set()
        while places:
            place = places.pop()
            if place in seen:
                continue
            seen.add(place)
            for here, folders, names in os.walk(place):  # nothing if it is a file
                if place not in paths:  # behind a link. The engine passes over hidden folders, too.
                    folders[:] = [name for name in folders if not is_hidden(Path(here, name))]
                links = [name for name in (*folders, *names) if os.path.islink(os.path.join(here, name))]
                for name in [name for name in folders if is_junction(os.path.join(here, name))]:
                    folders.remove(name)  # Python would go in there. The engine does not.
                    # Windows has hidden ones of its own, such as "My Music" in the documents of every user.
                    if not is_hidden(Path(here, name)):
                        links.append(name)
                for name in links:
                    inside = os.path.join(here, name)
                    target = self._follow(inside)
                    if target is None:
                        raise Refused(
                            403, f"{inside} is a link to a place from which files cannot be imported."
                        )
                    if os.path.islink(inside) and target not in above:  # there may be more links in it
                        places.append(target)
        return paths

    def listing(self, text: str | None) -> FolderAnswer:
        """What is in a folder, for choosing. Hidden files and links that lead out are left out."""
        self._check_folders()
        folder = self.file(text) if text else self.folders[0]
        if not folder.is_dir():
            raise Refused(422, f"{folder} is not a folder")
        folders, files = [], []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if is_hidden(entry) or not self._is_shown(entry):
                        continue
                    (folders if entry.is_dir() else files).append(entry)
            folders.sort(key=_order)
            files.sort(key=_order)
            return FolderAnswer(
                path=str(folder),
                parent=str(folder.parent)
                if folder.parent != folder and self._is_allowed(folder.parent)
                else None,
                folders=[FolderEntry(name=_text(e.name), path=_text(e.path)) for e in folders[:MAX_ENTRIES]],
                files=[
                    FileEntry(name=_text(e.name), path=_text(e.path), bytes=_size(e))
                    for e in files[:MAX_ENTRIES]
                ],
                truncated=max(len(folders), len(files)) > MAX_ENTRIES,
            )
        except PermissionError:
            raise Refused(403, f"{folder} cannot be opened: you have no permission to read it") from None

    def _is_shown(self, entry: os.DirEntry[str]) -> bool:
        if is_link(entry):
            path = self._follow(entry.path)
            return path is not None and path.exists()
        return entry.is_dir() or entry.is_file()  # no sockets, pipes and devices

    def _follow(self, link: str) -> Path | None:
        """Where a link leads, if files there may be used."""
        try:
            path = Path(link).resolve()
        except (OSError, RuntimeError):  # links in a circle, before Python 3.13
            return None
        return path if self._is_allowed(path) else None

    def _is_allowed(self, path: Path) -> bool:
        ways = (way_down(folder, path) for folder in self.folders)
        return any(way is not None and not any(map(is_hidden, way)) for way in ways)

    # --- Name and options ---------------------------------------------------------------------------------------

    def folder_of(self, name: str, overwrite: bool) -> Path:
        """Where a dataset with this name goes."""
        if self.target is None:
            raise Refused(403, self.reason or _NO_TARGET)
        folder = self.target / _checked(name)
        if is_link(folder):
            raise Refused(422, f"{folder.name} is a link to another folder. Choose another name.")
        if folder.exists() and not overwrite:
            raise Refused(
                409, f"There is already something called {folder.name}. Choose another name, or replace it."
            )
        return folder

    @staticmethod
    def options(given: dict[str, Any]) -> dict[str, Any]:
        """The options, if the page may set them and they make sense."""
        for name in given:
            if name not in OPTIONS:
                raise Refused(422, f"{name!r} is not an import option of the page")
        profile = given.get("profile")
        if profile is not None and not (
            isinstance(profile, str) and profile.replace("-", "").replace("_", "").isalnum()
        ):
            raise Refused(
                422, f"{profile!r} is not the name of a table profile"
            )  # the engine would take a path, too
        make_options(given)
        return given


def _home() -> list[Path]:
    try:
        home = Path.home().resolve()
    except RuntimeError:
        return []
    return [home] if home != home.parent else []  # the "home" of some services is the whole disk


def _checked(name: str) -> str:
    """The name of a folder that works on every system."""
    name = unicodedata.normalize("NFC", name).strip()
    if not name or len(name) > MAX_NAME:
        raise Refused(422, f"The name of a dataset needs 1 to {MAX_NAME} characters")
    if any(letter in '/\\:*?"<>|' or unicodedata.category(letter)[0] == "C" for letter in name):
        raise Refused(422, 'The name of a dataset cannot contain / \\ : * ? " < > |')
    if name.startswith((".", "~")) or name.endswith("."):
        raise Refused(422, "The name of a dataset cannot begin or end with a dot, or begin with ~")
    if is_device(name):
        raise Refused(422, f"Windows keeps the name {name} for itself. Choose another one.")
    return name


def _order(entry: os.DirEntry[str]) -> str:
    return entry.name.casefold()


def _size(entry: os.DirEntry[str]) -> int:
    try:
        return entry.stat().st_size
    except OSError:  # just deleted
        return 0


def _text(name: str) -> str:
    """Names that are not valid UTF-8 are shown with question marks. They can only be chosen with their folder."""
    return name.encode("utf-8", "replace").decode()


def _list(folders: Sequence[Path]) -> str:
    return ", ".join(str(folder) for folder in folders)
