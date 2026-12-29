"""Turns at fly-by fixes, estimated where nobody publishes them.

A procedure is published as straight lines from fix to fix, but at a fly-by fix an aircraft begins to turn before the fix
and never flies the corner. How early depends on speed, wind and bank, which are not published. So what is here is an
estimate for a picture, with as few assumptions as possible:

- The turn is flown with ``RATE``, a standard rate turn, on one circle that touches both legs.
- The speed is ``MOST_KT``, or the published limit if that is lower. It is an indicated speed, but taken as the speed over
  the ground: without wind, and as if the air was as dense as at sea level. Real turns are mostly wider: high up for that
  reason, and everywhere because airliners seldom bank by the 30 degrees that ``RATE`` needs at 210 kt.
- A published speed counts if its rule is "at" or "at or below". If the leg that ends at the fix has none, a departure
  keeps to the next one farther on, because that holds until there, and all others to the last one before, which holds
  from there on. That is so for a missed approach, too. Where ways with different limits meet, the highest one is taken,
  or none if one of them has none. The speed of a hold holds only in the hold.
- Where the way goes on after a hold, the turn is that of an aircraft that does not wait there. ``holds`` has the others.
- A turn needs room: both legs have to be straight for as long as it takes, and two turns must not overlap on a leg. If
  they do, the longer one goes. What does not fit is not estimated, and never made tighter until it fits.
- Nothing is estimated at fixes that are flown over or of which it is not known, for bends below ``LEAST_BEND``, and where
  the files give the turn themselves. The leg that leads to the fix says how it is passed. A part often begins with the
  same fix once more, and what is said there does not count: no way leads to it.

The turns also decide which piece of a published leg nobody flies: that is what every way over it cuts off.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import pairwise
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from pyproj import Geod

#: Degrees per second.
RATE = 3.0
#: Knots, where no lower limit is published. Below 10,000 ft this is the usual limit for all.
MOST_KT = 250.0
#: Degrees. A smaller bend is as good as straight.
LEAST_BEND = 3.0
#: Degrees. From here on it is a way back: the two legs lie side by side, and no circle touches both.
WAY_BACK = 177.0
#: Metres per second.
KNOT = 1852 / 3600

#: Legs whose ends are closer than this touch, metres.
_TOUCH_M = 1.0
#: A leg is still straight if a corner is this far beside the line, metres, or if it bends by so many degrees. Positions in
#: files are rounded, and publishers put corners on long legs that are not quite on the line.
_BESIDE_M = 1.0
_STRAIGHT = 0.5
#: Pieces of a path that are shorter come from rounding, metres.
_NOTHING_M = 0.01
#: Degrees between two corners of an estimated arc. It is then drawn within a thousandth of its radius.
_ARC_STEP = 5.0
#: The lines of a drawn arc have the same length up to this share, and an angle between them of so many degrees.
_SAME_LENGTH = 0.05
_ARC_BENDS = (1.0, 20.0)
#: The order in which the parts are flown. Parts of the same role are alternatives.
_ORDER = {
    "sid": ("runway", "common", "enroute", "approach", "final", "missed"),
    "star": ("enroute", "common", "runway", "approach", "final", "missed"),
}
_OTHERS = ("enroute", "approach", "common", "runway", "final", "missed")


@dataclass
class Step:
    """A leg as far as turns go."""

    #: Its path: longitude, latitude and height of the corners of each piece. Longitudes may run on over 180 degrees.
    path: Sequence[np.ndarray] = ()
    #: ``Leg.fly_over`` of the fix at its end.
    fly_over: bool | None = None
    #: The highest speed at its end, None if none is published.
    limit_kt: float | None = None
    hold: bool = False
    #: Filled in by ``estimate``: metres at the start and at the end of the path that nobody flies.
    corner_start_m: float = field(default=0.0, init=False)
    corner_end_m: float = field(default=0.0, init=False)


@dataclass
class Part:
    steps: Sequence[Step]
    role: str = "common"
    runways: Sequence[str] = ()


@dataclass
class Turn:
    """From one leg into another one, each given by the numbers of its part and of itself in the part."""

    leg: tuple[int, int]
    next_leg: tuple[int, int]
    #: Degrees between the directions of both legs.
    angle: float
    side: str
    speed_kt: float
    radius_m: float
    #: From the fix to where the turn begins, and to where it ends.
    lead_m: float
    #: Longitude, latitude and height, NaN if that is not known. Longitudes run on over 180 degrees.
    corners: np.ndarray
    #: Why there is no estimate, one of "way back", "curve", "too short", "overlap".
    unfit: str | None = None


def radius(speed_kt: float) -> float:
    """Metres, for a turn with ``RATE``."""
    return speed_kt * KNOT / math.radians(RATE)


def estimate(kind: str, parts: Sequence[Part]) -> list[Turn]:
    """All turns of a procedure that are not published. Those that do not fit have ``unfit`` and must not be shown."""
    ways = _Ways(kind, parts)
    turns: list[Turn] = []
    #: Leg -> what each way does that leads on from its end, and into its start: a turn, or None for straight on.
    after: dict[tuple[int, int], list[Turn | None]] = {}
    before: dict[tuple[int, int], list[Turn | None]] = {}
    for leg, next_leg, fly_by in ways.joints():
        turn = _turn(ways, leg, next_leg) if fly_by else None
        if turn:
            turns.append(turn)
        after.setdefault(leg, []).append(turn)
        if leg[0] != next_leg[0] and parts[leg[0]].role == "final":
            after[leg].append(None)  # who does not begin a missed approach goes on to the runway
        before.setdefault(next_leg, []).append(turn)
    lengths = {leg: _length(ways.step(leg).path) for leg in after.keys() & before.keys()}
    for turn in sorted(turns, key=lambda turn: -turn.lead_m):
        # Those with the longest lead first. Once one of them has gone, a shorter one may have the room that it needs.
        others = [(turn.leg, before.get(turn.leg, [])), (turn.next_leg, after.get(turn.next_leg, []))]
        if not turn.unfit and any(
            other and not other.unfit and other.lead_m + turn.lead_m > lengths[leg]
            for leg, found in others
            for other in found
        ):
            turn.unfit = "overlap"
    for leg, found in after.items():
        ways.step(leg).corner_end_m = _unflown(found)
    for leg, found in before.items():
        ways.step(leg).corner_start_m = _unflown(found)
    return turns


def _unflown(turns: Sequence[Turn | None]) -> float:
    return min(turn.lead_m if turn and not turn.unfit else 0.0 for turn in turns)


class _Ways:
    """Which leg follows which, also from one part into another one."""

    def __init__(self, kind: str, parts: Sequence[Part]):
        self.kind = kind
        self.parts = parts
        order = _ORDER.get(kind, _OTHERS)
        #: First and last leg of each part that has a path; None if there is none.
        self._reach = [_reach(part.steps) for part in parts]
        self._after: list[list[int]] = [[] for _ in parts]
        self._before: list[list[int]] = [[] for _ in parts]
        #: Part and direction -> limits, see ``_limits`` and ``_beyond``: many turns ask for the same ones.
        self._found: dict[tuple[int, bool], list[float | None]] = {}
        self._found_beyond: dict[tuple[int, bool], float | None] = {}
        for one, part in enumerate(parts):
            for other, following in enumerate(parts):
                if order.index(part.role) >= order.index(following.role):
                    continue
                if part.runways and following.runways and set(part.runways).isdisjoint(following.runways):
                    continue
                here, there = self._reach[one], self._reach[other]
                if here and there and _touch(part.steps[here[1]], following.steps[there[0]]):
                    self._after[one].append(other)
                    self._before[other].append(one)

    def step(self, leg: tuple[int, int]) -> Step:
        return self.parts[leg[0]].steps[leg[1]]

    def joints(self) -> Iterator[tuple[tuple[int, int], tuple[int, int], bool]]:
        """Each pair of legs that touch, and whether the fix between them is flown by."""
        for number, part in enumerate(self.parts):
            flown = ((leg, step) for leg, step in enumerate(part.steps) if not step.hold)
            for (leg, step), (next_leg, following) in pairwise(flown):
                if step.path and following.path and _touch(step, following):
                    yield (number, leg), (number, next_leg), step.fly_over is False
        for one, others in enumerate(self._after):
            for other in others:
                last, first = self._reach[one][1], self._reach[other][0]
                yield (one, last), (other, first), self.parts[one].steps[last].fly_over is False

    def speed(self, leg: tuple[int, int], next_leg: tuple[int, int]) -> float:
        """Knots, in the turn between two legs."""
        here = [self.step(leg)]
        if leg[0] != next_leg[0]:
            here += self.parts[next_leg[0]].steps[: next_leg[1]]
        limit = _first_limit(here)
        if limit is None:
            onward = self.kind == "sid"
            part, number = next_leg if onward else leg
            limit = self._limits(part, onward)[number]
            if limit is None:
                limit = self._beyond(part, onward)
        return MOST_KT if limit is None else min(limit, MOST_KT)

    def _limits(self, part: int, onward: bool) -> list[float | None]:
        """For each step of a part the first limit from there on, or the last one until there."""
        if (part, onward) not in self._found:
            steps = self.parts[part].steps
            limits: list[float | None] = []
            for step in reversed(steps) if onward else steps:
                limit = _first_limit([step])
                limits.append(limits[-1] if limit is None and limits else limit)
            self._found[part, onward] = limits[::-1] if onward else limits
        return self._found[part, onward]

    def _beyond(self, part: int, onward: bool) -> float | None:
        """The same in the parts after or before this one. None if there is a way without a limit."""
        if (part, onward) not in self._found_beyond:
            limits = []
            for other in (self._after if onward else self._before)[part]:
                limit = self._limits(other, onward)[0 if onward else -1]
                limits.append(self._beyond(other, onward) if limit is None else limit)
            self._found_beyond[part, onward] = None if not limits or None in limits else max(limits)
        return self._found_beyond[part, onward]


def _first_limit(steps: Sequence[Step]) -> float | None:
    return next((step.limit_kt for step in steps if step.limit_kt and not step.hold), None)


def _reach(steps: Sequence[Step]) -> tuple[int, int] | None:
    """The first and the last leg with a path that is not a hold."""
    flown = [number for number, step in enumerate(steps) if step.path and not step.hold]
    return (flown[0], flown[-1]) if flown else None


def _touch(step: Step, following: Step) -> bool:
    end, start = step.path[-1][-1], following.path[0][0]
    return _earth().inv(*end[:2], *start[:2])[2] <= _TOUCH_M


# ---------------------------------------------------------------- one turn


def _turn(ways: _Ways, leg: tuple[int, int], next_leg: tuple[int, int]) -> Turn | None:
    """None if the way goes straight on, or if the files give the turn themselves."""
    # Both from the fix on. What is between two pieces of a path is not known, so only the piece at the fix counts.
    here = ways.step(leg).path[-1][::-1]
    there = ways.step(next_leg).path[0]
    fix = here[0]
    sides = [_Side(fix, here), _Side(fix, there)]
    angle = _angle(*(side.direction for side in sides))
    if abs(angle) < LEAST_BEND:
        return None
    speed = ways.speed(leg, next_leg)
    turn = Turn(
        leg, next_leg, abs(angle), "right" if angle > 0 else "left", speed, radius(speed), math.inf, here[:0]
    )
    if any(side.is_curve for side in sides):
        turn.unfit = "curve"
        return turn
    room = min(side.straight_m for side in sides)
    if room < _TOUCH_M:  # a leg without a length, such as from 180 to -180 degrees, has no direction
        turn.unfit = "too short"
        return turn
    # The lines on the map are not quite the shortest ones, so their direction counts where the turn begins and ends.
    metres = min(room, turn.radius_m)
    for _ in range(3):
        ends = [side.at(metres) for side in sides]
        angle = _angle(*(_direction(place) for _, place in ends))
        turn.angle = abs(angle)
        if turn.angle >= WAY_BACK:
            turn.unfit = "way back"
            return turn
        metres = turn.lead_m = turn.radius_m * math.tan(math.radians(turn.angle) / 2)
        if metres > room:
            turn.unfit = "too short"
            return turn
    if turn.angle < LEAST_BEND:
        return None
    ends = [side.at(metres) for side in sides]
    turn.corners = _arc(fix, *ends, math.radians(angle))
    return turn


class _Side:
    """A leg, seen from the fix at its end or at its beginning."""

    def __init__(self, fix: np.ndarray, corners: np.ndarray):
        self._fix = fix
        self._corners = corners
        self._plane = to_plane(fix, corners)
        far = np.hypot(*self._plane.T)
        self._count = 1
        #: As far as the leg is straight, metres.
        self.straight_m = float(far[1])
        for number in range(2, len(corners)):
            ahead = self._plane[number] / max(far[number], 1e-9)
            passed = self._plane[1:number]
            beside = np.abs(passed @ [ahead[1], -ahead[0]]).max()
            step = _direction(self._plane[number] - passed[-1])
            bend = abs(_signed(step - _direction(passed[-1])))
            if far[number] <= far[number - 1] or (beside > _BESIDE_M and bend > _STRAIGHT):
                break
            self._count, self.straight_m = number, float(far[number])
        self._bend = self._first_bend()

    @property
    def is_curve(self) -> bool:
        """It begins with an arc at the fix."""
        return self._bend != 0

    def _first_bend(self) -> float:
        """Degrees at the first corner of an arc: arcs are drawn with lines of one length. 0 if it is none."""
        if len(self._corners) < 3:
            return 0.0
        first, second = np.diff(self._plane[:3], axis=0)
        bend = _signed(_direction(second) - _direction(first))
        same = abs(np.hypot(*first) / np.hypot(*second) - 1) < _SAME_LENGTH
        return bend if same and _ARC_BENDS[0] < abs(bend) < _ARC_BENDS[1] else 0.0

    @property
    def direction(self) -> float:
        """Degrees at the fix, away from it. That of an arc is not the direction of its first line."""
        if self.is_curve:
            return _direction(self._plane[1]) - self._bend / 2
        return _direction(self._plane[self._count])

    def at(self, metres: float) -> tuple[np.ndarray, np.ndarray]:
        """The place on the leg at this distance: longitude, latitude and height, and metres to the east and north."""
        place = _along(self._corners, metres)[1]
        return place, to_plane(self._fix, place[None])[0]


def _angle(back: float, onward: float) -> float:
    """Degrees to the right, from the direction back along one leg to that along the next one."""
    return _signed(onward - back - 180)


def _arc(
    fix: np.ndarray, begin: tuple[np.ndarray, np.ndarray], end: tuple[np.ndarray, np.ndarray], angle: float
) -> np.ndarray:
    """The circle that touches both legs, from one place to the other. ``angle`` in radians, positive to the right."""
    (first, a), (last, b) = begin, end
    chord = b - a
    centre = (a + b) / 2 + np.array([chord[1], -chord[0]]) / 2 / math.tan(angle / 2)
    count = max(2, math.ceil(abs(angle) / math.radians(_ARC_STEP)) + 1)
    turned = np.linspace(0, -angle, count)
    x, y = a - centre
    plane = centre + np.column_stack(
        [x * np.cos(turned) - y * np.sin(turned), x * np.sin(turned) + y * np.cos(turned)]
    )
    longitudes, latitudes = from_plane(fix, plane)
    heights = [height for height in (first[2], last[2]) if math.isfinite(height)] or [math.nan]
    corners = np.column_stack([longitudes, latitudes, np.linspace(heights[0], heights[-1], count)])
    corners[0, :2], corners[-1, :2] = first[:2], last[:2]
    corners[:, 0] = np.unwrap(corners[:, 0], period=360)
    return corners


# ---------------------------------------------------------------- pieces of a path


def cut(
    path: Sequence[np.ndarray], start_m: float, end_m: float
) -> tuple[list[np.ndarray], list[np.ndarray], list[np.ndarray]]:
    """A path in three: as many metres at its start, what is between, and as many at its end."""
    start, rest = _split(path, start_m)
    end, middle = _split([piece[::-1] for piece in reversed(rest)], end_m)
    return start, *([piece[::-1] for piece in reversed(pieces)] for pieces in (middle, end))


def _split(path: Sequence[np.ndarray], metres: float) -> tuple[list[np.ndarray], list[np.ndarray]]:
    if metres <= 0:
        return [], list(path)
    for number, piece in enumerate(path):
        length = _length([piece])
        if length < metres - _NOTHING_M:
            metres -= length
            continue
        if length <= metres + _NOTHING_M:
            return list(path[: number + 1]), list(path[number + 1 :])
        corner, place = _along(piece, metres)
        first = [*path[:number], np.vstack([piece[: corner + 1], place])]
        return first, [np.vstack([place, piece[corner + 1 :]]), *path[number + 1 :]]
    return list(path), []


def _along(corners: np.ndarray, metres: float) -> tuple[int, np.ndarray]:
    """The place after so many metres, and the last corner before it."""
    lengths = _earth().line_lengths(corners[:, 0], corners[:, 1])
    number = 0
    while number < len(lengths) - 1 and metres > lengths[number]:
        metres -= lengths[number]
        number += 1
    begin, end = corners[number], corners[number + 1]
    share = metres / lengths[number]
    # A degree of longitude is not everywhere as long, so half of the degrees is not quite half of the way.
    for _ in range(2):
        place = begin + (end - begin) * share
        share *= metres / max(_earth().inv(*begin[:2], *place[:2])[2], 1e-9)
    return number, begin + (end - begin) * min(share, 1.0)


def _length(path: Sequence[np.ndarray]) -> float:
    return sum(_earth().line_length(piece[:, 0], piece[:, 1]) for piece in path)


def to_plane(fix: Sequence[float] | np.ndarray, corners: np.ndarray) -> np.ndarray:
    """Metres to the east and north of a fix. Seen from there, all directions and distances are right."""
    count = len(corners)
    direction, _, far = _earth().inv(
        np.full(count, fix[0]), np.full(count, fix[1]), corners[:, 0].copy(), corners[:, 1].copy()
    )
    direction = np.radians(direction)
    return np.column_stack([far * np.sin(direction), far * np.cos(direction)])


def from_plane(fix: Sequence[float] | np.ndarray, plane: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Longitudes and latitudes of places given in metres to the east and north of a fix."""
    full = np.full(len(plane), fix[0]), np.full(len(plane), fix[1])
    longitudes, latitudes, _ = _earth().fwd(*full, np.degrees(np.arctan2(*plane.T)), np.hypot(*plane.T))
    return longitudes, latitudes


def _direction(place: np.ndarray) -> float:
    return math.degrees(math.atan2(place[0], place[1]))


def _signed(degrees: float) -> float:
    return (degrees + 180) % 360 - 180


@lru_cache(maxsize=1)
def _earth() -> Geod:
    from pyproj import Geod

    return Geod(ellps="WGS84")
