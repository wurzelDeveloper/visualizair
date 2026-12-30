"""Holding patterns: the whole racetrack, of which files give no more than one straight side.

What is published is the fix, the side, and mostly the inbound track with a time and the highest speed. The rest is
calculated, as simply as the turns at fly-by fixes, see ``turns``:

- Both turns are half circles, flown with ``turns.RATE`` or with ``BANK``, whichever needs less bank, as ICAO Doc 8168 has it
  for holds. Above 170 kt that is ``BANK``: at 230 kt the radius is 3,062 m, and with the rate alone it would be 2,260 m. The
  turns at fly-by fixes know no such limit. The speed counts as the speed over the ground: no wind, and as if the air was as
  dense as at sea level. Real holds are therefore often wider still, and the wind makes them longer or shorter as well.
- The speed is the published limit: that of the hold, else that of its leg. If there is none, it is the highest one that ICAO
  Doc 8168 (volume I, holding procedures) allows in normal conditions at the height at which the hold is drawn, else at its
  lowest height. Its lower one of 170 kt is only for holds that are limited to aircraft of the categories A and B.
- The straight sides are as long as the published inbound track. Where there is none, they have the published length, or
  else the published time at that speed. If the hold says neither, the length of its leg counts, if that can be right, and
  without one the time of Doc 8168: 1 minute, and 1.5 above 14,000 ft.
- Without the side, or without both an inbound track and a true inbound course, nothing is drawn. The published line then
  stays as it is, and so does a line that is bent, because that is no inbound track.
- How an aircraft enters the hold is not drawn. The racetrack is level, at the height of ``profile``, but not
  below the lowest height that its leg publishes for waiting there.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ..model import FT
from . import turns

#: Degrees. In a hold nobody banks more than this. ICAO Doc 8168.
BANK = 25.0
_GRAVITY = 9.80665
#: Up to which height, feet, and the highest speed there, knots. ICAO Doc 8168.
_MOST_KT = ((14_000, 230.0), (20_000, 240.0), (math.inf, 265.0))
#: Up to which height, feet, and how long an aircraft flies straight, minutes. ICAO Doc 8168.
_MINUTES = ((14_000, 1.0), (math.inf, 1.5))
#: What can be right. Others are mistakes of the file: knots, minutes, metres.
SPEEDS_KT = (50.0, 600.0)
MINUTES = (0.1, 10.0)
STRAIGHT_M = (500.0, 200_000.0)
#: An inbound track is straight if no corner is farther beside it than this share of its length.
_STRAIGHT = 0.01
#: Degrees between two corners of a turn, and metres between two of the outbound side.
_ARC_STEP = 5.0
_STEP_M = 10_000.0


@dataclass
class Racetrack:
    side: str
    speed_kt: float
    radius_m: float
    straight_m: float
    #: Degrees from true north, at the fix.
    course: float
    #: Longitude, latitude and height, NaN if that is not known. From the fix once around to the fix, in the direction of
    #: flight: first turn, outbound side, second turn, inbound track. Longitudes run on over 180 degrees.
    corners: np.ndarray


def radius(speed_kt: float) -> float:
    """Metres, of the turns of a hold."""
    with_bank = (speed_kt * turns.KNOT) ** 2 / (_GRAVITY * math.tan(math.radians(BANK)))
    return max(turns.radius(speed_kt), with_bank)


def most_kt(height_m: float | None) -> float:
    """The highest speed where none is published."""
    return _at(_MOST_KT, height_m)


def usual_minutes(height_m: float | None) -> float:
    """How long the straight sides are where neither a length nor a time is published."""
    return _at(_MINUTES, height_m)


def _at(table: Sequence[tuple[float, float]], height_m: float | None) -> float:
    feet = 0.0 if height_m is None else height_m / FT
    # Half a foot, because a height in metres is rounded.
    return next(value for up_to, value in table if feet <= up_to + 0.5)


def is_inbound(path: Sequence[np.ndarray]) -> bool:
    """Whether a published path of a hold can be its inbound track: one straight line."""
    if len(path) != 1:
        return False
    plane = turns.to_plane(path[0][-1], path[0])
    far = float(np.hypot(*plane[0]))
    if not STRAIGHT_M[0] <= far <= STRAIGHT_M[1]:
        return False
    ahead = plane[0] / far
    beside = np.abs(plane @ [ahead[1], -ahead[0]]).max()
    along = plane @ ahead
    return bool(beside <= far * _STRAIGHT and (np.diff(along) < 0).all())


def around(
    inbound: np.ndarray | None,
    fix: tuple[float, float] | None,
    course: float | None,
    straight_m: float,
    side: str,
    speed_kt: float,
    height_m: float | None,
) -> Racetrack | None:
    """The racetrack that ends with a published ``inbound`` track. Without one, it has the others, which are not needed
    otherwise: ``fix``, ``course`` and ``straight_m``. None if they are not known."""
    if inbound is not None:
        fix = (float(inbound[-1][0]), float(inbound[-1][1]))
        begin = turns.to_plane(inbound[-1], inbound[:1])[0]
        straight_m = float(np.hypot(*begin))
        ahead = -begin / straight_m
        course = math.degrees(math.atan2(*ahead)) % 360
    elif fix is None or course is None:
        return None
    else:
        ahead = np.array([math.sin(math.radians(course)), math.cos(math.radians(course))])
    wide = radius(speed_kt)
    across = np.array([ahead[1], -ahead[0]]) * (wide if side == "right" else -wide)
    turned = np.radians(np.linspace(0, 180, round(180 / _ARC_STEP) + 1))[:, None]
    # Of the first turn, seen from its centre beside the fix. The second one is the same, turned around.
    half = ahead * wide * np.sin(turned) - across * np.cos(turned)
    back = ahead * straight_m
    steps = np.linspace(0, 1, math.ceil(straight_m / _STEP_M) + 1)[1:-1, None]
    plane = np.vstack([across + half, 2 * across - back * steps, across - back - half])
    way = np.vstack([plane, -back * (1 - steps)])
    longitudes, latitudes = turns.from_plane(fix, way)
    if inbound is not None:  # as published, corner by corner
        longitudes = np.append(longitudes[: len(plane) - 1], inbound[:, 0])
        latitudes = np.append(latitudes[: len(plane) - 1], inbound[:, 1])
    else:
        longitudes, latitudes = np.append(longitudes, fix[0]), np.append(latitudes, fix[1])
    longitudes[0], latitudes[0] = fix
    heights = np.full(len(longitudes), math.nan if height_m is None else height_m)
    # In whole circles, so that the way ends exactly where it began.
    longitudes[1:] -= 360 * np.cumsum(np.round(np.diff(longitudes) / 360))
    corners = np.column_stack([longitudes, latitudes, heights])
    return Racetrack(side, speed_kt, wide, straight_m, course, corners)
