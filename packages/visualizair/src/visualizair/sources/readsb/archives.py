"""Tar archives as they are published: whole or cut into parts, read by offset and never extracted.

Python's ``tarfile`` is not used because it ends silently when a part is missing, and because the 83,000 headers of
one worldwide day should be listed in well under a second.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import accumulate, islice, product
from pathlib import Path
from string import ascii_lowercase, digits
from typing import BinaryIO

from visualizair.sources.base import ReaderError

BLOCK = 512
_REGULAR_FILE = (b"0", b"\0")
_LONG_NAME, _PAX_HEADER = b"L", b"x"
_MAX_NAME_BYTES = 64 * 1024
# What `split` appends: .aa, .ab, ... or with -d .00, .01, ...
_PART_NAME = re.compile(r"(?P<stem>.+)\.(?P<suffix>[a-z]{2,3}|[0-9]{2,3})")
_COMPRESSION_SUFFIXES = {"gz", "xz", "bz", "bz2", "lz", "zst"}

_LAST_PART_MISSING = (
    "Its last part is missing or was not downloaded completely. Pass all parts (.aa, .ab, ...), "
    "for example the folder that contains them."
)


class ArchiveError(ReaderError):
    """The bytes are not a complete tar archive."""


@dataclass(frozen=True, slots=True)
class Entry:
    """A regular file inside an archive."""

    name: str
    offset: int
    size: int


@dataclass
class TarArchive:
    """One archive, read as one address space even if it was cut into parts.

    Files are opened at the first read, so that an archive can be sent to a worker process.
    """

    parts: list[Path]
    _ends: list[int] = field(init=False, repr=False)
    _files: list[BinaryIO] = field(init=False, repr=False, default_factory=list)

    def __post_init__(self) -> None:
        self._ends = list(accumulate(path.stat().st_size for path in self.parts))

    def __getstate__(self) -> dict:
        return {**self.__dict__, "_files": []}

    @property
    def size(self) -> int:
        return self._ends[-1]

    def close(self) -> None:
        for file in self._files:
            file.close()
        self._files = []

    def read(self, offset: int, size: int) -> bytes:
        """The bytes at ``offset``; fewer than ``size`` only at the end of the archive."""
        if not self._files:
            self._files = [path.open("rb") for path in self.parts]
        pieces = []
        start = 0
        for file, end in zip(self._files, self._ends, strict=True):
            if size > 0 and start <= offset < end:
                file.seek(offset - start)
                piece = file.read(min(size, end - offset))
                pieces.append(piece)
                offset += len(piece)
                size -= len(piece)
            start = end
        return b"".join(pieces)

    def entries(self) -> Iterator[Entry]:
        """Walk all headers. Raises ArchiveError unless the archive is complete up to its end marker."""
        offset = 0
        long_name = None
        while offset + BLOCK <= self.size:
            header = self.read(offset, BLOCK)
            if header == bytes(BLOCK):
                return
            if not is_tar_header(header):
                raise ArchiveError(
                    f"{self._part_at(offset)}: no tar header where one is expected. The part before it is incomplete "
                    "or the parts do not belong together. Download the archive again."
                )
            name, kind, size = _parse_header(header)
            data = offset + BLOCK
            if data + size > self.size:
                raise ArchiveError(f"{self.parts[-1]}: the archive ends inside {name}. {_LAST_PART_MISSING}")
            if kind in (_LONG_NAME, _PAX_HEADER):
                long_name = _long_name(kind, self.read(data, min(size, _MAX_NAME_BYTES))) or long_name
            else:
                if kind in _REGULAR_FILE:
                    yield Entry(long_name or name, data, size)
                long_name = None
            offset = data + -(-size // BLOCK) * BLOCK
        raise ArchiveError(f"{self.parts[-1]}: the archive has no end marker. {_LAST_PART_MISSING}")

    def _part_at(self, offset: int) -> Path:
        return next(part for part, end in zip(self.parts, self._ends, strict=True) if offset < end)


def is_tar_header(block: bytes) -> bool:
    if len(block) < BLOCK or block[257:262] != b"ustar":
        return False
    try:
        # The checksum is computed as if its own eight bytes were spaces.
        return sum(block[:148]) + 8 * ord(" ") + sum(block[156:BLOCK]) == _number(block[148:156])
    except ValueError:
        return False


def _number(raw: bytes) -> int:
    """A number of a header, never negative: a negative size would send ``entries`` back to where it came from."""
    if raw[0] == 0x80:  # GNU: binary, for sizes that do not fit the octal digits
        return int.from_bytes(raw[1:], "big")
    digits = raw.strip(b"\0 ")
    if not re.fullmatch(rb"[0-7]*", digits):
        raise ValueError(f"{raw!r} is not an octal number")
    return int(digits or b"0", 8)


def _parse_header(header: bytes) -> tuple[str, bytes, int]:
    name = _text(header[:100])
    if header[257:263] == b"ustar\0" and header[345] != 0:  # POSIX prefix; GNU keeps other things there
        name = f"{_text(header[345:500])}/{name}"
    try:
        return name, header[156:157], _number(header[124:136])
    except ValueError:
        raise ArchiveError(f"The tar header of {name} is damaged. Download the archive again.") from None


def _text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace")


def _long_name(kind: bytes, data: bytes) -> str | None:
    if kind == _LONG_NAME:
        return _text(data)
    path = re.search(rb"(?:^|\n)\d+ path=([^\n]*)\n", data)
    return _text(path[1]) if path else None


def group_parts(files: list[Path]) -> tuple[list[list[Path]], list[Path]]:
    """Find the parts of split archives by their names. Returns the groups in order, and all other files."""
    groups: dict[tuple[str, bool, int], dict[str, Path]] = {}
    others = []
    for path in files:
        match = _PART_NAME.fullmatch(path.name)
        if match and match["suffix"] not in _COMPRESSION_SUFFIXES:
            suffix = match["suffix"]
            key = (str(path.with_name(match["stem"])), suffix.isdigit(), len(suffix))
            groups.setdefault(key, {})[suffix] = path
        else:
            others.append(path)

    archives = []
    for (stem, numeric, width), parts in groups.items():
        alphabet = digits if numeric else ascii_lowercase
        expected = ["".join(letters) for letters in islice(product(alphabet, repeat=width), len(parts))]
        if expected[0] not in parts and not (stem.endswith(".tar") and width == 2):
            others += parts.values()  # an ordinary file such as "flights.csv"
            continue
        ordered = [parts[suffix] for suffix in sorted(parts)]
        if expected[0] in parts and not starts_as_tar(ordered[0]):
            others += ordered
            continue
        _check_parts(stem, sorted(parts), expected, ordered)
        archives.append(ordered)
    return archives, others


def starts_as_tar(path: Path) -> bool:
    with path.open("rb") as file:
        return is_tar_header(file.read(BLOCK))


def _check_parts(stem: str, found: list[str], expected: list[str], paths: list[Path]) -> None:
    if found != expected:
        missing = [suffix for suffix in expected if suffix not in found]
        raise ArchiveError(
            f"{stem}: part {', '.join(missing)} is missing (found {', '.join(found)}). Download it and pass all parts."
        )
    sizes = [path.stat().st_size for path in paths]
    for path, size in zip(paths[1:], sizes[1:], strict=True):
        # `split` makes all parts equally long except the last one, which is not longer.
        if size > sizes[0] or (size < sizes[0] and path != paths[-1]):
            shorter = path if size < sizes[0] else paths[0]
            raise ArchiveError(f"{shorter}: this part is shorter than the others. Download it again.")
