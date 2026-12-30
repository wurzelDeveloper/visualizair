"""Where the half hours lie in the archive of a day, found without downloading it.

The archive is a plain tar, cut into parts: a header of 512 bytes before each file and no list of contents. Its folders
come in any order. ``traces`` has some 80,000 small files, too many to go from one to the next over the network, so its
end is found by halving. In ``heatmap`` there are 48 large ones, one per half hour of the day (UTC).
"""

from __future__ import annotations

import re
import tarfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from visualizair import DownloadError

from .releases import GITHUB, Day

_BLOCK = tarfile.BLOCKSIZE
#: Holds the header of the next file nearly always, as long as the files are small.
_WINDOW = 64 << 10
#: Where a window holds none, it lies in a large file. Those in ``traces`` are smaller than this.
_WIDE_WINDOW = 512 << 10
#: A half hour has 4 to 30 MB. More than this is something else.
_MAX_HALF_HOUR = 300 << 20
_HALF_HOUR = re.compile(r"heatmap/([0-3]\d|4[0-7])\.bin\.ttf")


@dataclass(frozen=True)
class Member:
    """A file in the archive. ``first`` is the byte at which its content begins, ``size`` its length."""

    name: str
    first: int
    size: int

    @property
    def header(self) -> int:
        return self.first - _BLOCK

    @property
    def next(self) -> int:
        """The header behind it."""
        return self.first + (self.size + _BLOCK - 1) // _BLOCK * _BLOCK

    @property
    def folder(self) -> str:
        return self.name.partition("/")[0]


@dataclass(frozen=True)
class HalfHours:
    """What the archive has. A half hour is missing there now and then."""

    #: Number of the half hour, 0 to 47, and where it is.
    members: dict[int, Member]
    #: False: the archive stops in the middle. GitHub gets its parts one after the other.
    complete: bool


def find_half_hours(day: Day, tell: Callable[[int], None]) -> HalfHours:
    """Some 50 small requests. ``tell`` gets their number."""
    archive = _Archive(day, tell)
    found: dict[int, Member] = {}
    place, jumped = 0, False
    while (member := archive.member(place)) is not None:
        if found and member.folder != "heatmap":
            return HalfHours(found, True)  # a folder is in one piece
        if member.folder == "traces" and not jumped:
            place, jumped = archive.behind_traces(member), True
            continue
        if match := _HALF_HOUR.fullmatch(member.name):
            if member.size > _MAX_HALF_HOUR:
                raise DownloadError(
                    f"The half hours of {day.date} at adsb.lol have a size that makes no sense. Try another day.",
                    "date",
                )
            if 0 < member.size <= day.size - member.first:
                found[int(match[1])] = member
        place = member.next
    return HalfHours(found, archive.ended)


class _Archive:
    """The parts of an archive as one, read over the network."""

    def __init__(self, day: Day, tell: Callable[[int], None]):
        self._day, self._tell = day, tell
        self._requests = 0
        self._begin, self._data = 0, b""
        #: Whether its end was seen.
        self.ended = False

    def member(self, place: int, window: int = _BLOCK) -> Member | None:
        """The file whose header is at ``place``. None behind the last one."""
        block = self._read(place, _BLOCK, window)
        if len(block) < _BLOCK:
            return None
        if not block.strip(b"\0"):
            self.ended = True
            return None
        if (member := _member(block, place)) is None:
            raise DownloadError(
                f"The archive of {self._day.date} at adsb.lol is not built as expected, so its half hours cannot be found."
                " Take the whole day (adsblol-day), or another day."
            )
        return member

    def behind_traces(self, trace: Member) -> int:
        """The first header that does not belong to ``traces`` any more. ``trace`` is one that does."""
        last, end = trace, self._day.size
        while True:
            # Somewhere from ``last`` to ``border`` is the last trace, unless a large one was taken for a half hour.
            border = end
            while border - last.next > _WINDOW:
                middle = (last.next + border) // 2 // _BLOCK * _BLOCK
                seen = self._first_member(middle)
                if seen is not None and seen.folder == "traces":
                    last = seen
                else:
                    border = middle
                    if seen is not None:
                        end = middle
            while True:
                after = self.member(last.next, _WINDOW)
                if after is None or after.folder != "traces":
                    return last.next
                last = after
                if last.header > border:
                    break  # so it was a large trace

    def _first_member(self, place: int) -> Member | None:
        """The first file whose header is at ``place`` or not far behind it."""
        for window in (_WINDOW, _WIDE_WINDOW):
            data = self._read(place, window, window)
            for offset in range(0, len(data) - _BLOCK + 1, _BLOCK):
                if (member := _member(data[offset : offset + _BLOCK], place + offset)) is not None:
                    return member
        return None

    def _read(self, first: int, length: int, window: int) -> bytes:
        """``length`` bytes, or fewer at the end. ``window``: so many are fetched, for the next questions."""
        inside = first - self._begin
        if not 0 <= inside <= inside + length <= len(self._data):
            self._begin, inside = first, 0
            self._data = b"".join(self._pieces(first, max(length, window)))
        return self._data[inside : inside + length]

    def _pieces(self, first: int, length: int) -> Iterator[bytes]:
        for file, begin, size in pieces(self._day, first, length):
            self._requests += 1
            self._tell(self._requests)
            yield GITHUB.read(file.url, begin, size)


def pieces(day: Day, first: int, length: int) -> Iterator[tuple]:
    """Where these bytes of the archive are: file, first byte in it, and how many. Two or more if it is cut there."""
    begin = 0
    for file in day.files:
        start, stop = max(first, begin), min(first + length, begin + file.size)
        if start < stop:
            yield file, start - begin, stop - start
        begin += file.size


def _member(block: bytes, place: int) -> Member | None:
    """None if this is no header. It has a sum over itself, so other data is not taken for one."""
    try:
        info = tarfile.TarInfo.frombuf(block, "utf-8", "surrogateescape")
    except tarfile.HeaderError:
        return None
    if info.size < 0:
        return None
    return Member(info.name.removeprefix("./"), place + _BLOCK, info.size)
