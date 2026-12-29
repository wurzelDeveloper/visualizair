"""Heights along the way of a procedure, for drawing it in three dimensions.

What is published are heights at some fixes, often only a lowest one. What is between them, and what they mean for the way
of an aircraft, is assumed here, so the result is good for a picture and not for a calculation:

- Heights that the path itself has are taken as they are. The heights of such a leg are then not used.
- Otherwise the height at the end of a leg is the lower one. An aircraft that has to be at or above 5000 ft is drawn at
  5000 ft, wherever it really is.
- Heights without a rule are calculated by the publisher from the gradient that the procedure is designed for, usually
  3.3 % for departures and 2.5 % for missed approaches. So there they are the lowest climb and not a forecast.
- "At or below" says how high an aircraft may be, not how high it is. Between two other known heights, the way only stays
  below it, and above the lower height if there is one, too. Only where no other height is known farther on, it is drawn
  at that lower height, or else at the upper one.
- A height far away from those before and after it, which no aircraft could fly, is a mistake of the publisher. It is not
  used, and the leg is marked as doubtful.
- Between two known heights the way climbs or descends evenly. Before the first and after the last one it is level.
- A hold is level, at the height at which the way comes to it. Its published height is the lowest one for waiting there: it
  would let the way go down and up again, so it counts only if no other height is known for that fix.
- A part that begins where another part of the same procedure ends begins at the height of that end.
- A departure whose first height is not known begins at the elevation of the airport.
- A height above ground is drawn as if the ground was at sea level, and a flight level as if the pressure was the standard
  one, like those of airspaces.
- If nothing is known, there is no height: the way is then drawn on the ground.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

#: Two places that are closer than this are the same, metres. Coordinates of one fix can differ between files.
SAME_PLACE_M = 200.0
#: A departure that begins farther away than this from the airport does not begin on the ground.
_AT_AIRPORT_M = 10_000.0
_EARTH_M = 6_371_008.8
#: A height is doubtful if it differs from the ones before and after it by more than this, metres, and the way to and from
#: it is steeper than ``_STEEP``. For the first and the last height there is only one to compare with: ``_VERY_STEEP``.
#: Germany has real departures that climb 1,700 m at 16 %. Its two mistakes need 14 % down and 20 % up, and 37 %.
_ODD_M = 1000.0
_STEEP = 0.12
_VERY_STEEP = 0.30


@dataclass
class Way:
    """A leg as far as heights go."""

    #: Longitude, latitude and height of each corner; NaN where the path has no height. Empty: it has no path.
    corners: np.ndarray
    #: The height at the end in metres, None if it is not known.
    height: float | None = None
    #: Longitude and latitude of the end. Only used for a leg without a path.
    position: tuple[float, float] | None = None
    #: It is a hold at the end of the leg before.
    hold: bool = False
    #: "At or below": how low and how high it may be at the end. ``height`` counts only if no other one is known farther on.
    between: tuple[float, float] | None = None
    #: Filled in by ``draw``: the height at each corner, and those at both ends. None if nothing is known.
    heights: np.ndarray | None = field(default=None, init=False)
    start: float | None = field(default=None, init=False)
    end: float | None = field(default=None, init=False)
    #: ``height`` cannot be right, so it has not been used.
    doubtful: bool = field(default=False, init=False)


def draw(parts: Sequence[Sequence[Way]], grounds: Mapping[int, float]) -> None:
    """Fills in the heights of all parts of one procedure.

    ``grounds``: number of a part -> the height that it begins with if nothing else says it.
    """
    lines = [_Line(part) for part in parts]
    if not grounds and not any(line.knows_something for line in lines):
        return
    before = _parts_before(lines)
    waiting = set(range(len(lines)))
    while waiting:
        # Those that wait for nobody. If there are none, they go round in a circle, and one of them has to begin.
        ready = [number for number in sorted(waiting) if waiting.isdisjoint(before[number])]
        for number in ready or [min(waiting)]:
            line = lines[number]
            ends = (lines[other].last for other in before[number])
            start = next((end for end in ends if end is not None), grounds.get(number))
            if line.needs_start and start is not None:
                line.begin(start)
            line.finish()
            waiting.discard(number)


def _parts_before(lines: Sequence[_Line]) -> list[list[int]]:
    """For each part that needs it: the other ones that end where it begins."""
    numbers = [number for number, line in enumerate(lines) if len(line.corners)]
    ends = np.array([lines[number].corners[-1] for number in numbers]).reshape(-1, 3)
    before: list[list[int]] = [[] for _ in lines]
    for number, line in enumerate(lines):
        if line.needs_start:
            near = np.flatnonzero(distances(ends, line.corners[0]) <= SAME_PLACE_M)
            before[number] = [numbers[one] for one in near if numbers[one] != number]
    return before


class _Line:
    """The legs of one part, joined to one line. Where a leg has no path, it goes straight to the next place."""

    def __init__(self, legs: Sequence[Way]):
        self._legs = legs
        pieces: list[np.ndarray] = []
        #: First and last corner of each leg in ``corners``; -1 if it has no place.
        self._reach: list[tuple[int, int]] = []
        count = 0
        #: Number of a hold in ``legs`` -> the corner where it is.
        self._holds: dict[int, int] = {}
        for number, leg in enumerate(legs):
            if leg.hold:
                self._holds[number] = max(count - 1, 0)
            piece = np.empty((0, 3)) if leg.hold else leg.corners
            if not leg.hold and not len(piece) and leg.position:
                piece = np.array([[*leg.position, np.nan]])
            self._reach.append((count, count + len(piece) - 1) if len(piece) else (-1, -1))
            pieces.append(piece)
            count += len(piece)
        self.corners = np.concatenate(pieces) if count else np.empty((0, 3))
        self._along = np.concatenate([[0.0], np.cumsum(steps(self.corners))]) if count else np.empty(0)
        self._known = self.corners[:, 2].copy()
        #: Corner -> the leg whose height is known there, or only how high it may be.
        self._given: dict[int, Way] = {}
        self._loose: dict[int, Way] = {}
        for leg, (_, last) in zip(legs, self._reach, strict=True):
            own = len(leg.corners) and np.isfinite(leg.corners[:, 2]).any()
            if last < 0 or leg.height is None or own:
                continue
            if leg.between:
                self._loose[last] = leg
            else:
                self._known[last] = leg.height
                self._given[last] = leg
        for number, corner in self._holds.items():
            height = legs[number].height
            if count and np.isnan(self._known[corner]) and corner not in self._loose and height is not None:
                self._known[corner] = height
        self.last: float | None = None

    @property
    def knows_something(self) -> bool:
        return bool(np.isfinite(self._known).any()) or any(leg.height is not None for leg in self._legs)

    @property
    def needs_start(self) -> bool:
        if not len(self.corners):
            return False
        at_start = self._along <= self._along[0]
        return not np.isfinite(self._known[at_start]).any()

    def begin(self, height: float) -> None:
        self._known[0] = height

    def finish(self) -> None:
        drawn = self._drawn()
        if drawn is not None:
            self.last = float(drawn[-1])
            for leg, (first, last) in zip(self._legs, self._reach, strict=True):
                if last < 0:
                    continue
                leg.start, leg.end = float(drawn[first]), float(drawn[last])
                if len(leg.corners):
                    leg.heights = drawn[first : last + 1]
        for number, corner in self._holds.items():
            hold = self._legs[number]
            height = hold.height if drawn is None else float(drawn[corner])
            hold.start = hold.end = height
            if height is not None and len(hold.corners):
                own = hold.corners[:, 2]
                hold.heights = np.where(np.isfinite(own), own, height)

    def _drawn(self) -> np.ndarray | None:
        """The height at each corner."""
        self._leave_out_doubtful()
        loose = sorted(corner for corner in self._loose if np.isnan(self._known[corner]))
        known = np.flatnonzero(np.isfinite(self._known))
        # Before the first and after the last known height, these are all there is.
        if loose and (not len(known) or loose[0] < known[0]):
            self._known[loose[0]] = self._loose[loose[0]].height
        if loose and (not len(known) or loose[-1] > known[-1]):
            self._known[loose[-1]] = self._loose[loose[-1]].height
        if not np.isfinite(self._known).any():
            return None
        drawn = self._even()
        for corner in loose:
            low, high = self._loose[corner].between
            if np.isnan(self._known[corner]) and not low <= drawn[corner] <= high:
                self._known[corner] = min(max(drawn[corner], low), high)
                drawn = self._even()
        return drawn

    def _even(self) -> np.ndarray:
        """Straight between the known heights."""
        corners = self._corners_with_height()
        drawn = np.interp(self._along, self._along[corners], self._known[corners])
        known = np.isfinite(self._known)
        drawn[known] = self._known[known]
        return drawn

    def _corners_with_height(self) -> np.ndarray:
        """Several heights at one place, such as the end of a leg and the fix that the next one begins with: the last
        counts."""
        known = np.flatnonzero(np.isfinite(self._known))
        return known[np.diff(self._along[known], append=np.inf) > 0]

    def _leave_out_doubtful(self) -> None:
        """One after the other, because beside a wrong height the right ones look odd, too."""
        while (corner := self._doubtful()) is not None:
            self._given.pop(corner).doubtful = True
            self._known[corner] = np.nan

    def _doubtful(self) -> int | None:
        corners = self._corners_with_height()
        if len(corners) < 3:  # one of two is wrong, but nobody knows which
            return None
        apart = np.diff(self._known[corners])
        slopes = np.abs(apart) / np.diff(self._along[corners])
        far = np.abs(apart) > _ODD_M
        steep = far & (slopes > _STEEP)
        peaks = steep[:-1] & steep[1:] & (np.sign(apart[:-1]) != np.sign(apart[1:]))
        ends = far[[0, -1]] & (slopes[[0, -1]] > _VERY_STEEP)
        found = [*corners[1:-1][peaks], *corners[[0, -1]][ends]]
        return next((int(corner) for corner in found if int(corner) in self._given), None)


def steps(corners: np.ndarray) -> np.ndarray:
    """Metres from each corner to the next one."""
    if len(corners) < 2:
        return np.empty(0)
    longitude, latitude = np.radians(corners[:, 0]), np.radians(corners[:, 1])
    across = np.sin(np.diff(longitude) / 2) ** 2 * np.cos(latitude[1:]) * np.cos(latitude[:-1])
    half = np.sin(np.diff(latitude) / 2) ** 2 + across
    return 2 * _EARTH_M * np.arcsin(np.sqrt(np.clip(half, 0, 1)))


def distance(first: Sequence[float] | np.ndarray, second: Sequence[float] | np.ndarray) -> float:
    """Metres between two places."""
    return float(distances(np.array([first], float), second)[0])


def distances(corners: np.ndarray, place: Sequence[float] | np.ndarray) -> np.ndarray:
    """Metres from each corner to a place."""
    longitude, latitude = np.radians(corners[:, 0]), np.radians(corners[:, 1])
    x, y = np.radians(place[0]), np.radians(place[1])
    half = np.sin((latitude - y) / 2) ** 2 + np.sin((longitude - x) / 2) ** 2 * np.cos(latitude) * np.cos(y)
    return 2 * _EARTH_M * np.arcsin(np.sqrt(np.clip(half, 0, 1)))


def elevation(airport: str | None, place: Sequence[float] | np.ndarray) -> float | None:
    """That of the airport, if it is known and the place is there."""
    found = _airports().get(airport) if airport else None
    if found is None or distance(found[:2], place) > _AT_AIRPORT_M:
        return None
    return found[2]


@lru_cache(maxsize=1)
def _airports() -> dict[str, tuple[float, float, float]]:
    import pyarrow.parquet as pq

    from ..airports import FILE

    names = ("airport", "longitude", "latitude", "elevation_m")
    columns = pq.read_table(FILE, columns=list(names)).to_pydict()
    rows = zip(*(columns[name] for name in names), strict=True)
    return {code: (x, y, round(height, 2)) for code, x, y, height in rows if None not in (x, y, height)}
