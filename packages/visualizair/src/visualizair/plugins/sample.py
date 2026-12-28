"""A tiny synthetic recording, on which ``visualizair plugin check`` and tests of plugins run an analysis."""

from __future__ import annotations

import csv
import datetime as dt
import math
from pathlib import Path

from ..dataset import Dataset
from ..ingest.run import import_tracks

#: Large enough that every hour, altitude band and airport has something, small enough for a second.
FLIGHTS = 24
_START = dt.datetime(2026, 5, 1, 22, 30, tzinfo=dt.UTC)
_STEP_S = 10
#: Frankfurt and Munich. Every second flight goes back.
_ENDS = ((50.033, 8.570), (48.354, 11.786))
_CRUISE_M, _CLIMB_S, _MINUTES = 9_500, 900, 45
#: Between the two, for the speed.
_DISTANCE_M = 300_000
_COLUMNS = (
    *("timestamp", "icao24", "callsign", "latitude", "longitude", "altitude_m", "groundspeed_ms"),
    *("vertical_rate_ms", "onground", "typecode"),
)


def sample_dataset(folder: Path) -> Dataset:
    """Import 24 made-up flights between Frankfurt and Munich, over midnight, into a new dataset in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "sample.csv"
    with file.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(_COLUMNS)
        for number in range(FLIGHTS):
            writer.writerows(_flight(number))
    return import_tracks(
        file,
        folder / "sample",
        overwrite=True,
        reader="tables",
        profile="generic",
        source_name="Synthetic",
        licence="CC0",
        threads=1,
    )


def _flight(number: int) -> list[tuple]:
    start = _START + dt.timedelta(minutes=7 * number)
    origin, destination = _ENDS if number % 2 == 0 else _ENDS[::-1]
    seconds = _MINUTES * 60
    rows = []
    for second in range(0, seconds + 1, _STEP_S):
        # Fast in the middle and slow at the ends.
        share = (1 - math.cos(math.pi * second / seconds)) / 2
        speed = _DISTANCE_M / seconds * math.pi / 2 * math.sin(math.pi * second / seconds)
        climb = _CRUISE_M / _CLIMB_S * ((second < _CLIMB_S) - (second > seconds - _CLIMB_S))
        height = _CRUISE_M * min(1.0, second / _CLIMB_S, (seconds - second) / _CLIMB_S)
        aside = 0.02 * (number % 5) * math.sin(math.pi * share)  # so that the tracks do not cover each other
        # Some rows without altitude, as in real data.
        known = second % 600 != 300
        rows.append(
            (
                (start + dt.timedelta(seconds=second)).isoformat(),
                f"3c{number:04x}",
                f"TEST{number}",
                round(origin[0] + (destination[0] - origin[0]) * share + aside, 6),
                round(origin[1] + (destination[1] - origin[1]) * share + aside, 6),
                round(height, 1) if known else "",
                round(speed, 1),
                round(climb, 2),
                height == 0,
                ("A320", "B738", "E190")[number % 3],
            )
        )
    return rows
