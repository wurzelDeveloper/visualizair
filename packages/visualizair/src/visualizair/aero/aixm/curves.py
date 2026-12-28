"""Lines of AIXM: arcs, circles and geodesics on the WGS84 ellipsoid, and how the pieces of a ring fit together.

Three things make these shapes right:

1. An arc runs from its start angle to its end angle, clockwise from true north if the end is larger. The sign counts:
   nothing is taken modulo 360 degrees.
2. The calculated end of an arc lies some metres beside the published corner that it should meet. The published one stays.
3. A reference to a border means the whole border. The piece between the two neighbouring curves has to be cut out.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
from pyproj import Geod

#: Longitude and latitude in degrees.
Position = tuple[float, float]

WGS84 = Geod(ellps="WGS84")
_RADIUS_M = 6_371_000.0
#: Arcs and long lines may differ from the true curve by this much, and small arcs by a thousandth of their radius.
MAX_ERROR_M = 9.5
_RELATIVE_ERROR = 0.001
#: Ends of two curves closer than this are the same corner. The largest distance seen in the UK file is 53 m.
SAME_CORNER_M = 100.0
#: More points than this on one line are only possible beside a pole.
_MAX_STEPS = 1000


@dataclass
class Piece:
    """A part of a ring: a line, an arc, or a reference to a border."""

    points: list[Position]
    #: The first and the last point were calculated here, not published.
    calculated: bool = False
    #: The name of a border instead of points.
    border: str | None = None


@dataclass
class Joined:
    """A closed ring, or a line, made of pieces."""

    points: list[Position]
    #: The largest distance between two pieces that had to be bridged by a straight line, and where it is.
    gap_m: float = 0.0
    gap_at: Position | None = None


def distance(a: Position, b: Position) -> float:
    return WGS84.inv(*a, *b)[2]


def arc(center: Position, radius_m: float, start: float, end: float) -> Piece:
    """Angles in degrees from true north, clockwise if ``end`` is larger than ``start``."""
    if not (0 < radius_m < 5_000_000) or not all(map(math.isfinite, (start, end))) or abs(end - start) > 720:
        raise ValueError(
            f"an arc with radius {radius_m:g} m from {start:g} to {end:g} degrees is not possible"
        )
    error = min(MAX_ERROR_M, radius_m * _RELATIVE_ERROR)
    # Straight lines in longitude and latitude bend away from the shortest ones, which matters near the poles.
    bend = 1 + math.tan(math.radians(min(abs(center[1]), 89))) * radius_m / _RADIUS_M
    step = 2 * math.degrees(math.acos(1 - error / bend / radius_m))
    count = max(1, math.ceil(abs(end - start) / step)) + 1
    angles = np.linspace(start, end, count)
    x, y, _ = WGS84.fwd(
        np.full(count, center[0]), np.full(count, center[1]), angles, np.full(count, radius_m)
    )
    return Piece(list(zip(x.tolist(), y.tolist(), strict=True)), calculated=True)


def circle(center: Position, radius_m: float) -> Piece:
    piece = arc(center, radius_m, 0, 360)
    piece.points[-1] = piece.points[0]
    return piece


def geodesic(corners: Sequence[Position]) -> Piece:
    """The shortest lines between corners. On the map they are bent, so the long ones get points in between."""
    points = [corners[0]]
    for a, b in pairwise(corners):
        steps = _steps(a, b)
        if steps > 1:
            points += WGS84.npts(*a, *b, steps - 1)
        points.append(b)
    return Piece(points)


def _steps(a: Position, b: Position) -> int:
    """How many straight lines in longitude and latitude stay within the allowed error of the geodesic.

    In the middle, both are apart by about tan(latitude) * dx * sqrt(dx² + 4 dy²) / 8R, with dx to the east and dy to the
    north. With n lines the error is n² times smaller.
    """
    lat = math.radians(max(abs(a[1]), abs(b[1])))
    dx = math.radians(abs(_turn(b[0] - a[0]))) * math.cos(math.radians((a[1] + b[1]) / 2)) * _RADIUS_M
    dy = math.radians(b[1] - a[1]) * _RADIUS_M
    error = math.tan(min(lat, 1.57)) * dx * math.hypot(dx, 2 * dy) / (8 * _RADIUS_M)
    return min(_MAX_STEPS, math.ceil(math.sqrt(error / MAX_ERROR_M))) if error > MAX_ERROR_M else 1


def _turn(degrees: float) -> float:
    """A difference of longitudes the short way round."""
    return (degrees + 180) % 360 - 180


def join(pieces: Sequence[Piece], closed: bool) -> Joined:
    """Puts pieces without references one after the other."""
    joined = Joined([])
    points = joined.points
    calculated = False
    for piece in pieces:
        new = piece.points
        if points:
            new = _meet(joined, points, calculated, new, piece.calculated)
        points += new
        calculated = piece.calculated
    if closed and len(points) > 2 and points[0] != points[-1]:
        apart = distance(points[-1], points[0])
        if apart > SAME_CORNER_M:
            _bridge(joined, apart, points[-1])
        elif calculated:
            points.pop()
        elif pieces[0].calculated:
            points.pop(0)
        if points[-1] != points[0]:
            points.append(points[0])
    return joined


def _meet(
    joined: Joined, points: list[Position], calculated: bool, new: list[Position], new_calculated: bool
) -> list[Position]:
    """Removes what is double where two pieces meet, from ``points`` or from what is returned."""
    apart = distance(points[-1], new[0])
    if apart > SAME_CORNER_M:
        _bridge(joined, apart, points[-1])
    elif apart == 0 or new_calculated:
        return new[1:]
    elif calculated and len(points) > 1:
        points.pop()
    return new


def _bridge(joined: Joined, apart: float, at: Position) -> None:
    if apart > joined.gap_m:
        joined.gap_m, joined.gap_at = apart, at


# ---------------------------------------------------------------- borders


@dataclass(frozen=True)
class _Place:
    """A place on a line: the number of the corner before it, and how far it is to the next one, 0 to 1."""

    corner: int
    share: float
    point: Position
    apart_m: float


def cut(border: Sequence[Position], start: Position, end: Position) -> Piece:
    """The piece of a border from the place nearest to ``start`` to the one nearest to ``end``, in this direction.

    Of a border that is closed, such as the coast of an island, it is the shorter of the two ways round.
    """
    line = np.asarray(border, dtype=float)
    a, b = _nearest(line, start), _nearest(line, end)
    way = _between(border, a, b)
    if len(border) > 3 and border[0] == border[-1]:
        ring = list(border[:-1])
        first, last = (a, b) if (a.corner, a.share) <= (b.corner, b.share) else (b, a)
        around = [first.point, *ring[first.corner :: -1], *ring[: last.corner : -1], last.point]
        around = around if first is a else around[::-1]
        way = min(way, around, key=_length)
    return Piece(way, calculated=True)


def _between(border: Sequence[Position], a: _Place, b: _Place) -> list[Position]:
    if (a.corner, a.share) <= (b.corner, b.share):
        inner = list(border[a.corner + 1 : b.corner + 1])
    else:
        inner = list(border[b.corner + 1 : a.corner + 1])[::-1]
    points = [a.point, *inner, b.point]
    return [points[0], *(new for old, new in pairwise(points) if new != old)]


def _length(points: Sequence[Position]) -> float:
    x, y = zip(*points, strict=True)
    return WGS84.line_length(x, y)


def _nearest(line: np.ndarray, point: Position) -> _Place:
    """In a flat picture around the point, which is exact where it matters: close to it."""
    scale = math.cos(math.radians(point[1]))
    x = ((line[:, 0] - point[0] + 180) % 360 - 180) * scale
    y = line[:, 1] - point[1]
    dx, dy = np.diff(x), np.diff(y)
    length = dx * dx + dy * dy
    share = np.clip(-(x[:-1] * dx + y[:-1] * dy) / np.where(length > 0, length, 1), 0, 1)
    square = (x[:-1] + share * dx) ** 2 + (y[:-1] + share * dy) ** 2
    corner = int(np.argmin(square))
    at = float(share[corner])
    (x0, y0), (x1, y1) = line[corner].tolist(), line[corner + 1].tolist()
    found = (x0 + at * _turn(x1 - x0), y0 + at * (y1 - y0))
    return _Place(corner, at, found, distance(found, point))


def junction(a: Sequence[Position], b: Sequence[Position]) -> Position:
    """Where two borders meet: the end of one that is nearest to the other."""
    ends = [_nearest(np.asarray(b, dtype=float), a[i]) for i in (0, -1)]
    ends += [_nearest(np.asarray(a, dtype=float), b[i]) for i in (0, -1)]
    return min(ends, key=lambda place: place.apart_m).point


def close(pieces: Sequence[Piece], borders: dict[str, list[Position]]) -> Joined:
    """The ring made of pieces, with each reference replaced by its part of the border. ``KeyError`` names a missing one."""
    pieces = _once(pieces)
    lines = [borders[piece.border] if piece.border else piece.points for piece in pieces]
    parts = []
    for i, piece in enumerate(pieces):
        if not piece.border:
            parts.append(piece)
        elif len(pieces) == 1:
            parts.append(Piece(lines[i]))
        else:
            before, after = i - 1, (i + 1) % len(pieces)
            start = junction(lines[before], lines[i]) if pieces[before].border else lines[before][-1]
            end = junction(lines[i], lines[after]) if pieces[after].border else lines[after][0]
            parts.append(cut(lines[i], start, end))
    return join(parts, closed=True)


def _once(pieces: Sequence[Piece]) -> list[Piece]:
    """References to one border that follow each other mean it once. Germany lists it again for each corner on it."""
    kept = [
        piece
        for i, piece in enumerate(pieces)
        if not piece.border or i == 0 or piece.border != pieces[i - 1].border
    ]
    while len(kept) > 1 and kept[0].border and kept[0].border == kept[-1].border:
        kept.pop()
    return kept
