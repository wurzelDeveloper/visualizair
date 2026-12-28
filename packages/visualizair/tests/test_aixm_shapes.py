"""The shapes of AIXM: arcs, circles, long lines, coordinate systems and borders. All files are made up."""

from __future__ import annotations

import math

import numpy as np
import pytest
import shapely
from aixm.builder import (
    Read,
    airspace,
    along,
    arc,
    border,
    box,
    circle,
    component,
    corners,
    curve,
    geodesics,
    straight,
    surface,
)
from pyproj import Geod
from shapely.geometry import LineString, MultiPolygon, Point, Polygon

from visualizair.aero.aixm import curves

WGS84 = Geod(ellps="WGS84")
CENTER = (10.0, 50.0)
MILE = 1852.0


def around(bearing: float, miles: float = 10, center=CENTER) -> tuple[float, float]:
    return WGS84.fwd(*center, bearing, miles * MILE)[:2]


def shape_of(folder, shape: str, *others: str) -> Polygon | MultiPolygon:
    return Read(folder, *others, airspace("a", component(shape)))["A"].volumes[0].geometry


def area_km2(shape) -> float:
    return abs(WGS84.geometry_area_perimeter(shape)[0]) / 1e6


def distances(shape, center=CENTER) -> np.ndarray:
    x, y = shapely.get_coordinates(shape).T
    return WGS84.inv(np.full(len(x), center[0]), np.full(len(x), center[1]), x, y)[2]


# ---------------------------------------------------------------- circles and arcs


@pytest.mark.parametrize(
    ("radius", "unit", "metres"),
    [(5, "[nmi_i]", 9260), (5, "NM", 9260), (1500, "m", 1500), (2, "km", 2000), (3000, "[ft_i]", 914.4)],
)
def test_a_circle_has_its_radius_on_the_earth(tmp_path, radius, unit, metres):
    shape = shape_of(tmp_path, surface(circle(CENTER, radius, unit)))
    assert distances(shape) == pytest.approx(metres, abs=0.001)
    assert area_km2(shape) == pytest.approx(math.pi * metres**2 / 1e6, rel=0.0015)


@pytest.mark.parametrize("radius", [500.0, 9_260.0, 185_200.0])
@pytest.mark.parametrize("latitude", [0.0, 50.0, 75.0])
def test_the_lines_between_the_points_of_an_arc_stay_close_to_it(radius, latitude):
    points = np.array(curves.circle((10, latitude), radius).points)
    middle = (points[1:] + points[:-1]) / 2
    apart = radius - distances(LineString(middle), (10, latitude))
    assert np.abs(apart).max() < min(10, radius * 0.0011)


@pytest.mark.parametrize(
    ("start", "end", "inside", "outside"),
    [
        (0, 90, 45, 225),
        (90, 0, 45, 225),  # counterclockwise
        (270, 450, 0, 180),  # over the north, past 360
        (450, 270, 0, 180),
        (90, -90, 0, 180),
        (-90, 90, 0, 180),
        (90, 270, 180, 0),
        (270, 90, 180, 0),
    ],
)
def test_the_sign_says_which_way_an_arc_goes(tmp_path, start, end, inside, outside):
    """A piece of cake between two bearings: from the centre to the arc, along it, and back."""
    shape = shape_of(
        tmp_path,
        surface(
            geodesics(CENTER, around(start)), arc(CENTER, 10, start, end), geodesics(around(end), CENTER)
        ),
    )
    assert shape.contains(Point(around(inside, 9)))
    assert not shape.intersects(Point(around(outside, 1)))
    assert area_km2(shape) == pytest.approx(math.pi * 18.52**2 * abs(end - start) / 360, rel=0.0015)


def test_the_published_corner_stays_and_the_calculated_one_beside_it_goes(tmp_path):
    corner_a, corner_b = around(0, 10.02), around(90, 9.98)  # 37 m away from the arc
    shape = shape_of(
        tmp_path,
        surface(geodesics(CENTER, corner_a), arc(CENTER, 10, 0, 90), geodesics(corner_b, CENTER)),
    )
    points = [tuple(point) for point in shapely.get_coordinates(shape)]
    for corner in (corner_a, corner_b, CENTER):
        assert any(point == pytest.approx(corner, abs=1e-12) for point in points)
    for calculated in (around(0), around(90)):
        assert not any(point == pytest.approx(calculated, abs=1e-9) for point in points)


def test_a_gap_between_two_pieces_is_closed_and_reported(tmp_path):
    far = around(90, 12)
    found = Read(
        tmp_path,
        airspace(
            "a",
            component(surface(geodesics(CENTER, around(0)), arc(CENTER, 10, 0, 90), geodesics(far, CENTER))),
        ),
    )
    (issue,) = [issue for issue in found.issues if issue.code == "gap_in_border"]
    assert issue.severity == "warning"
    assert "3,704 m apart near 49.99" in issue.detail
    assert found["A"].volumes[0].geometry.is_valid


@pytest.mark.parametrize(
    ("segment", "why"),
    [
        (arc(CENTER, 10, 0, 90, unit="furlong"), "the unit of a radius is furlong"),
        (arc(CENTER, -3, 0, 90), "is not possible"),
        (arc(CENTER, float("nan"), 0, 90), "is not possible"),
        (arc(CENTER, 10, 0, 1e9), "is not possible"),
        (arc(CENTER, 10, 0, float("inf")), "is not possible"),
        (curve("<gml:BSpline><gml:posList>50 10 51 11</gml:posList></gml:BSpline>"), "BSpline is not read"),
        (geodesics((10, 50), (10, 95)), "is not on the earth"),
        (geodesics((10, 50), (10.1, 50)), "fewer than three corners"),
        (curve("<gml:GeodesicString><gml:posList>50 10 51</gml:posList></gml:GeodesicString>"), ""),
        (curve("<gml:GeodesicString><gml:posList>50 ten</gml:posList></gml:GeodesicString>"), "ten"),
    ],
)
def test_a_shape_that_cannot_be_made_is_rejected_with_the_reason_and_stops_nothing(tmp_path, segment, why):
    found = Read(
        tmp_path, airspace("bad", component(surface(segment))), airspace("good", component(box(0, 0, 1, 1)))
    )
    assert list(found.airspaces) == ["GOOD"]
    rejected = [issue for issue in found.issues if issue.severity == "rejected"]
    assert [issue.name for issue in rejected] == ["BAD"]
    assert why in rejected[0].detail


# ---------------------------------------------------------------- lines


def test_a_geodesic_is_bent_and_a_line_string_follows_the_parallel(tmp_path):
    rest = [(20, 50), (20, 45), (0, 45), (0, 50)]
    parallel = shape_of(tmp_path, surface(straight((0, 50), *rest)))
    bent = shape_of(tmp_path, surface(geodesics((0, 50), (20, 50)), straight(*rest)))
    assert parallel.bounds[3] == 50
    middle = WGS84.npts(0, 50, 20, 50, 1)[0]
    assert middle[1] > 50.4
    assert bent.exterior.distance(Point(middle)) * 111_195 < 10


@pytest.mark.parametrize(
    ("a", "b"), [((0, 50), (20, 50)), ((0, 50), (10, 60)), ((5, 70), (9, 70)), ((179, 55), (-175, 58))]
)
def test_long_geodesics_have_enough_points(a, b):
    points = np.unwrap(np.array(curves.geodesic([a, b]).points), period=360, axis=0)
    true = np.unwrap(np.array(WGS84.npts(*a, *b, 5000)), period=360, axis=0)
    true[:, 0] += 360 * round((points[0, 0] - true[0, 0]) / 360)
    apart = []
    for x, y in true[::20]:
        # A map around this point on which one degree is the same length in both directions.
        scale = (math.cos(math.radians(y)), 1)
        apart.append(LineString(points * scale).distance(Point(x * scale[0], y)) * 111_195)
    assert 1 < max(apart) < 10
    assert len(points) < 80


def test_short_lines_get_no_points(tmp_path):
    assert len(curves.geodesic([(10, 50), (10.2, 50.1), (10, 50.2)]).points) == 3


def test_holes_of_a_surface_stay_holes(tmp_path):
    shape = shape_of(
        tmp_path,
        surface(straight(*corners(0, 0, 10, 10)), holes=[straight(*corners(2, 2, 4, 4)), circle((7, 7), 60)]),
    )
    assert len(shape.interiors) == 2
    assert not shape.intersects(Point(3, 3)) and not shape.intersects(Point(7, 7))
    assert shape.contains(Point(5, 5))


# ---------------------------------------------------------------- order of the axes


@pytest.mark.parametrize(
    "system",
    [
        "urn:ogc:def:crs:EPSG::4326",
        "urn:ogc:def:crs:EPSG:9.6:4326",
        "http://www.opengis.net/def/crs/EPSG/0/4326",
        "EPSG:4326",
        "urn:ogc:def:crs:EPSG::4258",
    ],
)
def test_latitude_comes_first_in_epsg(tmp_path, system):
    shape = shape_of(tmp_path, surface(straight(*corners(10, 50, 12, 51)), system=system))
    assert shape.bounds == (10, 50, 12, 51)


@pytest.mark.parametrize(
    "system",
    ["urn:ogc:def:crs:OGC:1.3:CRS84", "http://www.opengis.net/def/crs/OGC/1.3/CRS84", "OGC:CRS84"],
)
def test_longitude_comes_first_in_crs84(tmp_path, system):
    turned = [(y, x) for x, y in corners(10, 50, 12, 51)]  # the builder writes latitude first
    shape = shape_of(tmp_path, surface(straight(*turned), system=system))
    assert shape.bounds == (10, 50, 12, 51)


@pytest.mark.parametrize("system", ["urn:ogc:def:crs:EPSG::3857", "urn:ogc:def:crs:EPSG::25832", "local"])
def test_other_systems_are_refused_and_never_guessed(tmp_path, system):
    found = Read(tmp_path, airspace("a", component(surface(circle(CENTER, 5), system=system))))
    assert not found.airspaces
    assert any(system in issue.detail for issue in found.issues if issue.severity == "rejected")


def test_an_arc_in_crs84_is_refused_because_nobody_knows_where_its_angles_begin(tmp_path):
    turned = (CENTER[1], CENTER[0])
    found = Read(tmp_path, airspace("a", component(surface(circle(turned, 5), system="OGC:CRS84"))))
    assert not found.airspaces


# ---------------------------------------------------------------- borders

#: A river from south to north, with a bend to the east.
RIVER = [(10, 48), (10, 49), (10.5, 50), (10, 51), (10, 52)]


def test_a_reference_to_a_border_takes_only_the_piece_between_its_neighbours(tmp_path):
    """The file refers to the whole border; the corners of the airspace lie in the middle of its lines."""
    for west in (True, False):
        side = 9 if west else 12
        ring = surface(along("river"), straight((10, 51.5), (side, 51.5), (side, 48.5), (10, 48.5)))
        shape = shape_of(tmp_path, ring, border("river", *RIVER))
        expected = Polygon(
            [(10, 48.5), (10, 49), (10.5, 50), (10, 51), (10, 51.5), (side, 51.5), (side, 48.5)]
        )
        assert shape.symmetric_difference(expected).area < 1e-9


def test_the_border_may_run_against_the_ring(tmp_path):
    ring = surface(along("river"), straight((10, 51.5), (9, 51.5), (9, 48.5), (10, 48.5)))
    one = shape_of(tmp_path, ring, border("river", *RIVER))
    other = shape_of(tmp_path, ring, border("river", *RIVER[::-1]))
    assert one.symmetric_difference(other).area < 1e-9


def test_corners_beside_a_border_are_joined_to_it(tmp_path):
    """Published corners are rounded to seconds, so they are some metres off."""
    beside = 0.0003  # 20 m
    ring = surface(along("river"), straight((10 + beside, 51.5), (9, 51.5), (9, 48.5), (10 - beside, 48.5)))
    found = Read(tmp_path, border("river", *RIVER), airspace("a", component(ring)))
    assert "gap_in_border" not in found.codes()
    shape = found["A"].volumes[0].geometry
    assert shape.is_valid
    assert any(point == pytest.approx((10.0003, 51.5)) for point in shapely.get_coordinates(shape).tolist())


def test_a_border_that_is_listed_for_each_corner_on_it_means_the_same(tmp_path):
    """Germany repeats the reference. Taken one by one the ring would run up and down the river."""
    rest = straight((10, 51.5), (9, 51.5), (9, 48.5), (10, 48.5))
    once = shape_of(tmp_path, surface(along("river"), rest), border("river", *RIVER))
    found = Read(
        tmp_path,
        border("river", *RIVER),
        airspace("a", component(surface(*[along("river")] * 4, rest))),
        airspace("b", component(surface(along("river"), rest, along("river")))),
    )
    assert not found.issues  # no repair was needed
    for name in "AB":
        assert found[name].volumes[0].geometry.normalize().equals_exact(once.normalize(), 1e-9)


def test_two_borders_that_follow_each_other_meet_at_their_junction(tmp_path):
    coast = [(10, 52), (11, 52.2), (13, 52)]
    shape = shape_of(
        tmp_path,
        surface(along("river"), along("coast"), straight((12, 52.1), (12, 49), (10, 49))),
        border("river", *RIVER),
        border("coast", *coast),
    )
    expected = Polygon([(10, 49), (10.5, 50), (10, 51), (10, 52), (11, 52.2), (12, 52.1), (12, 49)])
    assert shape.symmetric_difference(expected).area < 1e-9


def test_an_airspace_may_be_a_whole_border(tmp_path):
    island = corners(5, 5, 6, 6)
    assert shape_of(tmp_path, surface(along("island")), border("island", *island)).equals(Polygon(island))


@pytest.mark.parametrize("first", range(4))
def test_on_the_coast_of_an_island_the_shorter_way_counts(tmp_path, first):
    """Round its corner in the north-east, wherever the list of its points begins."""
    ring = corners(0, 0, 4, 4)[:-1]
    ring = ring[first:] + ring[:first]
    shape = shape_of(
        tmp_path,
        surface(along("island"), straight((3, 4), (3, 6), (6, 6), (6, 3), (4, 3))),
        border("island", *ring, ring[0]),
    )
    expected = Polygon([(3, 4), (3, 6), (6, 6), (6, 3), (4, 3), (4, 4)])
    assert shape.symmetric_difference(expected).area < 1e-9


def test_a_border_that_is_missing_is_named(tmp_path):
    found = Read(
        tmp_path, airspace("a", component(surface(along("lake"), straight((10, 51), (9, 51), (9, 48)))))
    )
    assert not found.airspaces
    (issue,) = [issue for issue in found.issues if issue.severity == "rejected"]
    assert "the border lake is not in the file" in issue.detail
