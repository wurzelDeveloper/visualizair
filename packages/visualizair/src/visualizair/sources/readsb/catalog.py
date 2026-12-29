"""Find out what the given files are and list every trace file in them, without reading the traces."""

from __future__ import annotations

import glob
import os
import re
import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from visualizair.disk import walk
from visualizair.sources.base import ReaderError
from visualizair.sources.readsb.archives import BLOCK, ArchiveError, TarArchive, group_parts, is_tar_header

_TRACE_NAME = re.compile(r"trace_full_(~?[0-9a-f]{6})\.json(?:\.gz)?", re.IGNORECASE)
_TRACE_START = re.compile(rb'\s*\{.*?"icao"\s*:\s*"(~?[0-9a-fA-F]{6})"', re.DOTALL)
_ARCHIVE_FOLDERS = re.compile(r"(?:^|/)(?:traces|heatmap|acas)/")
_ABOUT_NAME = re.compile(r"(?:^|/)(?:README|LICEN[SC]E)[^/]*$", re.IGNORECASE)
_MAX_ABOUT_BYTES = 64 * 1024
_ADSB_LOL = re.compile(r"adsb\.?lol", re.IGNORECASE)
_SNIFF_BYTES = 4096


@dataclass(frozen=True, slots=True)
class Member:
    """One trace file: a range of bytes in an archive, or a file of its own (``archive`` is None)."""

    name: str
    size: int
    archive: int | None = None
    offset: int = 0


@dataclass
class Source:
    """One archive, one folder, or one single file as the user sees it."""

    path: Path
    kind: str  # "tar", "folder" or "file"
    members: list[tuple[str, Member]] = field(default_factory=list)  # (address, member)
    from_adsb_lol: bool = False


@dataclass
class Catalog:
    """Everything found in the inputs."""

    archives: list[TarArchive] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)

    def tracks(self) -> dict[str, list[Member]]:
        """The files of each address, in the order of the first input so that disks are read in sequence."""
        found: dict[str, list[Member]] = {}
        for source in self.sources:
            for address, member in source.members:
                found.setdefault(address, []).append(member)
        return found

    def files(self) -> list[Path]:
        """What was read, in a form that can be read again. An extracted archive is its folder, not 83,000 files."""
        parts = [path for archive in self.archives for path in archive.parts]
        return parts + [source.path for source in self.sources if source.kind != "tar"]

    def read(self, member: Member) -> bytes:
        if member.archive is not None:
            return self.archives[member.archive].read(member.offset, member.size)
        with open(member.name, "rb") as file:
            return file.read(member.size)

    def close(self) -> None:
        for archive in self.archives:
            archive.close()


def build_catalog(inputs: Sequence[Path]) -> Catalog | None:
    """List all trace files, or return None if the inputs are something else."""
    catalog = Catalog()
    paths = _expand(inputs)
    unknown = _add_files(catalog, [path for path in paths if path.is_file()])
    given = {os.path.realpath(path) for path in paths}
    for folder in (path for path in paths if path.is_dir()):
        _add_folder(catalog, folder, given)
    if not catalog.sources:
        return None
    for path in paths:
        if not path.exists():
            raise ReaderError(f"{path} does not exist.")
    for path in unknown:
        if not _ABOUT_NAME.search(path.name):  # a pattern such as "folder/*" also finds the README
            raise ReaderError(
                f"{path} is no readsb trace file or archive, but other inputs are. Import it separately."
            )
    return catalog


def _expand(inputs: Iterable[Path]) -> list[Path]:
    """Each file or folder once. A name that does not exist but has wildcards is a pattern."""
    paths: list[Path] = []
    for item in map(Path, inputs):
        matches = [] if item.exists() else sorted(glob.glob(str(item)))
        paths += map(Path, matches) if matches else [item]
    return list({os.path.realpath(path): path for path in paths}.values())


def _add_files(catalog: Catalog, files: list[Path]) -> list[Path]:
    """Add archives and single trace files; return the files that are neither."""
    split, others = group_parts(files)
    unknown = [path for parts in split if not _add_archive(catalog, parts) for path in parts]
    for path in others:
        if address := _sniff_trace(path):
            member = Member(str(path), path.stat().st_size)
            catalog.sources.append(Source(path, "file", [(address, member)]))
        elif not (_is_plain_tar(path) and _add_archive(catalog, [path])):
            unknown.append(path)
    return unknown


def _is_plain_tar(path: Path) -> bool:
    """Look at the content; the name only decides whether a file without content was meant to be an archive."""
    with path.open("rb") as file:
        head = file.read(BLOCK)
    if head[:2] == b"\x1f\x8b" and is_tar_header(_unpacked_start(path)):
        raise ArchiveError(
            f"{path}: a compressed tar cannot be read in place. Decompress it first, for example with gunzip or 7-Zip."
        )
    if path.suffix == ".tar" and not head.strip(b"\0"):
        raise ArchiveError(f"{path}: this archive is empty. Download it again.")
    return is_tar_header(head)


def _sniff_trace(path: Path) -> str | None:
    """The address, if the file starts like a trace file."""
    match = _TRACE_START.match(_unpacked_start(path))
    return match[1].decode().lower() if match else None


def _unpacked_start(path: Path) -> bytes:
    with path.open("rb") as file:
        raw = file.read(_SNIFF_BYTES)
    if raw[:2] != b"\x1f\x8b":
        return raw
    try:
        return zlib.decompressobj(wbits=31).decompress(raw, _SNIFF_BYTES)
    except zlib.error:
        return b""


def _add_archive(catalog: Catalog, parts: list[Path]) -> bool:
    """Walk all headers, so that a missing or truncated part is noticed now and not after half of the import.

    Returns False for a tar that has nothing to do with readsb.
    """
    archive = TarArchive(parts)
    number = len(catalog.archives)
    source = Source(parts[0], "tar", from_adsb_lol=bool(_ADSB_LOL.search(parts[0].name)))
    is_readsb = False
    try:
        for entry in archive.entries():
            if match := _TRACE_NAME.fullmatch(entry.name.rpartition("/")[2]):
                member = Member(entry.name, entry.size, number, entry.offset)
                source.members.append((match[1].lower(), member))
            elif _ABOUT_NAME.search(entry.name) and entry.size <= _MAX_ABOUT_BYTES:
                about = archive.read(entry.offset, entry.size).decode("utf-8", "replace")
                source.from_adsb_lol |= bool(_ADSB_LOL.search(about))
            else:
                is_readsb |= bool(_ARCHIVE_FOLDERS.search(entry.name))
    except ArchiveError:
        if source.members or is_readsb or source.from_adsb_lol:
            raise
        return False
    finally:
        archive.close()
    if not source.members:
        if is_readsb or source.from_adsb_lol:
            raise ArchiveError(
                f"{parts[0]}: this archive has no trace files (traces/xx/trace_full_*.json), so there is nothing to "
                "import. Some published days are empty; try the 'staging' release of the same day."
            )
        return False
    catalog.archives.append(archive)
    catalog.sources.append(source)
    return True


def _add_folder(catalog: Catalog, folder: Path, given: set[str]) -> None:
    """An extracted archive, or a folder with archives or single files.

    Files of other kinds are ignored, and so are files that the user also passed one by one (``given``).
    """
    source = Source(folder, "folder")
    top_level = []
    for directory, names in walk(folder):
        for name in names:
            path = directory / name
            if match := _TRACE_NAME.fullmatch(name):
                source.members.append((match[1].lower(), Member(str(path), path.stat().st_size)))
            elif _ABOUT_NAME.search(name) and path.stat().st_size <= _MAX_ABOUT_BYTES:
                source.from_adsb_lol |= bool(_ADSB_LOL.search(path.read_text("utf-8", "replace")))
            elif directory == folder and path.is_file() and not name.startswith("trace_recent_"):
                # A "recent" file repeats the end of the "full" file of the same aircraft.
                top_level.append(path)
    if source.members:
        catalog.sources.append(source)
    _add_files(catalog, [path for path in top_level if os.path.realpath(path) not in given])
