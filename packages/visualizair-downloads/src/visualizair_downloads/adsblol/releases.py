"""Which files adsb.lol has published for a day. They are releases on GitHub, a repository per year."""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from visualizair import DownloadError, patient

from ..transport import NotThere, RemoteFile, Transport, no_sense
from .about import HOSTS, check_day

_TAG = re.compile(r"v\d{4}\.\d\d\.\d\d-planes-readsb-(prod|staging|test)-(\d)")
_ARCHIVE = re.compile(r"[\w.-]+\.tar(\.[a-z]{2})?")
#: The better kinds of releases first. Those with only MLAT positions are no whole days.
_KINDS = ("prod", "staging", "test")
_CANDIDATES = 3
#: A note for the user.
REPLACED = (
    "The files of {day} on GitHub were others than at the first try. They were downloaded from the beginning."
)


def _limit(status: int, headers: Mapping[str, str]) -> str | None:
    if status not in (403, 429) or headers.get("X-RateLimit-Remaining") != "0":
        return None
    moment = headers.get("X-RateLimit-Reset", "")
    again = f"after {dt.datetime.fromtimestamp(int(moment)):%H:%M}" if moment.isdigit() else "in an hour"
    return (
        "GitHub answers only 60 questions per hour without an account, and they are used up. Try again"
        f" {again}."
    )


GITHUB = Transport(
    "GitHub",
    HOSTS,
    _limit,
)


@dataclass(frozen=True)
class Day:
    """One release: the traffic of the whole world on one UTC day."""

    date: str
    tag: str
    #: The archive, usually cut into parts. In order, so the end of one goes on in the next.
    files: tuple[RemoteFile, ...]

    @property
    def size(self) -> int:
        return sum(file.size for file in self.files)


def find_day(day: dt.date) -> Day:
    """Look for the release with this day."""
    check_day(day)
    releases = []
    for year in _years(day):
        repository = f"https://api.github.com/repos/adsblol/globe_history_{year}"
        try:
            tags = GITHUB.ask(f"{repository}/git/matching-refs/tags/v{day:%Y.%m.%d}-")
        except NotThere:  # no such year
            continue
        with no_sense(GITHUB.name):
            names = [tag["ref"].removeprefix("refs/tags/") for tag in tags]
        fitting = sorted(filter(_TAG.fullmatch, names), key=_rank)[:_CANDIDATES]
        for name in fitting:
            try:
                release = GITHUB.ask(f"{repository}/releases/tags/{name}")
            except NotThere:  # a tag without files
                continue
            with no_sense(GITHUB.name):
                files = [_file(asset) for asset in release["assets"] if _ARCHIVE.fullmatch(asset["name"])]
            files = [file for file in files if file.size > 0]
            if files:
                releases.append(Day(str(day), name, tuple(sorted(files, key=lambda file: file.name))))
        if releases:
            break
    if not releases:
        raise DownloadError(
            f"adsb.lol has published no recording of {day}. Some days are missing; try the day before or after it.",
            "date",
        )
    # Now and then a release is nearly empty, and another one of the same day is not.
    largest = max(release.size for release in releases)
    return next(release for release in releases if release.size > largest / 2)


def find_again(day: dt.date, notes: Path) -> tuple[Day, Day | None]:
    """Like ``find_day``, knowing from ``notes`` what an earlier try has found. The second one is the release of that try
    if it had other files: GitHub can have replaced them.

    GitHub is asked even if all is there. Perhaps a part of the archive was not published yet, and the import failed. If it
    answers no more questions for an hour, the download goes on with the notes.
    """
    known = _known(notes)
    try:
        found = find_day(day)
    except DownloadError:
        if known:
            return known, None
        raise
    return found, known if known and set(known.files) - set(found.files) else None


def remember(day: Day, notes: Path) -> None:
    new = notes.with_name(f"{notes.name}.new")
    new.write_text(json.dumps(asdict(day), indent=2), encoding="utf-8")
    patient.replace(new, notes)


def _known(notes: Path) -> Day | None:
    try:
        written = json.loads(notes.read_bytes())
        return Day(written["date"], written["tag"], tuple(RemoteFile(**file) for file in written["files"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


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
