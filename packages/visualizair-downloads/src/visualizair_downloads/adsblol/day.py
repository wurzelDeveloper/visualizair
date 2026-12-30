"""A whole day of adsb.lol: the archive of the day, read by the reader of the engine."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import visualizair as vz
from pydantic import BaseModel, Field
from visualizair import patient
from visualizair.sources.readsb import ADSB_LOL_LICENCE

from .about import HOSTS, URL, check_day

if TYPE_CHECKING:
    from .releases import Day

#: Which files belong to the download in this folder.
_NOTES = "download.json"
#: GB of a day from this year on: the middle of all days.
_USUAL_GB = ((2026, 3.6), (2025, 3.3), (2024, 2.1), (2023, 1.3))


class Options(BaseModel):
    date: dt.date = Field(
        dt.date(2023, 7, 23),
        title="Day (UTC)",
        description="From 2023-02-16 on. A day is there early on the next morning",
    )


class AdsblolDay:
    id = "adsblol-day"
    title = "adsb.lol, a whole day"
    note = (
        "Every position that adsb.lol has received on one day, for the whole world or an area of it. The whole archive of"
        " the day is downloaded in any case, which is 1 to 5 GB."
    )
    licence = ADSB_LOL_LICENCE
    url = URL
    hosts = HOSTS
    area = "optional"
    Options = Options

    def estimate(self, options: Options, area: vz.Area | None) -> vz.Estimate:
        check_day(options.date)
        usual = next(size for year, size in _USUAL_GB if options.date.year >= year)
        text = f"About {usual} GB from GitHub, if it is a usual day of its year."
        if area is None:
            text += (
                " Without an area the whole world is imported. That takes long, needs several times the room of the"
                " archive, and is slow on the map."
            )
        return vz.Estimate(text, name=f"adsblol-{options.date}")

    def fetch(self, ctx: vz.DownloadContext, options: Options) -> vz.Download:
        from .releases import GITHUB, REPLACED, find_again, remember

        ctx.progress(0.0, "Asking GitHub for the files of the day")
        notes: list[str] = []
        day, replaced = find_again(options.date, ctx.folder / _NOTES)
        if replaced:
            for file in set(replaced.files) - set(day.files):
                for name in (file.name, f"{file.name}.part"):
                    patient.unlink(ctx.folder / name)
            notes.append(REPLACED.format(day=options.date))
        ctx.need(_missing(day, ctx.folder))
        remember(day, ctx.folder / _NOTES)
        paths, before = [], 0
        for file in day.files:

            def part_of(
                fraction: float, text: str, start: int = before, size: int = file.size, whole: int = day.size
            ) -> None:
                ctx.progress((start + size * fraction) / whole, text)

            paths.append(GITHUB.fetch(file, ctx.folder, part_of))
            before += file.size
        self._check(options.date, ctx, paths)
        return vz.Download(paths, notes=notes)

    def _check(self, date: dt.date, ctx: vz.DownloadContext, paths: Sequence[Path]) -> None:
        """Now and then, as on 2026-05-05, adsb.lol has published something else under the name of a whole day. The import finds
        that out, but its advice is for people with files of their own. All other problems are left to the import."""
        ctx.progress(1.0, "Looking into the files")
        try:
            vz.inspect(paths)
        except vz.ReaderError as error:
            if "holds only positions from" not in str(error):
                return
        else:
            return
        for file in (*paths, ctx.folder / _NOTES):
            patient.unlink(file)
        raise vz.DownloadError(
            f"What adsb.lol has published for {date} is not the whole traffic, but only a small part of it (positions from"
            " MLAT or without a known source). Take another day.",
            "date",
        )


def _missing(day: Day, folder: Path) -> int:
    """Bytes that are not downloaded yet."""
    have = 0
    for file in day.files:
        for path in (folder / file.name, folder / f"{file.name}.part"):
            if path.exists():
                have += min(path.stat().st_size, file.size)
                break
    return day.size - have
