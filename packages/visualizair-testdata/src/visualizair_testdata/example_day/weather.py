"""One weather for the whole day: a fresh westerly wind that grows with the height, and a high pressure."""

from __future__ import annotations

from math import cos, radians, sin

from visualizair.model import FT, KT

#: Height (ft), direction from which the wind blows (degrees), speed (kt).
WIND = [
    (0, 250, 11),
    (2000, 255, 19),
    (5000, 260, 24),
    (10_000, 265, 31),
    (24_000, 270, 52),
    (36_000, 275, 68),
]
#: Altimeters set to the standard pressure show this much less than the height above the sea (ft), and a little less
#: again with the height, because the air is warm.
PRESSURE_FT = 230.0
WARM = 1.02

_STEP_M = 250.0


def _wind(height_ft: float) -> tuple[float, float]:
    """Metres per second towards the east and the north."""
    previous = WIND[0]
    for level in WIND:
        if level[0] >= height_ft:
            break
        previous = level
    else:
        level = previous
    span = level[0] - previous[0]
    share = (height_ft - previous[0]) / span if span else 0.0
    direction = radians(previous[1] + share * (level[1] - previous[1]))
    speed = (previous[2] + share * (level[2] - previous[2])) * KT
    return -sin(direction) * speed, -cos(direction) * speed


_WINDS = [_wind(step * _STEP_M / FT) for step in range(60)]
#: True airspeed for one unit of indicated airspeed.
_DENSITY = [(1 - 2.25577e-5 * step * _STEP_M) ** -2.128 for step in range(60)]


def wind(height_m: float) -> tuple[float, float]:
    return _WINDS[int(height_m / _STEP_M) if height_m > 0 else 0]


def true_airspeed(indicated: float, height_m: float) -> float:
    return indicated * _DENSITY[int(height_m / _STEP_M) if height_m > 0 else 0]


def pressure_altitude_ft(height_m: float) -> float:
    return (height_m / FT - PRESSURE_FT) / WARM


def height_m(flight_level: float) -> float:
    """The height above the sea at which altimeters show this flight level."""
    return (flight_level * 100 * WARM + PRESSURE_FT) * FT
