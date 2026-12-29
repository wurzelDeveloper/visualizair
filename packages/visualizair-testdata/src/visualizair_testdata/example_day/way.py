"""From the corners of a way to the movement along it.

A ``Way`` is drawn on the plane like a procedure on a chart: go there, turn with this radius, not above this height, not
faster than that. ``fly`` moves a type of aircraft along it as fast and as high as type, limits and wind allow.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import atan2, ceil, cos, hypot, inf, radians, sin, sqrt, tan

from .aircraft import Model
from .plane import Point
from .weather import true_airspeed, wind

#: In a turn there is a point for each so many degrees.
_TURN_STEP = radians(9)
#: How much of a leg the turn at one of its ends may take.
_SHARE = 0.49
_SPEED_UP, _SLOW_DOWN = 0.42, 0.38  # m/s², in the air
_TAXI = 0.5
_FASTEST_TAXI = 20.0  # m/s
_STILL = 0.8


@dataclass
class Track:
    """Where an aircraft is and when: time (s), place on the plane, height above the sea, speed over ground (m/s)."""

    t: list[float] = field(default_factory=list)
    x: list[float] = field(default_factory=list)
    y: list[float] = field(default_factory=list)
    h: list[float] = field(default_factory=list)
    v: list[float] = field(default_factory=list)
    ground: list[bool] = field(default_factory=list)
    marks: dict[str, int] = field(default_factory=dict)

    def time(self, mark: str) -> float:
        return self.t[self.marks[mark]]

    def shift(self, seconds: float) -> Track:
        self.t = [moment + seconds for moment in self.t]
        return self


@dataclass(slots=True)
class _Corner:
    x: float
    y: float
    radius: float
    top: float
    cap: float
    ground: bool
    step: float
    wait: float
    mark: str


class Way:
    def __init__(self) -> None:
        self.corners: list[_Corner] = []

    def to(
        self,
        place: Point,
        *,
        radius: float = 0.0,
        top: float,
        cap: float = inf,
        ground: bool = False,
        step: float = 500.0,
        wait: float = 0.0,
        mark: str = "",
    ) -> Way:
        """Go straight to ``place``. ``top`` is the greatest height on this leg, on the ground the elevation, and ``cap``
        the greatest indicated speed (m/s). ``wait`` seconds are spent there."""
        self.corners.append(_Corner(*place, radius, top, cap, ground, step, wait, mark))
        return self

    @property
    def end(self) -> Point:
        return self.corners[-1].x, self.corners[-1].y


def ahead(place: Point, direction: Point, forward: float, left: float = 0.0) -> Point:
    """The point so many metres forward and to the left, seen in a direction (a vector of length 1)."""
    (x, y), (dx, dy) = place, direction
    return x + dx * forward - dy * left, y + dy * forward + dx * left


def between(start: Point, end: Point) -> tuple[Point, float]:
    """Direction and distance."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    distance = hypot(dx, dy) or 1e-6
    return (dx / distance, dy / distance), distance


def _points(way: Way) -> tuple[list[Point], list[_Corner], dict[str, int]]:
    """The way in short steps, with rounded corners. Each point goes with the corner whose leg leads to it."""
    corners = way.corners
    points: list[Point] = [(corners[0].x, corners[0].y)]
    legs = [corners[0]]
    marks = {corners[0].mark: 0}
    for i in range(1, len(corners)):
        corner = corners[i]
        start, place = points[-1], (corner.x, corner.y)
        along, whole = between((corners[i - 1].x, corners[i - 1].y), place)
        cut, turn, onward = 0.0, 0.0, along
        if corner.radius and i + 1 < len(corners):
            onward, next_leg = between(place, (corners[i + 1].x, corners[i + 1].y))
            turn = atan2(
                along[0] * onward[1] - along[1] * onward[0], along[0] * onward[0] + along[1] * onward[1]
            )
            bend = tan(min(abs(turn), 3.0) / 2)
            cut = min(corner.radius * bend, _SHARE * whole, _SHARE * next_leg)
        begin = ahead(place, along, -cut)
        straight = hypot(begin[0] - start[0], begin[1] - start[1])
        steps = max(1, ceil(straight / corner.step))
        for step in range(1, steps + 1):
            share = step / steps
            points.append(
                (start[0] + (begin[0] - start[0]) * share, start[1] + (begin[1] - start[1]) * share)
            )
            legs.append(corner)
        if cut > 1.0 and abs(turn) > 0.02:
            radius = cut / tan(min(abs(turn), 3.0) / 2)
            side = 1.0 if turn > 0 else -1.0
            middle = ahead(begin, along, 0.0, side * radius)
            pieces = max(2, ceil(abs(turn) / _TURN_STEP))
            first = atan2(begin[1] - middle[1], begin[0] - middle[0])
            for piece in range(1, pieces + 1):
                angle = first + turn * piece / pieces
                points.append((middle[0] + radius * cos(angle), middle[1] + radius * sin(angle)))
                legs.append(corner)
        if corner.mark:
            marks[corner.mark] = len(points) - 1
    return points, legs, marks


def fly(
    way: Way, model: Model, *, vigor: float = 1.0, start_height: float | None = None, end_height: float = inf
) -> Track:
    """Move along the way, beginning at time 0.

    ``vigor`` is how well this aircraft climbs compared with others of its type. The heights at both ends only matter for
    those that are in the air there.
    """
    points, legs, marks = _points(way)
    n = len(points)
    steps = [0.0, *(hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:], strict=False))]
    heights = _heights(legs, steps, model, vigor, start_height, end_height)
    speeds = _speeds(legs, steps, heights, model)

    track = Track(marks=marks)
    moment, before = 0.0, 0.0
    waited = {}
    for i in range(n):
        x, y = points[i]
        leg, height, speed = legs[i], heights[i], speeds[i]
        if not leg.ground and speed > _FASTEST_TAXI and i:
            u, v = wind(height)
            dx, dy = x - points[i - 1][0], y - points[i - 1][1]
            step = steps[i] or 1e-6
            along, across = (u * dx + v * dy) / step, (u * dy - v * dx) / step
            speed = max(5.0, along + sqrt(max(1.0, speed * speed - across * across)))
        if i:
            moment += 2 * steps[i] / (speed + before)
        waited[i] = len(track.t)
        waits = (0.0, leg.wait) if leg.wait and (i + 1 == n or legs[i + 1] is not leg) else (0.0,)
        for wait in waits:
            moment += wait
            track.t.append(moment)
            track.x.append(x)
            track.y.append(y)
            track.h.append(height)
            track.v.append(0.0 if len(waits) > 1 else speed)
            track.ground.append(leg.ground)
        before = speed
    track.marks = {mark: waited[i] for mark, i in marks.items()}
    return track


def _heights(
    legs: list[_Corner],
    steps: list[float],
    model: Model,
    vigor: float,
    start_height: float | None,
    end_height: float,
) -> list[float]:
    """As high as the limits allow, but nowhere steeper than the aircraft climbs or sinks."""
    gradients = model.gradients
    height = legs[0].top if start_height is None else min(start_height, legs[0].top)
    heights = [height]
    for leg, step in zip(legs[1:], steps[1:], strict=True):
        if leg.ground:
            height = leg.top
        else:
            height = min(leg.top, height + step * vigor * gradients[int(height / 250) if height > 0 else 0])
        heights.append(height)
    heights[-1] = height = min(height, end_height)
    for i in range(len(legs) - 2, -1, -1):
        if legs[i].ground:
            height = legs[i].top
        else:
            height = min(heights[i], height + steps[i + 1] * model.descent)
            heights[i] = height
    return heights


def _speeds(legs: list[_Corner], steps: list[float], heights: list[float], model: Model) -> list[float]:
    """True airspeeds: as fast as the limits allow, with possible changes from one point to the next."""
    usual = model.speeds
    speeds = []
    n = len(legs)
    for i, leg in enumerate(legs):
        if leg.wait and (i + 1 == n or legs[i + 1] is not leg):
            speeds.append(_STILL)
        elif leg.ground:
            speeds.append(leg.cap)
        else:
            height = heights[i]
            speeds.append(min(usual[int(height / 250) if height > 0 else 0], true_airspeed(leg.cap, height)))
    for i in range(1, n):
        if legs[i].ground:
            change = model.takeoff_ms2 if legs[i].cap > _FASTEST_TAXI else _TAXI
        else:
            change = _SPEED_UP
        fastest = sqrt(speeds[i - 1] ** 2 + 2 * change * steps[i])
        if speeds[i] > fastest:
            speeds[i] = fastest
    for i in range(n - 2, -1, -1):
        if legs[i + 1].ground:
            change = model.landing_ms2 if legs[i + 1].cap > _FASTEST_TAXI else _TAXI
        else:
            change = _SLOW_DOWN
        fastest = sqrt(speeds[i + 1] ** 2 + 2 * change * steps[i + 1])
        if speeds[i] > fastest:
            speeds[i] = fastest
    return speeds
