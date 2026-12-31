"""The files of a label set, which are only ever appended to.

    <set>/labels.json                     what the set is called
    <set>/people/<person>.<writer>.jsonl  everything that one person has done on one computer, one JSON object per line

Two computers never write into the same file, so git, a cloud drive or a copy by hand bring sets together without a
conflict. Whatever comes of that is read by ``content.content_of``.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import patient
from ..disk import is_companion, lock_file, make_private
from ..plugins.folders import data_folder
from .model import Damaged, LabelError, Line, NotSaved, one_line, read_line, without_pauses

FORMAT, FORMAT_VERSION = "visualizair-labels", 1
ABOUT, PEOPLE = "labels.json", "people"
#: With this, git puts the lines of both sides one after the other instead of leaving marks of a conflict in the file.
GIT = (".gitattributes", "people/*.jsonl merge=union text eol=lf\n")
#: So long somebody waits until another program on this computer has written its labels.
_WAIT_S = 5.0
#: A name of a set is small. What is larger is something else.
_MAX_ABOUT = 1_000_000


# --- What the set is called -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class About:
    """``labels.json``. Without a file that can be read, everything is empty and ``problem`` says why."""

    id: str = ""
    title: str = ""
    note: str = ""
    anonymous: bool = False
    problem: str = ""


def is_set(folder: Path) -> bool:
    try:
        return os.path.isfile(folder / ABOUT) or any(_people_files(folder))
    except OSError:
        return False


def read_about(folder: Path) -> About:
    """Raises ``LabelError`` if a newer version has written the set, because then nobody here knows what its lines mean."""
    file = folder / ABOUT
    try:
        if file.stat().st_size > _MAX_ABOUT:
            raise ValueError("it is too large")
        found = json.loads(read_file(file, _MAX_ABOUT))
        if not isinstance(found, dict) or found.get("format") != FORMAT:
            raise ValueError("it is something else")
        version = found.get("version")
        if type(version) is not int:
            raise ValueError("it has no version")
    except (OSError, ValueError, RecursionError) as error:
        reason = getattr(error, "strerror", None) or str(error)
        return About(problem=f"{file} cannot be read ({reason}), so the set has the name of its folder.")
    if version > FORMAT_VERSION:
        raise LabelError(
            f"{folder} was written by a newer version of visualizAIR. Update it to use these labels."
        )
    texts = {
        name: one_line(found[name]) for name in ("id", "title", "note") if isinstance(found.get(name), str)
    }
    return About(**texts, anonymous=found.get("anonymous") is True)


def about_text(about: About) -> str:
    content: dict[str, Any] = {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "id": about.id,
        "title": about.title,
    }
    content["note"] = about.note
    if about.anonymous:
        content["anonymous"] = True
    return json.dumps(content, ensure_ascii=False, indent=2) + "\n"


# --- Reading ----------------------------------------------------------------------------------------------------

#: Size and times of the last change of each file, by name: what the version of a set is made of. Names that begin with "/"
#: are not in the folder for people. The second time also changes when somebody gets the right to read the file.
Facts = tuple[int, int, int]
Stats = dict[str, Facts]
#: Stands in ``Stats`` with the number of the error if nobody can look into the folder for people.
CLOSED = f"/{PEOPLE}"


def facts_of(found: os.stat_result) -> Facts:
    return found.st_size, found.st_mtime_ns, found.st_ctime_ns


def _people_files(folder: Path) -> Iterator[os.DirEntry[str]]:
    """Raises ``OSError`` if nobody can say which files there are. That must not look as if there were none."""
    try:
        with os.scandir(folder / PEOPLE) as entries:
            for entry in entries:
                # Hidden ones belong to programs that are still copying.
                name = entry.name
                if name.endswith(".jsonl") and not name.startswith(".") and not is_companion(name):
                    yield entry
    except FileNotFoundError:  # there is none yet
        return


def stats_of(folder: Path) -> Stats:
    """Cheap: opens no file."""
    found: Stats = {}
    try:
        for entry in _people_files(folder):
            try:
                found[entry.name] = facts_of(os.stat(entry.path))  # that of the entry can be old on Windows
            except FileNotFoundError:  # it has just been removed
                continue
            except OSError as error:  # whoever reads it finds out why, and names it
                found[entry.name] = (0, 0, error.errno or 0)
    except OSError as error:
        found[CLOSED] = (error.errno or 0, 0, 0)
    with suppress(OSError):
        found[f"/{ABOUT}"] = facts_of(os.stat(folder / ABOUT))
    return found


def problems_of_folder(folder: Path, stats: Stats) -> Iterator[str]:
    people = folder / PEOPLE
    if CLOSED in stats:
        yield (
            f"{people} cannot be read ({os.strerror(stats[CLOSED][0])}), so no labels are shown here. They are still there."
            " Give yourself the right to read this folder, and they come back."
        )
    if people.is_symlink():
        yield f"{people} is a link to another place, so nothing is written there."


def check_folder(folder: Path) -> None:
    """Raises ``NotSaved`` if nobody knows what new lines would be added to, or if they would land in another place."""
    people = folder / PEOPLE
    try:
        if people.is_symlink():
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))
        any(_people_files(folder))
    except OSError as error:
        raise _not_written(people, error) from error


def digest_of(parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8", "surrogatepass")).hexdigest()[:16]


@dataclass
class PersonFile:
    """What was read of one file. Usually only its end is new."""

    lines: list[Line] = field(default_factory=list)
    #: Numbers of the lines that nobody can read, from 1 on.
    damaged: list[int] = field(default_factory=list)
    #: Whether the last line is cut off: somebody was writing it, or the program was killed.
    is_cut: bool = False
    #: Bytes and lines up to the last line break, and a hash of them.
    _read: int = 0
    _count: int = 0
    _digest: Any = field(default_factory=hashlib.blake2b)
    #: What stands after it.
    _rest: bytes = b""

    def take(self, content: bytes) -> list[Line] | None:
        """The new lines, None if what was there before has changed too. Then the whole file has to be read anew."""
        if hashlib.blake2b(content[: self._read]).digest() != self._digest.digest():
            return None
        return self._append(content[self._read :])

    def append(self, content: bytes) -> list[Line]:
        """What this program itself has just added."""
        return self._append(self._rest + content)

    @without_pauses()
    def _append(self, new: bytes) -> list[Line]:
        whole, line_break, self._rest = new.rpartition(b"\n")
        found: list[Line] = []
        if line_break:
            for part in whole.split(b"\n"):
                self._count += 1
                if line := self._line(part, self._count == 1):
                    found.append(line)
                elif line is None:
                    self.damaged.append(self._count)
            ended = len(new) - len(self._rest)
            self._digest.update(new[:ended])
            self._read += ended
        last = self._line(self._rest, self._count == 0)
        self.is_cut = last is None
        if last:  # it is complete, only its line break is missing
            found.append(last)
        self.lines += found
        return found

    @staticmethod
    def _line(part: bytes, is_first: bool) -> Line | None | bool:
        """False for an empty line, None for a damaged one."""
        if is_first:
            part = part.removeprefix(b"\xef\xbb\xbf")
        part = part.strip()
        if not part:
            return False
        try:
            return read_line(part.decode())
        except (Damaged, UnicodeDecodeError):
            return None


def read_file(file: Path, size: int) -> bytes:
    """The content up to ``size``, which ``stats_of`` has given. What comes after it belongs to the next time. The times of
    the open file are no use: Windows gives others for it than for its name. Only of a real file: a pipe with such a name
    would never end."""

    def read() -> bytes:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | _AT_ONCE
        with open(os.open(file, flags), "rb") as stream:
            _check_file(os.fstat(stream.fileno()))
            return stream.read(size)

    return patient.patiently(read)


#: Opening a pipe would wait until somebody opens its other end.
_AT_ONCE = getattr(os, "O_NONBLOCK", 0)


def _check_file(facts: os.stat_result) -> None:
    if not stat.S_ISREG(facts.st_mode):
        raise OSError(errno.EINVAL, "it is no file")


def problems_of(files: Mapping[str, PersonFile]) -> Iterator[str]:
    for name, file in sorted(files.items()):
        if file.damaged:
            shown = ", ".join(f"{number:,}" for number in file.damaged[:5])
            more = f" and {len(file.damaged) - 5:,} more" if len(file.damaged) > 5 else ""
            what = "line" if len(file.damaged) == 1 else "lines"
            yield (
                f"{PEOPLE}/{name}, {what} {shown}{more}: damaged, so nobody can say what stood there. All other lines count."
            )
        if file.is_cut:
            yield (
                f"{PEOPLE}/{name}: the last line is cut off, because a program ended or a copy is not finished. All other"
                " lines count."
            )


def loss(name: str, number: int) -> str:
    """Nobody takes lines away: a correction is a new one. So this is a mistake, and the newer file may still be somewhere."""
    lines = "1 line that was" if number == 1 else f"{number:,} lines that were"
    return (
        f"{PEOPLE}/{name}: {lines} here before {'is' if number == 1 else 'are'} missing. Perhaps somebody, or the program that copies the folder, has"
        " put an older file in its place or removed it. Look for the newer one, for example in the versions that a cloud drive"
        f" or git keeps, and put it into {PEOPLE} under another name: lines that are there twice count once."
    )


# --- Writing ----------------------------------------------------------------------------------------------------


@contextmanager
def writing() -> Iterator[None]:
    """Only one program of this computer writes labels at a time."""
    try:
        make_private(data_folder())
        stream = open(data_folder() / "labels.lock", "ab")
    except OSError:  # nothing can be kept there, so nobody else can have the lock either
        yield
        return
    with stream:
        deadline = time.monotonic() + _WAIT_S
        while True:
            try:
                lock_file(stream.fileno())
                break
            except (BlockingIOError, PermissionError):
                if time.monotonic() >= deadline:
                    raise NotSaved(
                        "Another program is writing labels and does not come to an end. Nothing was written. Try again."
                    ) from None
                time.sleep(0.01)
            except OSError:  # some network disks know no locks
                break
        yield


def append(file: Path, lines: Sequence[str]) -> bytes:
    """Write all lines at once, and return only when they are on the disk. Returns what was added.

    Call it inside ``writing``. A line that a killed program has left unfinished stays, and gets a line break.
    """
    text = "".join(f"{line}\n" for line in lines).encode()
    is_new = not file.exists()
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | _AT_ONCE
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        opened = patient.patiently(lambda: os.open(file, flags, 0o666))
    except OSError as error:
        raise _not_written(file, error) from error
    try:
        facts = os.fstat(opened)
        try:
            _check_file(facts)
        except OSError as error:
            raise _not_written(file, error) from error
        size = facts.st_size
        last = b"\n"
        if size:
            os.lseek(opened, size - 1, os.SEEK_SET)
            last = os.read(opened, 1)
        if last != b"\n":
            text = b"\n" + text
        try:
            _write(opened, text)
            os.fsync(opened)
        except OSError as error:
            with suppress(OSError):  # a part of an action would look like a whole one
                os.ftruncate(opened, size)
            raise _not_written(file, error) from error
    finally:
        os.close(opened)
    if is_new:
        _keep_name(file.parent)
    return text


def _write(opened: int, text: bytes) -> None:
    """In one call, so that nobody else's lines get between them. A disk that is nearly full takes only a part."""
    rest = memoryview(text)
    while rest:
        rest = rest[os.write(opened, rest) :]


def _keep_name(folder: Path) -> None:
    """A new file is safe only when its folder is on the disk too. Windows has no way to ask for that, and needs none."""
    if os.name == "nt":
        return
    with suppress(OSError):
        opened = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(opened)
        finally:
            os.close(opened)


def _not_written(file: Path, error: OSError) -> NotSaved:
    if error.errno == errno.ELOOP:
        reason = "it is a link to another place, and visualizAIR has not made it"
    elif error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        reason = "the disk is full"
    else:
        reason = error.strerror or str(error)
    return NotSaved(f"The labels were not saved, because {file} could not be written: {reason}.")
