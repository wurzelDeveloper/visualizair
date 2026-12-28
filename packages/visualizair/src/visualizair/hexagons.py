"""A grid of hexagons for counting traffic, the same for all data, calculated in plain SQL.

The hexagons are regular on the map (Web Mercator) and stand on a corner. At level k, 2**k of them go around the equator,
so on the ground they get narrower towards the poles: at 50 degrees of latitude, level 14 is 1.6 km wide. Compare places
of different latitude by value per km², with ``hex_area_km2``.

    level = vz.hexagons.level_for(2, latitude=50)
    ds.sql('''SELECT hex_cell(longitude, latitude, $level) AS cell, sum(dt_s) / hex_area_km2(cell) AS density
              FROM points_5s GROUP BY cell''', level=level)

Every ``Dataset`` offers the SQL functions; for a connection of your own, run ``MACROS`` in it.
"""

from __future__ import annotations

import math

from .sql import EARTH_RADIUS_M

#: From 1,250 km to 38 m wide at the equator.
LEVELS = (5, 20)
#: The map ends here, at 85.05 degrees. Positions nearer to a pole have no cell.
MAX_LATITUDE = math.degrees(math.atan(math.sinh(math.pi)))

_EQUATOR_KM = 2 * math.pi * EARTH_RADIUS_M / 1000

# A cell is one BIGINT: level << 41 | row + 2**20 << 20 | q. The middle of cell (q, row) is, in widths of a cell, at
# x = q + row / 2 from the 180th meridian and y = row * sqrt(3) / 2 from the equator. q counts modulo 2**level, which makes
# the two halves of a cell on the 180th meridian one. The number stays below 2**53, so that it survives as a float.
#
# _hex_bin finds the hexagon without a CASE per point: three sets of parallel lines cut the plane into triangles, and the
# numbers of the strips give the cell (Charles Chambers). ``y`` is stretched by sqrt(3) and counts southwards.
MACROS = (
    f"""CREATE OR REPLACE MACRO _hex_bin(x, y, level) AS
        (level::BIGINT << 41)
        + (({1 << 20} - floor((floor(x + y + 1) + floor(y - x + 1)) / 3)::BIGINT) << 20)
        + (floor((floor(2 * x + 1) + floor(x + y + 1)) / 3)::BIGINT & ((1::BIGINT << level) - 1))""",
    # The conditions on the position also turn infinity and not-a-number into null. A wrong level fails with a text that is
    # no number, because error() would forbid to use the cell again in the same SELECT.
    f"""CREATE OR REPLACE MACRO hex_cell(longitude, latitude, level) AS
        CASE WHEN level BETWEEN {LEVELS[0]} AND {LEVELS[1]} THEN _hex_bin(
            ((CASE WHEN abs(longitude) <= 360 THEN longitude END)::DOUBLE / 360 + 0.5) * (1::BIGINT << level),
            atanh(sin(radians((CASE WHEN abs(latitude) <= {MAX_LATITUDE + 1e-9!r} THEN latitude END)::DOUBLE)))
                * {-math.sqrt(3) / (2 * math.pi)!r} * (1::BIGINT << level),
            level)
        ELSE 'the level must be from {LEVELS[0]} to {LEVELS[1]}'::BIGINT END""",
    "CREATE OR REPLACE MACRO hex_level(cell) AS (cell::BIGINT >> 41)::INTEGER",
    f"CREATE OR REPLACE MACRO _hex_row(cell) AS ((cell::BIGINT >> 20) & {(1 << 21) - 1}) - {1 << 20}",
    f"""CREATE OR REPLACE MACRO hex_longitude(cell) AS
        ((2 * (cell::BIGINT & {(1 << 20) - 1}) + _hex_row(cell)) & ((2::BIGINT << hex_level(cell)) - 1))
        * 180.0::DOUBLE / (1::BIGINT << hex_level(cell)) - 180""",
    # In half heights of the map: 1 is its northern end.
    f"""CREATE OR REPLACE MACRO _hex_north(cell) AS
        _hex_row(cell) * {math.sqrt(3)!r} / (1::BIGINT << hex_level(cell))""",
    # The middle of a cell in the outermost row can lie beyond the end of the map, which is then still inside the cell.
    """CREATE OR REPLACE MACRO hex_latitude(cell) AS degrees(atan(sinh(
        pi() * CASE WHEN abs(_hex_north(cell)) > 1 THEN sign(_hex_north(cell)) ELSE _hex_north(cell) END)))""",
    f"""CREATE OR REPLACE MACRO hex_area_km2(cell) AS
        {math.sqrt(3) / 2 * _EQUATOR_KM**2!r} * pow(cos(radians(hex_latitude(cell))) / (1::BIGINT << hex_level(cell)), 2)""",
)


def width_km(level: int, latitude: float) -> float:
    """Distance between two opposite sides of a cell, on the ground."""
    if not LEVELS[0] <= level <= LEVELS[1]:
        raise ValueError(f"level must be from {LEVELS[0]} to {LEVELS[1]}, not {level}")
    return _EQUATOR_KM * math.cos(math.radians(latitude)) / 2**level


def level_for(width_km: float, latitude: float) -> int:
    """The level whose cells come nearest to this width at this latitude. The real width is ``width_km(level, latitude)``."""
    if not width_km > 0:
        raise ValueError(f"width_km must be greater than 0, not {width_km}")
    if not abs(latitude) < 90:
        raise ValueError(f"latitude must lie between -90 and 90, not {latitude}")
    level = round(math.log2(_EQUATOR_KM * math.cos(math.radians(latitude)) / width_km))
    return min(max(level, LEVELS[0]), LEVELS[1])
