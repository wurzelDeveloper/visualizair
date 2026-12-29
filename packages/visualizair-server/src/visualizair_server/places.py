"""What the systems do differently with folders and files: links, hidden ones, other computers, capitals, rights."""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
import sys
from collections.abc import Iterable
from pathlib import Path, PurePath

from visualizair.patient import patiently

#: ``stat.IO_REPARSE_TAG_MOUNT_POINT``, which Python has only on Windows.
_JUNCTION = 0xA0000003


def is_link(place: Path | os.DirEntry[str]) -> bool:
    return place.is_symlink() or is_junction(place)


def is_junction(place: str | os.PathLike[str]) -> bool:
    """A folder of Windows that leads to another one, but is no link for Python. A disk that is shown as a folder is none."""
    if sys.platform != "win32":
        return False
    try:
        return os.lstat(place).st_reparse_tag == _JUNCTION and not os.path.ismount(place)
    except OSError:
        return False


def is_hidden(place: Path | os.DirEntry[str]) -> bool:
    """By a dot in front, on Windows and macOS also by a mark: AppData and ~/Library have ordinary names."""
    if place.name.startswith("."):
        return True
    if sys.platform not in ("win32", "darwin"):
        return False
    try:
        info = place.stat(follow_symlinks=False)
    except OSError:
        return False
    return bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN
        or getattr(info, "st_flags", 0) & stat.UF_HIDDEN
    )


def is_elsewhere(path: PurePath, folders: Iterable[PurePath]) -> bool:
    r"""Whether it is on another computer, or a device, and none of ``folders`` on the same share.

    To be asked first: Windows contacts the computer of ``\\computer\share`` at the first look, and offers it the login of
    the user.
    """
    known = (folder.drive.lower() for folder in folders)
    return path.drive.startswith("\\\\") and path.drive.lower() not in known


def is_same(one: Path, other: Path) -> bool:
    """Whether both names lead to one folder. Windows and macOS do not mind capitals, and a disk can have two names."""
    if one.resolve() == other.resolve():
        return True
    try:
        # Some disks in a network give every file the number 0.
        return one.stat().st_ino != 0 and os.path.samefile(one, other)
    except OSError:
        return False


def way_down(folder: Path, path: Path) -> list[Path] | None:
    """The places below ``folder`` that lead to ``path``, with it. None if it is not in there. Both are resolved."""
    places = [path, *path.parents]
    if path.is_relative_to(folder):
        return places[: len(path.parts) - len(folder.parts)]
    if sys.platform == "darwin":  # there "resolve" keeps the capitals that were typed
        for number, place in enumerate(places):
            if is_same(place, folder):
                return places[:number]
    return None


def can_write(folder: Path) -> bool:
    if sys.platform != "win32":
        return os.access(folder, os.W_OK)
    # There os.access does not know the rights, and tempfile takes a missing one for a taken name and tries thousands.
    attempt = folder / f".visualizair-{secrets.token_hex(8)}"
    try:
        attempt.mkdir()
    except OSError:
        return False
    with contextlib.suppress(OSError):
        patiently(attempt.rmdir)
    return True


def no_folder(path: Path) -> str:
    """The message for a path from the command line that is not a folder."""
    if sys.platform == "win32" and '"' in str(path):  # '.\my data\', as the Tab key of PowerShell writes it
        return f"{path} is not a folder. Leave out the backslash at the end of a folder in quotes."
    return f"{path} is not a folder"
