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
#: Where a flight begins to roll and where it stops, the course of the runway there, and its elevation: from runway 18 of Frankfurt to 08L
#: of Munich. Every second flight goes back, from 26L to 25L.
_WAYS = (
    ((50.0342, 8.5259, 179.6, 99), (48.3649, 11.7944, 83.4, 447)),
    ((48.3448, 11.8046, 263.5, 448), (50.0338, 8.5604, 249.5, 110)),
)
_CRUISE_M, _ROLL_S, _CLIMB_S, _MINUTES = 9_500, 120, 900, 45
#: Along the way, for the speed.
_DISTANCE_M = 326_000
#: How far the direction of a runway still counts.
_BEND_M = 300_000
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
    origin, destination = _WAYS[number % 2]
    seconds = _MINUTES * 60
    rows = []
    for second in range(0, seconds + 1, _STEP_S):
        # Fast in the middle and slow at the ends.
        share = (1 - math.cos(math.pi * second / seconds)) / 2
        speed = _DISTANCE_M / seconds * math.pi / 2 * math.sin(math.pi * second / seconds)
        flown, left = second - _ROLL_S, seconds - _ROLL_S - second
        elevation = origin[3] if flown < left else destination[3]
        risen = min(1.0, max(0.0, min(flown, left) / _CLIMB_S))
        climb = (_CRUISE_M - elevation) / _CLIMB_S * (0 < risen < 1) * (1 if flown < left else -1)
        altitude = elevation + (_CRUISE_M - elevation) * risen
        aside = (
            0.02 * (number % 5) * math.sin(math.pi * share) ** 2
        )  # so that the tracks do not cover each other
        latitude, longitude = _place(origin, destination, share)
        # Some rows without altitude, as in real data.
        known = second % 600 != 300
        rows.append(
            (
                (start + dt.timedelta(seconds=second)).isoformat(),
                f"3c{number:04x}",
                f"TEST{number}",
                round(latitude + aside, 6),
                round(longitude + aside, 6),
                round(altitude, 1) if known else "",
                round(speed, 1),
                round(climb, 2),
                risen == 0,
                ("A320", "B738", "E190")[number % 3],
            )
        )
    return rows


def _place(origin: tuple[float, ...], destination: tuple[float, ...], share: float) -> tuple[float, float]:
    """On a curve that leaves the one runway and reaches the other in its direction (after Hermite)."""
    degrees = _BEND_M / 111_195
    leave, reach = share * (1 - share) ** 2, share**2 * (share - 1)
    done = share**2 * (3 - 2 * share)
    latitude, longitude = (origin[i] + (destination[i] - origin[i]) * done for i in (0, 1))
    for weight, (at, _, course, _) in ((leave, origin), (reach, destination)):
        latitude += weight * degrees * math.cos(math.radians(course))
        longitude += weight * degrees * math.sin(math.radians(course)) / math.cos(math.radians(at))
    return latitude, longitude
