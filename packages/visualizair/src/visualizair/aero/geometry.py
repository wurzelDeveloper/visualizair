"""Shapes as the map and the search need them: valid, 2D, cut at 180 degrees, outer rings counter-clockwise.

Arcs, circles and borders are matters of the reader that knows them.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import shapely
from shapely.affinity import translate
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry

#: A repair that changes the area by more than this share is a warning, a smaller one only a note.
AREA_CHANGE = 0.01
#: Steps between two corners that are longer than this go the other way round the earth.
_HALF_TURN = 180.0


class ShapeError(ValueError):
    """There is no area that could be shown. The first argument is the code of the issue, the second the explanation."""


def clean(geometry: BaseGeometry | None) -> tuple[BaseGeometry, list[tuple[str, str, str]]]:
    """The shape ready for the map, and what had to be done: severity, code and explanation."""
    if geometry is None or geometry.is_empty:
        raise ShapeError("no_shape", "it has no shape")
    if geometry.geom_type not in ("Polygon", "MultiPolygon"):
        raise ShapeError("no_area", f"it is a {geometry.geom_type}, not an area")
    geometry = shapely.force_2d(geometry)
    corners = shapely.get_coordinates(geometry)
    if (
        not np.isfinite(corners).all()
        or np.abs(corners[:, 1]).max() > 90
        or np.abs(corners[:, 0]).max() > 360
    ):
        raise ShapeError("impossible_position", "a corner is not on the earth")

    done = []
    polygons = [_unwrapped(polygon) for polygon in shapely.get_parts(geometry)]
    whole = MultiPolygon(polygons) if len(polygons) > 1 else polygons[0]
    if not whole.is_valid:
        whole, change = _repaired(whole)
        severity, code = ("warning", "shape_changed") if change > AREA_CHANGE else ("info", "shape_repaired")
        done.append(
            (severity, code, f"its border crosses itself; the repair changed the area by {change:.2%}")
        )
    west, _, east, _ = whole.bounds
    if west < -180 or east > 180:
        whole = _cut(whole)
        done.append(("info", "cut_at_180", "it crosses 180 degrees and is stored in pieces"))
    whole = shapely.remove_repeated_points(whole)
    if whole.is_empty or whole.area == 0:
        raise ShapeError("no_area", "its corners enclose no area")
    return shapely.orient_polygons(whole), done


def _unwrapped(polygon: Polygon) -> Polygon:
    """Longitudes run on over 180 degrees, so that a shape there is in one piece. Around a pole it is closed along it."""
    outer = _run_on(np.asarray(polygon.exterior.coords))
    turn = outer[-1, 0] - outer[0, 0]
    if abs(turn) > _HALF_TURN:
        pole = 90.0 if outer[:, 1].mean() > 0 else -90.0
        outer = np.vstack([outer, [outer[-1, 0], pole], [outer[0, 0], pole]])
    centre = outer[:, 0].mean()
    return Polygon(outer, [_near(_run_on(np.asarray(hole.coords)), centre) for hole in polygon.interiors])


def _run_on(ring: np.ndarray) -> np.ndarray:
    steps = np.diff(ring[:, 0])
    jumps = np.where(steps > _HALF_TURN, -360.0, 0.0) + np.where(steps < -_HALF_TURN, 360.0, 0.0)
    if not jumps.any():
        return ring
    ring = ring.copy()
    ring[1:, 0] += np.cumsum(jumps)
    return ring


def _near(ring: np.ndarray, longitude: float) -> np.ndarray:
    """A hole on the same turn of the earth as the shape around it."""
    turns = round((longitude - ring[:, 0].mean()) / 360)
    return ring + [360.0 * turns, 0.0] if turns else ring


def _repaired(shape: BaseGeometry) -> tuple[BaseGeometry, float]:
    before = _enclosed(shape)
    shape = shapely.make_valid(shape, method="structure", keep_collapsed=False)
    parts = [part for part in shapely.get_parts(shape) if part.geom_type == "Polygon"]
    if not parts:
        raise ShapeError("no_area", "its corners enclose no area")
    shape = MultiPolygon(parts) if len(parts) > 1 else parts[0]
    return shape, abs(shape.area - before) / before if before else 1.0


def _enclosed(shape: BaseGeometry) -> float:
    """Area by the corners alone, which also works for a border that crosses itself."""
    return sum(
        abs(_shoelace(polygon.exterior)) - sum(abs(_shoelace(hole)) for hole in polygon.interiors)
        for polygon in shapely.get_parts(shape)
    )


def _shoelace(ring: BaseGeometry) -> float:
    corners = shapely.get_coordinates(ring)
    x, y = (corners - corners[0]).T
    return float(np.dot(x[:-1], y[1:]) - np.dot(x[1:], y[:-1])) / 2


def _cut(shape: BaseGeometry) -> BaseGeometry:
    """The pieces left and right of 180 degrees, each where it belongs. The new edges lie exactly on 180 and -180."""
    pieces = []
    west, _, east, _ = shape.bounds
    for turn in range(int((west + 180) // 360), int((east + 180) // 360) + 1):
        piece = shape.intersection(box(-180 + 360 * turn, -90, 180 + 360 * turn, 90))
        pieces += [
            translate(part, -360 * turn)
            for part in shapely.get_parts(piece)
            if part.geom_type == "Polygon" and part.area > 0
        ]
    if not pieces:
        raise ShapeError("no_area", "its corners enclose no area")
    return MultiPolygon(pieces) if len(pieces) > 1 else pieces[0]


def label_positions(shapes: Sequence[BaseGeometry]) -> np.ndarray:
    """A position for the name inside each shape, as far from its border as possible: longitude, latitude."""
    if not len(shapes):
        return np.empty((0, 2))
    positions = []
    for shape in shapes:
        part = max(shapely.get_parts(shape), key=lambda polygon: polygon.area)
        west, south, east, north = part.bounds
        radius = shapely.maximum_inscribed_circle(part, max(east - west, north - south) / 50)
        centre = shapely.get_point(radius, 0)
        if centre is None or not part.contains(centre):
            centre = part.representative_point()
        positions.append((centre.x, centre.y))
    return np.array(positions)
