"""A flat map of the region, in metres, with true angles: Lambert's conformal conic projection of a sphere.

Ways are drawn on it with plain geometry. Its scale is right to 0.1 %, so speeds fit the positions, and north is turned by
at most 3 degrees, which ``Plane.north`` tells.
"""

from __future__ import annotations

from collections.abc import Sequence
from math import asin, atan, atan2, cos, degrees, hypot, log, pi, radians, sin, sqrt, tan

EARTH_RADIUS_M = 6_371_008.8
Point = tuple[float, float]

_LON = 11.25
_LAT_1, _LAT_2, _LAT_0 = map(radians, (51.4, 54.1, 52.75))


def _half(latitude: float) -> float:
    return tan(pi / 4 + latitude / 2)


_N = log(cos(_LAT_1) / cos(_LAT_2)) / log(_half(_LAT_2) / _half(_LAT_1))
_F = EARTH_RADIUS_M * cos(_LAT_1) * _half(_LAT_1) ** _N / _N
_RHO_0 = _F / _half(_LAT_0) ** _N


def to_plane(latitude: float, longitude: float) -> Point:
    rho = _F / _half(radians(latitude)) ** _N
    angle = _N * radians(longitude - _LON)
    return rho * sin(angle), _RHO_0 - rho * cos(angle)


def to_earth(x: float, y: float) -> tuple[float, float]:
    """Latitude and longitude."""
    up = _RHO_0 - y
    latitude = 2 * atan((_F / hypot(x, up)) ** (1 / _N)) - pi / 2
    return degrees(latitude), _LON + degrees(atan2(x, up)) / _N


def north(x: float, y: float) -> float:
    """What has to be added to an angle on the plane to get a true direction, in degrees."""
    return degrees(atan2(x, _RHO_0 - y))


def great_circle(start: Sequence[float], end: Sequence[float], steps: int) -> tuple[list[Point], float]:
    """Points (latitude, longitude) on the shortest way between two places, and its length in metres."""
    (lat1, lon1), (lat2, lon2) = (map(radians, place) for place in (start, end))
    a = (cos(lat1) * cos(lon1), cos(lat1) * sin(lon1), sin(lat1))
    b = (cos(lat2) * cos(lon2), cos(lat2) * sin(lon2), sin(lat2))
    chord = sqrt(sum((p - q) ** 2 for p, q in zip(a, b, strict=True)))
    angle = 2 * asin(min(1.0, chord / 2))
    points = []
    for step in range(steps + 1):
        share = step / steps
        p, q = sin((1 - share) * angle) / sin(angle), sin(share * angle) / sin(angle)
        x, y, z = (p * u + q * v for u, v in zip(a, b, strict=True))
        points.append((degrees(asin(max(-1.0, min(1.0, z)))), degrees(atan2(y, x))))
    return points, angle * EARTH_RADIUS_M
