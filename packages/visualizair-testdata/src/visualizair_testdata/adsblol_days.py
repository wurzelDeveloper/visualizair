"""A real day of adsb.lol: found on GitHub, downloaded, and imported with the reader of the engine."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import visualizair as vz
from visualizair import patient
from visualizair.ingest.run import check_target
from visualizair.sources.readsb import ADSB_LOL_LICENCE

from .download import DownloadError, NotThere, Progress, RemoteFile, alone, ask, fetch, no_sense

FIRST_DAY = dt.date(2023, 2, 16)
_TAG = re.compile(r"v\d{4}\.\d\d\.\d\d-planes-readsb-(prod|staging|test)-(\d)")
_ARCHIVE = re.compile(r"[\w.-]+\.tar(\.[a-z]{2})?")
#: The better kinds of releases first. Those with only MLAT positions are no whole days.
_KINDS = ("prod", "staging", "test")
_CANDIDATES = 3
#: What stays in the folder of the download. An archive that is complete is used without asking GitHub again, and one that
#: is not can be continued even if GitHub answers no more questions for an hour.
_NOTES = "download.json"


@dataclass(frozen=True)
class Day:
    """One release: the traffic of the whole world on one UTC day."""

    date: str
    tag: str
    files: tuple[RemoteFile, ...]

    @property
    def size(self) -> int:
        return sum(file.size for file in self.files)


def adsblol(
    date: dt.date | str,
    out: str | os.PathLike | None = None,
    *,
    area: Sequence[float] | None = None,
    download_to: str | os.PathLike | None = None,
    keep: bool = False,
    overwrite: bool = False,
    progress: Progress | None = None,
    announce: Callable[[str], None] | None = None,
) -> vz.Dataset:
    """Download a day of adsb.lol and import it into the new folder ``out`` (default: ``adsblol-DATE``).

    ``area`` is (west, south, east, north) in degrees; without it the whole world is imported. The archive is downloaded
    into a folder beside ``out``, or in ``download_to``, and deleted after the import unless ``keep``. After a
    broken download the same call continues it. ``announce`` gets a few sentences before the download begins.
    """
    report = progress or (lambda fraction, text: None)
    say = announce or (lambda text: None)
    day = _date(date)
    box = _area(area)
    target = Path(out or f"adsblol-{day}").expanduser().resolve()
    folder = download_folder(day, target, download_to)
    check_target(target, [folder], overwrite)
    with alone(folder):
        found = _current(day, folder, say)
        _check_disk(found, folder)
        say(_announcement(found, folder, box))
        (folder / _NOTES).write_text(json.dumps(asdict(found), indent=2), encoding="utf-8")
        parts, before = [], 0
        for file in found.files:
            share, start = file.size / found.size, before / found.size

            def part_of(fraction: float, text: str, start: float = start, share: float = share) -> None:
                report(0.8 * (start + share * fraction), text)

            parts.append(fetch(file, folder, part_of))
            before += file.size
        try:
            dataset = vz.import_tracks(
                parts,
                target,
                overwrite=overwrite,
                area=box,
                progress=lambda fraction, text: report(0.8 + 0.2 * fraction, text),
            )
        except vz.ReaderError:
            # Perhaps a part of the archive was not published yet. The next run asks GitHub again.
            patient.unlink(folder / _NOTES)
            raise
        if not keep:
            _tidy(folder, found)
    return dataset


def download_folder(day: dt.date | str, out: Path, download_to: str | os.PathLike | None = None) -> Path:
    """It depends only on the date, so that a second area of the same day finds an archive that was kept."""
    parent = Path(download_to).expanduser().resolve() if download_to else out.parent
    return parent / f"adsblol-{day}-download"


def find_day(day: dt.date) -> Day:
    """Look for the release with this day."""
    if day < FIRST_DAY:
        raise DownloadError(f"The recordings of adsb.lol begin on {FIRST_DAY}.")
    if day >= dt.datetime.now(dt.UTC).date():
        raise DownloadError(
            f"{day} is not over yet. adsb.lol publishes a day early on the next morning (UTC)."
        )
    releases = []
    for year in _years(day):
        repository = f"https://api.github.com/repos/adsblol/globe_history_{year}"
        try:
            tags = ask(f"{repository}/git/matching-refs/tags/v{day:%Y.%m.%d}-")
        except NotThere:  # no such year
            continue
        with no_sense():
            names = [tag["ref"].removeprefix("refs/tags/") for tag in tags]
        fitting = sorted(filter(_TAG.fullmatch, names), key=_rank)[:_CANDIDATES]
        for name in fitting:
            try:
                release = ask(f"{repository}/releases/tags/{name}")
            except NotThere:  # a tag without files
                continue
            with no_sense():
                files = [_file(asset) for asset in release["assets"] if _ARCHIVE.fullmatch(asset["name"])]
            files = [file for file in files if file.size > 0]
            if files:
                releases.append(Day(str(day), name, tuple(sorted(files, key=lambda file: file.name))))
        if releases:
            break
    if not releases:
        raise DownloadError(
            f"adsb.lol has published no recording of {day}. Some days are missing; try the day before or after it."
        )
    # Now and then a release is nearly empty, and another one of the same day is not.
    largest = max(release.size for release in releases)
    return next(release for release in releases if release.size > largest / 2)


def _years(day: dt.date) -> list[int]:
    """A year has its own repository, but the days around New Year are not always in the right one."""
    if (day.month, day.day) == (1, 1):
        return [day.year, day.year - 1]
    return [day.year, day.year + 1] if (day.month, day.day) == (12, 31) else [day.year]


def _rank(tag: str) -> tuple[int, str]:
    match = _TAG.fullmatch(tag)
    assert match
    return _KINDS.index(match[1]), match[2]


def _file(asset: dict) -> RemoteFile:
    """The name on this computer says where the file is from. Then the import knows the licence, even if no README is in it."""
    kind, _, digest = (asset.get("digest") or "").partition(":")
    return RemoteFile(
        f"adsblol-{asset['name']}",
        asset["browser_download_url"],
        int(asset["size"]),
        digest if kind == "sha256" else None,
    )


def _date(value: dt.date | str) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise vz.ReaderError(f"{value!r} is no date. Write it like 2023-07-23.") from None


def _area(area: Sequence[float] | None) -> vz.Area | None:
    if area is None or isinstance(area, vz.Area):
        return area
    try:
        west, south, east, north = area
        return vz.Area(west=west, south=south, east=east, north=north)
    except (TypeError, ValueError):
        raise vz.ReaderError(
            "The area needs four numbers in degrees: west, south, east, north, such as 9.3,53.2,10.7,54.0"
        ) from None


def _current(day: dt.date, folder: Path, say: Callable[[str], None]) -> Day:
    """The files to download. What an earlier run has left of other ones is removed: GitHub can have replaced them."""
    known = _known(folder)
    if known and _missing(known, folder) == 0:
        return known
    try:
        found = find_day(day)
    except DownloadError:
        if known:
            return known
        raise
    if known and (old := set(known.files) - set(found.files)):
        for file in old:
            for name in (file.name, f"{file.name}.part"):
                patient.unlink(folder / name)
        say(
            "The files of this day on GitHub are others than at the last try. They are downloaded from the beginning."
        )
    return found


def _known(folder: Path) -> Day | None:
    """What an earlier run has found out."""
    try:
        notes = json.loads((folder / _NOTES).read_bytes())
        return Day(notes["date"], notes["tag"], tuple(RemoteFile(**file) for file in notes["files"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _missing(day: Day, folder: Path) -> int:
    """Bytes that are not downloaded yet."""
    have = 0
    for file in day.files:
        for path in (folder / file.name, folder / f"{file.name}.part"):
            if path.exists():
                have += min(path.stat().st_size, file.size)
                break
    return day.size - have


def _free(folder: Path) -> int:
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free


def _check_disk(day: Day, folder: Path) -> None:
    missing, free = _missing(day, folder), _free(folder)
    if missing > free:
        raise DownloadError(
            f"The archive of {day.date} needs {missing / 1e9:.1f} GB more, but the disk with {folder.parent} has only "
            f"{free / 1e9:.1f} GB free. Make room or choose another disk with --download-to."
        )


def _announcement(day: Day, folder: Path, area: vz.Area | None) -> str:
    missing = _missing(day, folder)
    size = f"{day.size / 1e9:.1f} GB"
    if missing == 0:
        size += ", already downloaded"
    elif missing < day.size:
        size += f", {missing / 1e9:.1f} GB still to download"
    lines = [
        f"adsb.lol, {day.date} (UTC), the whole world: {size}",
        f"Free on the disk: {_free(folder) / 1e9:.0f} GB. Archive: {folder}",
        f"Licence: {ADSB_LOL_LICENCE.name}. You may pass the data on if you name the source and keep the licence.",
        f"  {ADSB_LOL_LICENCE.attribution}",
    ]
    if area is None:
        lines.append(
            "Without --area the whole world is imported. That takes long, needs several times the room of the archive, and is slow on the map."
        )
    return "\n".join(lines)


def _tidy(folder: Path, day: Day) -> None:
    """Delete what this download wrote."""
    for name in (*(file.name for file in day.files), _NOTES):
        patient.unlink(folder / name)
