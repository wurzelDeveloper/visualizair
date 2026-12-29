"""The files of an import: folders are looked into, zip files are unpacked, everything becomes a ``Document``."""

from __future__ import annotations

import stat
import zipfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path, PurePosixPath
from zlib import error as zlib_error

from .model import AeroError, Document
from .store import suffix_of

#: Far above any national file (the largest seen has 75 MB), far below what fills a disk.
MAX_FILE_BYTES = 1 << 30
MAX_ZIP_BYTES = 2 << 30
MAX_FILES = 2000
#: How many times larger than in the archive a file may be. The largest seen in AIXM is 40; only files above
#: ``_SMALL_BYTES`` are looked at, because a small one does no harm.
MAX_RATIO = 200
_SMALL_BYTES = 100 << 20
_COPY_BYTES = 1 << 20


def collect(
    paths: Sequence[str | Path], unpack_to: Path, check: Callable[[], None] = lambda: None
) -> tuple[list[Document], list[str]]:
    """The documents, and notes on what was left out. Zip files are unpacked into ``unpack_to``."""
    documents, notes = [], []
    for path in _files(paths):
        if zipfile.is_zipfile(path):
            found, left = _unpacked(path, unpack_to, check)
            documents += found
            notes += left
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            raise AeroError(
                f"{path.name} is larger than {MAX_FILE_BYTES >> 30} GB. That is not a file of one country."
            )
        documents.append(Document(path, _readable(path.name)))
    if not documents:
        raise AeroError("There are no files to read. Choose files, a folder or a zip file.")
    return documents, notes


def _files(paths: Sequence[str | Path]) -> Iterable[Path]:
    if isinstance(paths, str | Path):
        paths = [paths]
    found: dict[Path, None] = {}
    for given in paths:
        path = Path(given).expanduser()
        if path.is_dir():
            inside = (
                file for file in sorted(path.iterdir()) if file.is_file() and not file.name.startswith(".")
            )
            found |= dict.fromkeys(inside)
        elif path.is_file():
            found[path] = None
        else:
            raise AeroError(f"{path.name} does not exist.")
    if len(found) > MAX_FILES:
        raise AeroError(
            f"These are {len(found):,} files, more than {MAX_FILES:,}. Choose only the aeronautical ones."
        )
    return found


def _unpacked(archive: Path, folder: Path, check: Callable[[], None]) -> tuple[list[Document], list[str]]:
    documents, notes, total = [], [], 0
    try:
        with zipfile.ZipFile(archive) as opened:
            members = [member for member in opened.infolist() if not member.is_dir()]
            if len(members) > MAX_FILES:
                raise AeroError(f"{archive.name} holds {len(members):,} files, more than {MAX_FILES:,}.")
            for number, member in enumerate(members):
                _check_name(archive, member)
                name = PurePosixPath(member.filename.replace("\\", "/"))
                if not name.name or name.name.startswith(".") or name.parts[0] == "__MACOSX":
                    continue
                if name.suffix.lower() == ".zip":
                    notes.append(
                        f"{archive.name} holds another zip file, {name}. Unpack it yourself to add it."
                    )
                    continue
                # The name inside the archive is never used for a file here.
                target = folder / f"{archive.stem[:40]}-{number}{suffix_of(name)}"
                total += _copy(opened, member, target, MAX_ZIP_BYTES - total, check)
                documents.append(Document(target, _readable(f"{archive.name}/{name}")))
    except (zipfile.BadZipFile, zlib_error, EOFError, NotImplementedError) as error:
        raise AeroError(
            f"{archive.name} is damaged or not a usual zip file ({error}). Download it again."
        ) from error
    except RuntimeError as error:  # what zipfile raises for a password
        raise AeroError(f"{archive.name} cannot be unpacked: {error}") from error
    return documents, notes


def _readable(name: str) -> str:
    """Names of files can hold bytes that are no text."""
    return name.encode("utf-8", "replace").decode()


def _check_name(archive: Path, member: zipfile.ZipInfo) -> None:
    name = member.filename.replace("\\", "/")
    outside = name.startswith("/") or ".." in name.split("/") or name[1:2] == ":"
    if outside or stat.S_ISLNK(member.external_attr >> 16):
        raise AeroError(
            f"{archive.name} contains {member.filename!r}, which points outside of the archive. Nothing was unpacked:"
            " a proper file has no such entry."
        )


def _copy(
    archive: zipfile.ZipFile, member: zipfile.ZipInfo, target: Path, room: int, check: Callable[[], None]
) -> int:
    """Counts what really comes out, because the size that the archive claims can be wrong."""
    size = 0
    room = min(room, MAX_FILE_BYTES, max(_SMALL_BYTES, member.compress_size * MAX_RATIO))
    with archive.open(member) as source, target.open("wb") as unpacked:
        while piece := source.read(_COPY_BYTES):
            check()
            size += len(piece)
            if size > room:
                raise AeroError(
                    f"{Path(archive.filename or '').name}: the unpacked files are too large for aeronautical data."
                )
            unpacked.write(piece)
    return size
