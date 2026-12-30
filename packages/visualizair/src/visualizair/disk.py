"""What systems put into the folders of users, and what they do with names. None of it is a recording or a plugin."""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import stat
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from . import patient

#: Folders that systems make at the top of a disk or in the home folder. Most let nobody in, and others hold deleted files.
_OF_SYSTEMS = {
    *("system volume information", "$recycle.bin", "lost+found", ".trash", ".trashes", ".fseventsd"),
    *(".spotlight-v100", ".temporaryitems", ".documentrevisions-v100"),
}
#: Files that appear in a folder when somebody looks at it.
_LEFT_BY_LOOKING = {".ds_store", "thumbs.db", "desktop.ini"}
#: Windows takes these names for devices, whatever comes after a dot.
_DEVICE = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.IGNORECASE)
#: ``stat.IO_REPARSE_TAG_MOUNT_POINT``, which Python has only on Windows.
_JUNCTION = 0xA0000003


def walk(top: Path, onerror: Callable[[OSError], None] | None = None) -> Iterator[tuple[Path, list[str]]]:
    """Every folder from ``top`` on with the names of its files, except links to other folders, hidden ones and what
    belongs to the system."""
    for here, folders, files in os.walk(top, onerror=onerror):
        folders[:] = sorted(name for name in folders if not is_passed_over(Path(here, name)))
        yield Path(here), sorted(name for name in files if not is_companion(name))


def files_in(top: Path) -> list[Path]:
    """All files that ``walk`` finds, sorted."""
    return sorted(file for here, names in walk(top) for name in names if (file := here / name).is_file())


def is_passed_over(folder: Path) -> bool:
    return folder.is_symlink() or _is_junction(folder) or is_hidden(folder) or is_of_system(folder)


def is_of_system(folder: Path) -> bool:
    """Whether no user has put it there: by its name, or because it is both hidden and closed, as the junction "My Music" in
    the documents of Windows is."""
    return folder.name.lower() in _OF_SYSTEMS or (is_hidden(folder) and _is_closed(folder))


def is_hidden(place: Path) -> bool:
    """With a mark of Windows or macOS, as AppData and ~/Library are. Names with a dot in front are for the readers to judge."""
    if sys.platform not in ("win32", "darwin"):
        return False
    try:
        facts = place.lstat()
    except OSError:
        return False
    return bool(
        getattr(facts, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN
        or getattr(facts, "st_flags", 0) & stat.UF_HIDDEN
    )


def files_like(folder: Path, pattern: str) -> list[Path]:
    """Sorted, and without companions."""
    return sorted(file for file in folder.glob(pattern) if not is_companion(file.name))


def names_in(folder: Path) -> list[str]:
    """What users and programs have put into the folder, sorted."""
    names = (entry.name for entry in folder.iterdir())
    return sorted(name for name in names if not is_of_no_interest(name))


def is_of_no_interest(name: str) -> bool:
    """Whether a file with this name was made by a system, without anybody asking for it."""
    return name.lower() in _LEFT_BY_LOOKING or is_companion(name)


def is_companion(name: str) -> bool:
    """On a disk with exFAT or FAT macOS keeps the attributes of the file NAME in a second one, "._NAME"."""
    return name.startswith("._")


def is_device(name: str) -> bool:
    """Whether Windows refuses files and folders with this name."""
    return _DEVICE.fullmatch(name) is not None


def lock_file(file: int) -> None:
    """Take the lock of an open file. ``BlockingIOError`` or ``PermissionError`` if somebody has it already. Any other
    ``OSError``: the disk knows no locks, as some in networks. The system itself takes a lock away from a program that was
    killed."""
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def make_private(folder: Path) -> None:
    """What somebody looks at is nothing for the other users of the computer."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)


def write_beside(file: Path, content: Mapping[str, Any]) -> None:
    """JSON, written beside the file first, so that a full disk does not destroy the old one, and nobody reads half of the
    new one.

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


def _is_junction(folder: Path) -> bool:
    """A link to a folder that Windows does not count as a link. A disk that is shown as a folder is none."""
    if sys.platform != "win32":
        return False
    try:
        return folder.lstat().st_reparse_tag == _JUNCTION and not os.path.ismount(folder)
    except OSError:
        return False


def _is_closed(folder: Path) -> bool:
    try:
        with os.scandir(folder):
            return False
    except PermissionError:
        return True
    except OSError:
        return False
