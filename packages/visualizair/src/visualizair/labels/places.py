"""Where label sets are, and who labels on this computer."""

from __future__ import annotations

import errno
import json
import os
import re
import secrets
import threading
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .. import patient
from ..disk import is_device, is_hidden, make_private, write_beside
from ..plugins.folders import data_folder
from ..style.colors import suggest
from . import files
from .files import ABOUT, GIT, About, about_text
from .model import LabelError, NotSaved, checked_title, id_of, person_name

if TYPE_CHECKING:
    from .labelset import LabelSet

#: Further folders with label sets, separated as in PATH.
VARIABLE = "VISUALIZAIR_LABELS"

_given: tuple[Path, ...] = ()
_known: dict[Path, LabelSet] = {}
#: One for each folder, so that nobody waits while a large set is read for the first time.
_locks: dict[Path, threading.RLock] = {}


def use_folders(folders: Iterable[str | os.PathLike[str]]) -> None:
    """The folders with label sets that this process uses, beside the user's own and those of ``VISUALIZAIR_LABELS``."""
    global _given
    if isinstance(folders, (str, os.PathLike)):
        folders = [folders]
    _given = tuple(Path(folder).expanduser().absolute() for folder in folders)


def own_folder() -> Path:
    return data_folder() / "labels"


def given_folders() -> list[Path]:
    named = [
        Path(name).expanduser().absolute() for name in os.environ.get(VARIABLE, "").split(os.pathsep) if name
    ]
    return list(dict.fromkeys([*_given, *named]))


def new_folder() -> Path:
    """Where new sets go: the first given folder that is no set itself and can be written, else that of the user."""
    for given in given_folders():
        if given.is_dir() and not files.is_set(given) and os.access(given, os.W_OK):
            return given
    return own_folder()


# --- Finding ----------------------------------------------------------------------------------------------------


@dataclass
class Found:
    #: Folder of each set by its name.
    folders: dict[str, Path] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def find() -> Found:
    """Looks at names only, so that it is quick enough to be called every second."""
    found, seen = Found(), set()
    for place in (own_folder(), *given_folders()):
        for inner in _inside(place, found.problems):
            real = inner.resolve()
            if real in seen:  # one folder in two ways
                continue
            seen.add(real)
            name = name_of(inner)
            if other := found.folders.get(name):
                found.problems.append(
                    f"The label set {inner} is not loaded, because {other} has the same name. Rename one of the folders."
                )
            else:
                found.folders[name] = inner
    return found


def _inside(place: Path, problems: list[str]) -> Iterator[Path]:
    if files.is_set(place):
        yield place
        return
    try:
        inner = sorted(place.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return
    except OSError as error:
        problems.append(_closed(place, error.strerror or str(error)))
        return
    for folder in inner:
        if folder.name.startswith(".") or not os.path.isdir(folder) or is_hidden(folder):
            continue
        if files.is_set(folder):
            yield folder
        elif not os.access(folder, os.R_OK | os.X_OK):
            problems.append(_closed(folder, os.strerror(errno.EACCES)))


def _closed(folder: Path, reason: str) -> str:
    return f"{folder} cannot be read ({reason}), so nobody knows whether there are label sets in it."


def name_of(folder: Path) -> str:
    """In names of tables and in addresses, so with nothing that means something there."""
    return re.sub(r"[^A-Za-z0-9_-]", "-", folder.absolute().name) or "labels"


def version() -> str:
    """Changes with every label in any set. Opens no file."""
    return version_of({name: files.stats_of(folder) for name, folder in find().folders.items()})


def versions() -> dict[str, str]:
    """Of each set by its name, also of those that cannot be opened. As cheap as ``version``."""
    return {name: files.digest_of(files.stats_of(folder)) for name, folder in find().folders.items()}


def named(name: str) -> LabelSet | None:
    """The set with this name. Unlike ``open_set`` it never takes a name for a folder, so it may come from anywhere."""
    folder = find().folders.get(name)
    return None if folder is None else _of(folder)


def version_of(stats: dict[str, files.Stats]) -> str:
    return files.digest_of({name: files.digest_of(found) for name, found in stats.items()})


def sets() -> dict[str, LabelSet]:
    """All label sets by name, as their files are now."""
    return _load()[0]


def problems() -> list[str]:
    """Why some sets cannot be used. What is wrong inside of a set is in its own ``problems``."""
    return _load()[1]


def _load() -> tuple[dict[str, LabelSet], list[str]]:
    found = find()
    usable: dict[str, LabelSet] = {}
    for name, folder in sorted(found.folders.items()):
        try:
            usable[name] = _of(folder)
        except LabelError as error:
            found.problems.append(str(error))
    return usable, found.problems


def _of(folder: Path) -> LabelSet:
    """The same object each time, because it remembers what it has read."""
    from .labelset import LabelSet

    with _locks.setdefault(folder, threading.RLock()):
        known = _known.get(folder)
        if known is None:
            known = _known[folder] = LabelSet(folder)
        else:
            known.refresh()
        return known


def open_set(name_or_folder: str | os.PathLike[str]) -> LabelSet:
    """A label set by its name, or by its folder."""
    found = find()
    if isinstance(name_or_folder, str) and name_or_folder in found.folders:
        return _of(found.folders[name_or_folder])
    folder = Path(name_or_folder).expanduser().absolute()
    if folder.is_dir() and files.is_set(folder):
        return _of(folder)
    names = sorted(found.folders)
    if not names:
        raise LabelError(f'There is no label set "{name_or_folder}", and no other one yet. {how_to_begin()}')
    raise LabelError(f'There is no label set "{name_or_folder}"{suggest(str(name_or_folder), names)}')


def how_to_begin() -> str:
    """For somebody who has no label set yet, and perhaps the folder of one from somebody else."""
    return (
        "Create one with: visualizair labels new TITLE. Or, if you have received the folder of a label set, copy it into"
        f" {new_folder()}"
    )


def create(title: str, folder: str | os.PathLike[str] | None = None, by: str | None = None) -> LabelSet:
    """A new, empty label set. ``folder``: where its folder is made, by default ``labels.folder()``. ``by`` is the short name
    of whoever creates it. It is only checked, so that nobody finds out later that one is needed."""
    title = checked_title(title, "The title of a label set")
    who(by)
    place = Path(folder).expanduser().absolute() if folder is not None else new_folder()
    if files.is_set(place):
        raise LabelError(f"{place} is a label set itself. Choose the folder in which it lies")
    name = id_of(title)
    name = f"{name}-labels" if is_device(name) else name
    target = place / name
    if name in find().folders or target.exists():
        raise LabelError(f'There is already a label set "{name}". Choose another title')
    # It gets its name when it is complete. So a full disk leaves nothing behind that would block the name.
    work = place / f".{name}-{secrets.token_hex(4)}.new"
    try:
        if place == own_folder():
            make_private(work)
        else:
            work.mkdir(parents=True)
        (work / files.PEOPLE).mkdir()
        write_text(work / GIT[0], GIT[1])
        write_text(work / ABOUT, about_text(About(id=secrets.token_hex(8), title=title)))
        patient.rename(work, target)
    except OSError as error:
        patient.remove_folder(work)
        raise NotSaved(f"The label set {target} could not be created: {error.strerror or error}") from error
    return _of(target)


def write_text(file: Path, text: str) -> None:
    with open(file, "x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


# --- Who labels -------------------------------------------------------------------------------------------------


def _me_file() -> Path:
    return data_folder() / "labels-me.json"


def _read_me() -> dict[str, str]:
    try:
        found = json.loads(_me_file().read_bytes())
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(found, dict):
        return {}
    known = {}
    with suppress(LabelError):
        known["name"] = person_name(found.get("name"))
    if isinstance(found.get("writer"), str) and re.fullmatch(r"[0-9a-f]{6}", found["writer"]):
        known["writer"] = found["writer"]
    return known


def me() -> str | None:
    """The short name that commands and Python use if none is given."""
    return _read_me().get("name")


def set_me(name: str) -> str:
    """Remember who labels on this computer: 1 to 20 letters, digits and -. The files are shared, so initials are enough."""
    name = person_name(name)
    with files.writing():
        _write_me({"writer": _new_writer(), **_read_me(), "name": name})
    return name


def who(by: str | None) -> str:
    """The checked name, or that of this computer. Nothing is written without one."""
    if by is not None:
        return person_name(by)
    if known := me():
        return known
    raise LabelError(
        "Say who labels, with a short name such as your initials: by=... in Python, --by NAME in a command. To be asked"
        ' only once: vz.labels.set_me("NAME"), or: visualizair labels me NAME'
    )


def writer() -> str:
    """Names the files of this computer, so that two computers never write into the same one. Call it inside
    ``files.writing``."""
    known = _read_me()
    if "writer" in known:
        return known["writer"]
    made = _writers.setdefault(data_folder(), _new_writer())  # the same for this process if it cannot be kept
    with suppress(OSError):
        _write_me({**known, "writer": made})
    return made


_writers: dict[Path, str] = {}


def _new_writer() -> str:
    return secrets.token_hex(3)


def _write_me(content: dict[str, str]) -> None:
    make_private(data_folder())
    write_beside(_me_file(), content)
