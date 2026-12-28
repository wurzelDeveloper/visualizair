"""The hexagon grid in SQL against a slow calculation that shares nothing with it: the nearest middle, found by trying."""

import math
import random

import duckdb
import pyarrow as pa
import pytest

from visualizair import hexagons
from visualizair.sql import MACROS

LEVELS = range(hexagons.LEVELS[0], hexagons.LEVELS[1] + 1)
#: Height of a row in widths of a cell.
ROW = math.sqrt(3) / 2
RADIUS_KM = 6371.0088


@pytest.fixture(scope="module")
def con():
    con = duckdb.connect()
    for macro in (*MACROS, *hexagons.MACROS):
        con.execute(macro)
    return con


def on_map(longitude, latitude, level):
    """Widths of a cell east of the 180th meridian and north of the equator."""
    north = math.log(math.tan(math.pi / 4 + math.radians(latitude) / 2)) / (2 * math.pi)
    return (longitude + 180) / 360 * 2**level, north * 2**level


def on_earth(x, y, level):
    north = 2 * math.atan(math.exp(y / 2**level * 2 * math.pi)) - math.pi / 2
    return x / 2**level * 360 - 180, math.degrees(north)


def nearest_middles(longitude, latitude, level):
    """(distance, x, row) of the middles around a position, the nearest first."""
    x, y = on_map(longitude, latitude, level)
    found = []
    for row in range(round(y / ROW) - 2, round(y / ROW) + 3):
        shift = 0.5 if row % 2 else 0.0  # every second row stands half a cell further
        for column in range(round(x) - 2, round(x) + 3):
            found.append((math.hypot(x - column - shift, y - row * ROW), (column + shift) % 2**level, row))
    return sorted(found)


def cells_of(con, positions, level):
    table = pa.table({"lon": [p[0] for p in positions], "lat": [p[1] for p in positions]})
    query = (
        "SELECT hex_cell(lon, lat, $level) AS c, hex_longitude(c), hex_latitude(c), hex_level(c) FROM table_"
    )
    con.register("table_", table)
    return con.execute(query, {"level": level}).fetchall()


def check_against_slow(con, positions, level):
    compared = 0
    for position, (cell, longitude, latitude, own_level) in zip(
        positions, cells_of(con, positions, level), strict=True
    ):
        (distance, x, row), (second, *_), *_ = nearest_middles(*position, level)
        if second - distance < 1e-6:
            continue  # on the border both are right
        compared += 1
        found_x, found_y = on_map(longitude, latitude, level)
        assert (found_x, found_y) == (pytest.approx(x, abs=1e-6), pytest.approx(row * ROW, abs=1e-5)), (
            position
        )
        assert own_level == level
        assert 0 < cell < 2**53
    return compared


@pytest.mark.parametrize("level", LEVELS)
def test_a_position_belongs_to_the_nearest_middle(con, level):
    chance = random.Random(level)
    positions = [(chance.uniform(-180, 180), chance.uniform(-84, 84)) for _ in range(500)]
    assert check_against_slow(con, positions, level) > 490


@pytest.mark.parametrize("level", LEVELS)
def test_on_both_sides_of_every_border(con, level):
    """Next to all corners and sides of some cells, a hundred-thousandth of their width away from the border."""
    chance = random.Random(level)
    positions = []
    for _ in range(12):
        row = chance.randint(-int(0.8 * 2**level / 2), int(0.8 * 2**level / 2))
        x = chance.randint(1, 2**level - 2) + (0.5 if row % 2 else 0)
        for degrees in range(0, 360, 15):  # a side at 0, a corner at 30
            angle = math.radians(degrees)
            border = 0.5 / math.cos(math.radians((degrees + 30) % 60 - 30))
            for part in (1 - 1e-5, 1 + 1e-5):
                reach = border * part
                positions.append(
                    on_earth(x + reach * math.cos(angle), row * ROW + reach * math.sin(angle), level)
                )
    assert check_against_slow(con, positions, level) > 0.7 * len(positions)


@pytest.mark.parametrize("level", LEVELS)
def test_a_cell_across_the_180th_meridian_is_one_cell(con, level):
    width = 360 / 2**level
    for latitude in (0.0, on_earth(0, 2 * ROW, level)[1]):
        positions = [
            (180 - width / 4, latitude),
            (-180 + width / 4, latitude),
            (180, latitude),
            (-180, latitude),
        ]
        cells = cells_of(con, positions, level)
        assert len({cell for cell, *_ in cells}) == 1
        assert cells[0][1] == -180
    beside = cells_of(con, [(180 - 0.75 * width, 0.0), (-180 + 0.75 * width, 0.0)], level)
    assert beside[0][0] != beside[1][0]
    # Longitudes that go on counting beyond 180 mean the same places.
    assert cells_of(con, [(190, 20.0)], level) == cells_of(con, [(-170, 20.0)], level)


@pytest.mark.parametrize("level", range(5, 13))
def test_the_number_of_cells_around_the_equator(con, level):
    query = "SELECT count(DISTINCT hex_cell(i * 360 / $n - 180, 0, $level)) FROM range(-7, $n + 7) t(i)"
    assert con.execute(query, {"level": level, "n": 10 * 2**level}).fetchall() == [(2**level,)]


@pytest.mark.parametrize("level", LEVELS)
def test_the_middle_of_a_cell_lies_in_it(con, level):
    """Everywhere, also in the outermost rows, whose middle is beyond the end of the map."""
    limit = hexagons.MAX_LATITUDE
    query = """
        WITH cells AS (
            SELECT DISTINCT hex_cell(lon, lat, $level) AS cell FROM (
                SELECT random() * 360 - 180 AS lon, random() * 170 - 85 AS lat FROM range(20000)
                UNION ALL SELECT random() * 360 - 180, CASE WHEN i % 2 = 0 THEN $limit ELSE -$limit END FROM range(5000) t(i)))
        SELECT count(*), count(*) FILTER (hex_cell(hex_longitude(cell), hex_latitude(cell), $level) IS DISTINCT FROM cell),
            min(hex_longitude(cell)), max(hex_longitude(cell)), max(abs(hex_latitude(cell)))
        FROM cells"""
    count, different, west, east, north = con.execute(query, {"level": level, "limit": limit}).fetchall()[0]
    assert count > 500 and different == 0
    assert west >= -180 and east < 180 and north <= limit


def test_no_cell_near_the_poles_or_without_a_position(con):
    limit = hexagons.MAX_LATITUDE
    assert limit == pytest.approx(85.0511287798)
    nothing = [(10, 90), (10, -90), (10, limit + 0.0001), (10, -limit - 0.0001), (10, None), (None, 10)]
    nothing += [(10, math.nan), (math.nan, 10), (math.inf, 10), (10, -math.inf), (361, 10)]
    for level in (5, 20):
        cells = cells_of(con, [*nothing, (10, limit), (10, -limit)], level)
        assert all(row == (None, None, None, None) for row in cells[: len(nothing)])
        assert all(row[0] is not None for row in cells[len(nothing) :])
    assert con.execute("SELECT hex_area_km2(NULL), hex_cell(1, 1, 5) IS NULL").fetchall()[0] == (None, False)


@pytest.mark.parametrize("level", ["4", "21", "NULL", "i"])
def test_a_wrong_level_is_an_error(con, level):
    with pytest.raises(duckdb.ConversionException, match="the level must be from 5 to 20"):
        con.execute(f"SELECT hex_cell(8.5, 50, {level}) FROM range(4, 7) t(i)").fetchall()


@pytest.mark.parametrize(
    ("box", "level", "tolerance"),
    [
        ((5.0, 47.0, 15.0, 55.0), 14, 1e-3),  # Germany, 1.6 km
        ((5.0, 47.0, 15.0, 55.0), 10, 2e-2),  # 25 km: what the border cuts counts more
        ((170.0, -60.0, -170.0, -20.0), 12, 5e-3),  # across the 180th meridian
        ((-180.0, -80.0, 180.0, 80.0), 8, 1e-2),
        ((-180.0, -80.0, 180.0, 80.0), 11, 1e-3),
    ],
)
def test_the_areas_of_all_cells_give_the_area_of_the_region(con, box, level, tolerance):
    west, south, east, north = box
    width = (east - west) % 360 or 360
    step = 360 / 2**level / 3
    query = """
        WITH cells AS (
            SELECT DISTINCT hex_cell((lon + 180) % 360 - 180, degrees(atan(sinh(radians(y)))), $level) AS cell
            FROM (SELECT $west + i * $step AS lon FROM range(-3, ($width / $step)::INT + 4) t(i)),
                (SELECT $y0 + i * $step AS y FROM range(-3, (($y1 - $y0) / $step)::INT + 4) t(i)))
        SELECT sum(hex_area_km2(cell)) FROM cells
        WHERE hex_latitude(cell) BETWEEN $south AND $north AND (hex_longitude(cell) - $west + 720) % 360 < $width"""
    y0, y1 = (math.degrees(math.asinh(math.tan(math.radians(edge)))) for edge in (south, north))
    values = {"west": west, "south": south, "north": north, "y0": y0, "y1": y1, "step": step, "width": width}
    found = con.execute(query, {**values, "level": level}).fetchall()[0][0]
    true = (
        RADIUS_KM**2 * math.radians(width) * (math.sin(math.radians(north)) - math.sin(math.radians(south)))
    )
    assert found == pytest.approx(true, rel=tolerance)


@pytest.mark.parametrize("latitude", [0.0, 50.0, -70.0])
@pytest.mark.parametrize("level", [8, 14, 20])
def test_the_width_is_the_distance_of_neighbours(con, latitude, level):
    here, beside = cells_of(con, [(8.0, latitude), (8.0 + 360 / 2**level, latitude)], level)
    metres = con.execute(
        "SELECT distance_m($a, $b, $c, $d)", {"a": here[2], "b": here[1], "c": beside[2], "d": beside[1]}
    ).fetchall()[0][0]
    assert hexagons.width_km(level, here[2]) == pytest.approx(metres / 1000, rel=1e-3)


def test_choosing_a_level():
    assert [hexagons.level_for(width, 50) for width in (1, 2, 5, 10, 20)] == [15, 14, 12, 11, 10]
    assert hexagons.width_km(14, 50) == pytest.approx(1.57, abs=0.01)
    assert hexagons.level_for(1e6, 0) == 5 and hexagons.level_for(1e-6, 0) == 20
    for level in LEVELS:
        assert hexagons.level_for(hexagons.width_km(level, 60), 60) == level
    with pytest.raises(ValueError, match="from 5 to 20"):
        hexagons.width_km(21, 50)
    with pytest.raises(ValueError, match="greater than 0"):
        hexagons.level_for(0, 50)
    with pytest.raises(ValueError, match="between -90 and 90"):
        hexagons.level_for(2, 90)
