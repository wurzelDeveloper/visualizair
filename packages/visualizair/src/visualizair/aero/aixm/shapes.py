"""GML geometry in AIXM: from the XML of a surface or a border to the pieces that ``curves`` puts together."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise

from . import codes, curves
from .curves import Piece, Position
from .xml import Node

#: Systems of degrees on ellipsoids that differ from WGS84 by less than a few metres, with their order of axes.
_LATITUDE_FIRST = re.compile(
    r"(?:EPSG:[\w.]*:|EPSG/0/|epsg\.xml#|EPSG:)(?:4326|4258|4269|4979|4937)$", re.IGNORECASE
)
_LONGITUDE_FIRST = re.compile(r"CRS:?[\w.]*:?/?(?:1\.3/)?CRS84h?$|CRS84h?$", re.IGNORECASE)


@dataclass
class Patch:
    """One polygon: a ring outside and any number of holes."""

    outside: list[Piece]
    holes: list[list[Piece]]


def surface(node: Node | None) -> list[Patch]:
    """The polygons of a ``Surface``. An empty list if it has none, as in the UK where the shape is that of another one."""
    given = next(iter(node.children()), None) if node else None
    if given is None:
        return []
    if given.name not in ("Surface", "ElevatedSurface"):
        raise ValueError(f"a shape of type {given.name} is not read")
    patches = []
    for patch in (
        patch
        for name in ("patches", "polygonPatches")
        for part in given.all(name)
        for patch in part.children()
    ):
        if patch.name not in ("PolygonPatch", "Rectangle"):
            raise ValueError(f"a surface of type {patch.name} is not read")
        outside = patch.one("exterior")
        if outside is None:
            raise ValueError("a surface has no outer ring")
        patches.append(Patch(_ring(outside), [_ring(hole) for hole in patch.all("interior")]))
    return patches


def _ring(node: Node) -> list[Piece]:
    for ring in node.children():
        if ring.name == "LinearRing":
            return [Piece(_positions(ring))]
        if ring.name == "Ring":
            return [piece for member in ring.all("curveMember") for piece in _member(member)]
        raise ValueError(f"a ring of type {ring.name} is not read")
    raise ValueError("a ring is empty")


def line(node: Node | None) -> list[Position]:
    """The points of a border."""
    pieces = _member(node) if node else []
    if not pieces or any(piece.border for piece in pieces):
        raise ValueError("a border has no line of its own")
    points = curves.join(pieces, closed=False).points
    if len(points) < 2:
        raise ValueError("a border has fewer than two points")
    return points


def track(node: Node | None) -> list[Position]:
    """The points of a line that is flown, in its direction. An empty list if there is none, or only one place."""
    pieces = _member(node) if node else []
    if any(piece.border for piece in pieces):
        raise ValueError("it is a reference to another line")
    points = curves.join(pieces, closed=False).points
    points = [*points[:1], *(new for old, new in pairwise(points) if new != old)]
    return points if len(points) > 1 else []


def _member(node: Node) -> list[Piece]:
    if node.href:
        return [Piece([], border=node.href)]
    pieces = []
    for curve in node.children():
        if curve.name == "OrientableCurve":
            inner = curve.one("baseCurve")
            found = _member(inner) if inner else []
            if curve.attribute("orientation") == "-":
                found = [Piece(piece.points[::-1], piece.calculated, piece.border) for piece in found[::-1]]
            pieces += found
        elif curve.name == "CompositeCurve":
            pieces += [piece for member in curve.all("curveMember") for piece in _member(member)]
        elif curve.name == "LineString":
            pieces.append(Piece(_positions(curve)))
        elif curve.name in ("Curve", "ElevatedCurve"):
            pieces += [_segment(segment) for given in curve.all("segments") for segment in given.children()]
        else:
            raise ValueError(f"a line of type {curve.name} is not read")
    return pieces


def _segment(node: Node) -> Piece:
    if node.name in ("GeodesicString", "Geodesic"):
        return curves.geodesic(_positions(node))
    if node.name == "LineStringSegment":
        # Straight in longitude and latitude: this is how borders "along the parallel" are written.
        return Piece(_positions(node))
    if node.name in ("ArcByCenterPoint", "CircleByCenterPoint"):
        if _longitude_first(node.inherited("srsName")):
            raise ValueError("an arc in CRS84, where the meaning of its angles is not clear")
        centre = _positions(node)[0]
        radius = _length(node.one("radius"))
        if node.name == "CircleByCenterPoint":
            return curves.circle(centre, radius)
        return curves.arc(centre, radius, _angle(node.one("startAngle")), _angle(node.one("endAngle")))
    raise ValueError(f"a curve of type {node.name} is not read")


def _length(node: Node | None) -> float:
    unit = node.attribute("uom") if node else None
    if node is None or unit not in codes.LENGTHS_M:
        raise ValueError(f"the unit of a radius is {unit or 'missing'}")
    return float(node.value or "nan") * codes.LENGTHS_M[unit]


def _angle(node: Node | None) -> float:
    unit = node.attribute("uom") if node else None
    if node is None or unit != "deg":
        raise ValueError(f"the unit of an angle is {unit or 'missing'}")
    return float(node.value or "nan")


# ---------------------------------------------------------------- positions


def position(node: Node | None) -> Position | None:
    """Of a ``Point`` or an ``ElevatedPoint``."""
    given = next(iter(node.children()), None) if node else None
    return _positions(given)[0] if given else None


def _positions(node: Node) -> list[Position]:
    """All positions in an element: ``pos``, ``posList`` or points of their own, in the order of the file."""
    found: list[Position] = []
    for child in node.children():
        if child.name in ("pos", "posList", "coordinates"):
            found += _numbers(child)
        elif child.name in ("pointProperty", "pointRep"):
            if child.href:
                raise ValueError("a corner is a reference to a point, which is not read yet")
            for point in child.children():
                found += _numbers(point.one("pos"))
    if not found:
        raise ValueError(f"{node.name} has no position")
    return found


def _numbers(node: Node | None) -> list[Position]:
    if node is None or node.name == "coordinates":
        raise ValueError("a position is written in a way that is not read")
    values = [float(value) for value in (node.element.text or "").split()]
    size = int(node.attribute("srsDimension") or (2 if len(values) != 3 else 3))
    if size not in (2, 3) or not values or len(values) % size:
        raise ValueError(f"{len(values)} numbers do not make positions")
    first, second = values[::size], values[1::size]
    longitudes, latitudes = (
        (first, second) if _longitude_first(node.inherited("srsName")) else (second, first)
    )
    for longitude, latitude in zip(longitudes, latitudes, strict=True):
        if not (-90 <= latitude <= 90 and -360 <= longitude <= 360):
            raise ValueError(f"latitude {latitude:g}, longitude {longitude:g} is not on the earth")
    return list(zip(longitudes, latitudes, strict=True))


def _longitude_first(name: str | None) -> bool:
    """Which number comes first. Without a name it is latitude, as in EPSG:4326, which AIXM recommends."""
    if name is None or _LATITUDE_FIRST.search(name):
        return False
    if _LONGITUDE_FIRST.search(name):
        return True
    raise ValueError(f"the coordinate system {name} is not read")
