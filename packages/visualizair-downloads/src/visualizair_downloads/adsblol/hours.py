"""A few hours of adsb.lol. Its archive of a day has a file for each half hour, and only these are downloaded."""

from __future__ import annotations

import datetime as dt
import errno
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import visualizair as vz
from pydantic import BaseModel, Field, field_validator
from visualizair import patient
from visualizair.sources.readsb import ADSB_LOL_LICENCE

from .about import HOSTS, URL, check_day

if TYPE_CHECKING:
    import pyarrow as pa

    from .members import HalfHours
    from .releases import Day

_HALF_HOUR = dt.timedelta(minutes=30)
#: MB of a half hour from this year on, measured at some days of each. See ``_usual_size`` for the time of day.
_USUAL_MB = ((2026, 18), (2025, 15), (2024, 11), (2023, 5))
#: Shares of the progress. The rest is for reading the files.
_FOUND, _FETCHED = 0.15, 0.9
#: On bad days, some half hours have next to nothing. Compared with the largest one of the day.
_NEARLY_EMPTY = 0.1
#: m/s. From one time slice to the next, an aircraft can seem to be twice as fast as it is, because its positions may be from
#: the beginning of one and the end of the other. Airliners with much wind behind them make more than 300.
_MAX_SPEED_MS = 700


class Options(BaseModel):
    date: dt.date = Field(
        dt.date(2026, 12, 29),
        title="Day (UTC)",
        description="From 2023-02-16 on. A day is there early on the next morning",
    )
    start: str = Field(
        "09:00", title="From (UTC)", description="Time of day, on the hour or half past, such as 14:30"
    )
    hours: float = Field(
        1, ge=0.5, le=12, multiple_of=0.5, title="Hours", description="In steps of half an hour"
    )

    @field_validator("start", mode="before")
    @classmethod
    def _on_the_half_hour(cls, value: object) -> object:
        if not isinstance(value, str) or not re.fullmatch(r"([01]?\d|2[0-3]):[03]0", value.strip(), re.ASCII):
            raise ValueError("needs a time of day on the hour or half past, such as 14:00 or 14:30")
        return value.strip().zfill(5)


class AdsblolHours:
    id = "adsblol-hours"
    title = "adsb.lol, a few hours"
    note = (
        "One position of each aircraft every 10 to 20 seconds (every 30 in 2023), for the whole world or an area of it. The"
        " download is small. Times are only good to these seconds. Course, vertical rate, GPS altitude and types of aircraft"
        " are missing, and because of that, landings and take-offs can be counted wrongly. If you need these, take a whole"
        " day."
    )
    licence = ADSB_LOL_LICENCE
    url = URL
    hosts = HOSTS
    area = "optional"
    Options = Options

    def estimate(self, options: Options, area: vz.Area | None) -> vz.Estimate:
        parts = _parts(options)
        size = round(sum(map(_usual_size, parts)))
        files = (
            "1 file with half an hour" if len(parts) == 1 else f"{len(parts)} files with half an hour each"
        )
        text = f"About {size} MB from GitHub: {files}, for the whole world in any case."
        if area is None:
            text += " Without an area all of it is imported, which is a lot for the map."
        name = f"adsblol-{options.date}-{options.start.replace(':', '')}-{options.hours:g}h"
        # The files stay until the end, and the tables that are made of them come on top.
        return vz.Estimate(text, size=2 * size * 1_000_000, name=name)

    def fetch(self, ctx: vz.DownloadContext, options: Options) -> vz.Download:
        return _Fetching(ctx, options).all()


@dataclass(frozen=True)
class Part:
    """Half an hour."""

    begin: dt.datetime

    @property
    def number(self) -> int:
        """In the archive of its day."""
        return self.begin.hour * 2 + self.begin.minute // 30

    @property
    def day(self) -> dt.date:
        return self.begin.date()

    @property
    def end(self) -> dt.datetime:
        return self.begin + _HALF_HOUR

    @property
    def raw(self) -> str:
        return f"adsblol-{self.begin:%Y-%m-%d-%H%M}.bin.ttf"

    @property
    def table(self) -> str:
        return f"adsblol-{self.begin:%Y-%m-%d-%H%M}.parquet"


def _usual_size(part: Part) -> float:
    """MB. When America sleeps, there is less traffic to write down, and in its daytime more."""
    usual = next(size for year, size in _USUAL_MB if part.day.year >= year)
    hour = part.begin.hour
    return usual * (0.75 if 2 <= hour < 11 else 1.3 if 12 <= hour < 22 else 1)


def _parts(options: Options) -> list[Part]:
    """Those that the user wants, possibly of two days. Refuses what cannot be there."""
    check_day(options.date)
    begin = dt.datetime.combine(options.date, dt.time.fromisoformat(options.start), dt.UTC)
    parts = [Part(begin + number * _HALF_HOUR) for number in range(round(options.hours * 2))]
    if parts[-1].day >= dt.datetime.now(dt.UTC).date():
        raise vz.DownloadError(
            f"These hours reach into {parts[-1].day}, which is not over yet. Take fewer hours or an earlier time.",
            "hours",
        )
    return parts


class _Fetching:
    """One download."""

    def __init__(self, ctx: vz.DownloadContext, options: Options):
        self._ctx = ctx
        self._parts = _parts(options)
        self._notes: list[str] = []

    def all(self) -> vz.Download:
        days = sorted({part.day for part in self._parts})
        found = {day: self._find(day, number / len(days), 1 / len(days)) for number, day in enumerate(days)}
        there = [part for part in self._parts if part.number in found[part.day][1].members]
        missing = [part for part in self._parts if part not in there]
        if missing:
            self._say_missing(missing, there, [halves for _, halves in found.values()])
        empty = [part for part in there if _is_nearly_empty(part, found[part.day][1])]
        if empty:
            self._notes.append(
                f"At adsb.lol there is next to no traffic {_spans(empty)}, because something did not work there on this day."
            )
        raws = self._download(there, found)
        tables, step = self._read(there, raws)
        if not tables:
            raise vz.DownloadError(
                " ".join(self._notes)
                + (" " if self._notes else "")
                + f"There was no aircraft in this area {_spans(there)}, as far as adsb.lol has received any. Check the area"
                " (west, south, east, north), or take a larger one.",
                "area",
            )
        self._notes.append(
            f"The files have one position of an aircraft every {step:g} seconds at most, often only every {2 * step:g}. Their"
            f" times are up to {step:g} seconds too early. In this time an airliner makes {step / 4:g} km, so do not study"
            " distances between aircraft with them. Course, vertical rate and types of aircraft are missing."
        )
        self._notes.append(
            "The GPS altitude is missing as well, so the heights near the ground are not corrected for the air pressure of the"
            " day, and landings and take-offs at airports can be counted too often or too rarely. In one hour that was compared"
            " with the complete data, there were 13 % more observed arrivals and 20 % more observed departures. To count"
            " movements at airports, take the whole day (adsblol-day)."
        )
        return vz.Download(
            tables,
            {
                "profile": "adsblol-heatmap",
                # The format says which units they are, so nothing has to be measured.
                "units": {"altitude": "ft", "groundspeed": "kt"},
                "max_speed_ms": _MAX_SPEED_MS,
            },
            self._notes,
        )

    # --- The archive ------------------------------------------------------------------------------------------------

    def _find(self, date: dt.date, before: float, share: float) -> tuple[Day, HalfHours]:
        """Where the half hours of a day are. An earlier try may have found out."""
        from .members import HalfHours, Member, find_half_hours
        from .releases import REPLACED, find_again, remember

        self._ctx.progress(_FOUND * before, f"Asking GitHub for the files of {date}")
        notes, places = self._ctx.folder / f"{date}.json", self._ctx.folder / f"{date}-half-hours.json"
        day, replaced = find_again(date, notes)
        if replaced:
            for part in self._parts:
                if part.day == date:
                    self._forget(part)
            self._notes.append(REPLACED.format(day=date))
        try:
            known = json.loads(places.read_bytes())
            if known["files"] == [asdict(file) for file in day.files]:
                members = {int(number): Member(**member) for number, member in known["members"].items()}
                return day, HalfHours(members, known["complete"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

        def tell(requests: int) -> None:
            # It takes 50 to 80 of them.
            done = before + share * min(requests / 80, 1)
            asked = "1 request" if requests == 1 else f"{requests} requests"
            self._ctx.progress(
                _FOUND * done, f"Looking for the half hours in the archive of {date} ({asked})"
            )

        halves = find_half_hours(day, tell)
        remember(day, notes)
        _write_text(
            places,
            json.dumps(
                {
                    "files": [asdict(file) for file in day.files],
                    "members": {number: asdict(member) for number, member in halves.members.items()},
                    "complete": halves.complete,
                }
            ),
        )
        return day, halves

    def _forget(self, part: Part) -> None:
        for file in self._ctx.folder.glob(f"{part.raw}*"):
            patient.unlink(file)

    def _say_missing(
        self, missing: Sequence[Part], there: Sequence[Part], halves: Sequence[HalfHours]
    ) -> None:
        if not all(found.complete for found in halves):
            raise vz.DownloadError(
                f"The archive of {missing[0].day} is not complete at GitHub yet, and the time {_spans(missing)} is not there."
                " Try again in some hours.",
                "date",
            )
        if not there:
            raise vz.DownloadError(
                f"adsb.lol has no file for the time {_spans(missing)}. Some half hours are missing there. Take another time,"
                " or the whole day (adsblol-day), which does not need these files.",
                "start",
            )
        self._notes.append(f"adsb.lol has no file for the time {_spans(missing)}, so nothing is there.")

    # --- The files --------------------------------------------------------------------------------------------------

    def _download(
        self, parts: Sequence[Part], found: dict[dt.date, tuple[Day, HalfHours]]
    ) -> list[list[Path]]:
        """The files of each half hour: two if the archive is cut in the middle of it."""
        from ..transport import RemoteFile
        from .members import pieces
        from .releases import GITHUB

        wanted: list[list[RemoteFile]] = []
        for part in parts:
            day, halves = found[part.day]
            member = halves.members[part.number]
            cut = list(pieces(day, member.first, member.size))
            wanted.append(
                [
                    RemoteFile(f"{part.raw}.{i}" if len(cut) > 1 else part.raw, file.url, size, None, first)
                    for i, (file, first, size) in enumerate(cut, 1)
                ]
            )
        files = [file for half in wanted for file in half]
        whole, before = sum(file.size for file in files), 0
        have = sum(path.stat().st_size for part in parts for path in self._ctx.folder.glob(f"{part.raw}*"))
        self._ctx.need(2 * whole - have)
        for file in files:

            def tell(fraction: float, text: str, start: int = before, size: int = file.size) -> None:
                done = (start + size * fraction) / whole
                self._ctx.progress(_FOUND + (_FETCHED - _FOUND) * done, text)

            GITHUB.fetch(file, self._ctx.folder, tell)
            before += file.size
        return [[self._ctx.folder / file.name for file in half] for half in wanted]

    def _read(self, parts: Sequence[Part], raws: Sequence[Sequence[Path]]) -> tuple[list[Path], float]:
        """A table for each half hour with somebody in the area, and the seconds between two positions."""
        from .heatmap import Damaged, Reader

        reader = Reader(self._ctx.area)
        tables, step = [], 0.0
        steps = [
            (what, part, files) for what in ("look", "read") for part, files in zip(parts, raws, strict=True)
        ]
        for number, (what, part, files) in enumerate(steps):
            self._ctx.progress(
                _FETCHED + (1 - _FETCHED) * number / len(steps),
                f"{'Looking into' if what == 'look' else 'Reading'} the half hour from {part.begin:%H:%M}",
            )
            raw = b"".join(file.read_bytes() for file in files)
            try:
                if what == "look":
                    reader.look(raw)
                    continue
                half = reader.read(raw, int(part.begin.timestamp()))
            except Damaged:
                self._forget(part)
                problem = (
                    f"The half hour from {part.begin:%H:%M} was damaged on its way and has been deleted. Start the download"
                    " again."
                )
            else:
                step = max(step, half.step)
                path = self._ctx.folder / part.table
                if half.table.num_rows:
                    _write_table(path, half.table)
                    tables.append(path)
                else:
                    patient.unlink(path)
                continue
            raise vz.DownloadError(problem)
        return tables, step


def _is_nearly_empty(part: Part, halves: HalfHours) -> bool:
    largest = max(member.size for member in halves.members.values())
    return halves.members[part.number].size < _NEARLY_EMPTY * largest


def _spans(parts: Sequence[Part]) -> str:
    """ "from 14:00 to 15:30 on 2026-12-29 and from 16:00 to 16:30 on 2026-12-29" """
    spans: list[list[Part]] = []
    for part in parts:
        if spans and spans[-1][-1].end == part.begin and spans[-1][-1].day == part.day:
            spans[-1].append(part)
        else:
            spans.append([part])
    texts = [f"from {span[0].begin:%H:%M} to {_end_text(span[-1])} on {span[0].day}" for span in spans]
    return f"{', '.join(texts[:-1])}{' and ' if texts[1:] else ''}{texts[-1]} (UTC)"


def _end_text(part: Part) -> str:
    return "24:00" if part.end.date() != part.day else f"{part.end:%H:%M}"


def _write_text(path: Path, text: str) -> None:
    new = path.with_name(f"{path.name}.new")
    new.write_text(text, encoding="utf-8")
    patient.replace(new, path)


def _write_table(path: Path, table: pa.Table) -> None:
    import pyarrow.parquet as pq

    new = path.with_name(f"{path.name}.new")
    try:
        pq.write_table(table, new, compression="zstd")
        patient.replace(new, path)
        return
    except OSError as error:
        if error.errno != errno.ENOSPC:
            raise
        problem = f"The disk with {path.parent.parent} is full. Make room and start the download again."
    finally:
        patient.unlink(new)
    raise vz.DownloadError(problem)
