"""Density map: how much was flown where, on a grid of hexagons."""

import math
from typing import Literal

import duckdb
from pydantic import BaseModel, Field

import visualizair as vz

plugin = vz.Plugin(
    id="density", api=1, title="Density map", description="How much is flown where, on a grid of hexagons."
)


class Params(BaseModel):
    measure: Literal["time", "distance", "flights"] = Field(
        "time",
        title="Measure",
        description="Minutes in the air per km², kilometres flown per km², or number of flights in each cell",
    )
    width_km: Literal[1, 2, 5, 10, 20] = Field(
        5, title="Cell width [km]", description="About; the real width is stated with the result"
    )
    scale: Literal["log", "linear"] = Field(
        "log",
        title="Colour scale",
        description="log tells quiet places apart, linear tells busy ones apart",
    )
    bands: Literal["none", "1,000 ft", "5,000 ft"] = Field(
        "none", title="Altitude bands", description="Also add up time and distance by altitude"
    )
    on_ground: bool = Field(
        False, title="Count aircraft on the ground", description="Parked aircraft then dominate the airports"
    )


#: The lines of the map: from each point to the next one of its flight. At the end of a track and at a hole in reception
#: there is no line, because the next point is then later than ``dt_s`` says, or has ``gap_before``. The 0.01 s are for
#: the rounding of ``dt_s``.
#:
#: Lines are cut at the limits of time and altitude, as on the map. So the points outside are needed too, and this reads
#: whole flights and not ``scoped_points_5s``: that would leave out each line that crosses a limit, which in a band of
#: 1,000 ft is a fifth of all climbing and descending. ``since`` and ``until`` are the share of the line at which it enters
#: and leaves the limits. "{windows}" adds one row with the time window, or one for each of the
#: ``scoped_times`` that the line touches.
LINES = """
    WITH pairs AS (
        SELECT flight_id, on_ground, dt_s, epoch_us(timestamp) AS moment, lead(moment) OVER track AS to_moment,
            lead(gap_before) OVER track AS hole,
            longitude::DOUBLE AS longitude, lead(longitude::DOUBLE) OVER track AS to_longitude,
            latitude::DOUBLE AS latitude, lead(latitude::DOUBLE) OVER track AS to_latitude,
            round(altitude_ft::DOUBLE, 2) AS altitude_ft, lead(round(altitude_ft::DOUBLE, 2)) OVER track AS to_altitude_ft
        FROM points_5s WHERE flight_id IN (SELECT flight_id FROM scoped_flights) AND abs(latitude) < 85
        WINDOW track AS (PARTITION BY flight_id ORDER BY timestamp)
    ), limits AS (
        SELECT *, dt_s::DOUBLE AS seconds, distance_m(latitude, longitude, to_latitude, to_longitude) / 1000 AS km,
            to_longitude - longitude - 360 * round((to_longitude - longitude) / 360) AS east,
            to_latitude - latitude AS north, to_altitude_ft - altitude_ft AS up,
            (window_start - moment) / (to_moment - moment) AS starts, (window_end - moment) / (to_moment - moment) AS ends,
            CASE WHEN up = 0 THEN CASE WHEN altitude_ft BETWEEN $low AND $high THEN 0 ELSE 1 END
                ELSE least(($low - altitude_ft) / up, ($high - altitude_ft) / up) END AS enters,
            CASE WHEN up = 0 THEN 1 ELSE greatest(($low - altitude_ft) / up, ($high - altitude_ft) / up) END AS leaves
        FROM pairs {windows}
        WHERE NOT hole AND to_moment - moment <= dt_s * 1e6 + 1e4 AND ($on_ground OR on_ground IS NOT TRUE)
    ), parts AS (
        SELECT *, greatest(0, starts, CASE WHEN $banded THEN enters END) AS since,
            least(1, ends, CASE WHEN $banded THEN leaves END) AS until
        FROM limits WHERE NOT $banded OR up IS NOT NULL
    )
    SELECT flight_id, seconds * (until - since) AS seconds, km * (until - since) AS km,
        longitude + east * since AS longitude, longitude + east * until AS to_longitude,
        latitude + north * since AS latitude, latitude + north * until AS to_latitude,
        altitude_ft + up * since AS altitude_ft, altitude_ft + up * until AS to_altitude_ft
    FROM parts WHERE since < until"""

#: One row for every line.
WINDOW = "CROSS JOIN (SELECT $start AS window_start, $end AS window_end)"
#: The stretches between the hours that count. They are found by the hour in which a line begins, because DuckDB finds equal
#: values much faster than overlapping times; no line is longer than $longest hours.
RECURRING = """
    JOIN (
        SELECT epoch_us(start) AS window_start, epoch_us("end") AS window_end,
            unnest(range(window_start // 3600000000 - $longest, window_end // 3600000000 + 1)) AS hour
        FROM scoped_times
    ) ON hour = moment // 3600000000 AND to_moment > window_start AND moment < window_end"""

# Time and distance of a line are shared out to the cells it crosses, exactly and without a loop over the cells.
#
# On the map a hexagon is bounded by lines of three directions. In widths of a cell, x eastwards and y southwards
# stretched by sqrt(3), these are the places where x + y, y - x or 2 x is a whole number. So the three numbers rounded
# down (a, b, c) say in which cell a point is, and a line can enter another cell only where one of them changes. If this
# happens at the share t of the line, the cell before gets +t and the cell after gets -t. The last cell gets +1. For
# every cell this adds up to the share of the line inside it. MATERIALIZED makes DuckDB 2.0 calculate the steps once.
#
# Where three borders meet, rounding would decide which of them a line crosses first, and not always in the same way. A
# flight along the meridian of Greenwich would meet such places again and again. So all positions are moved by a tenth of
# a millionth of a cell, which is less than a millimetre.
CELLS = """
    WITH places AS (
        SELECT flight_id, seconds, km, (longitude / 360 + 0.5) * $around + 1e-7 AS x,
            x + (to_longitude - longitude) / 360 * $around AS to_x,
            atanh(sin(radians(latitude))) * $south + 3e-8 AS y,
            atanh(sin(radians(to_latitude))) * $south + 3e-8 AS to_y
        FROM lines
    ), steps AS MATERIALIZED (
        SELECT flight_id, seconds, km, x + y AS a, y - x AS b, 2 * x AS c,
            to_x + to_y - a AS da, to_y - to_x - b AS db, 2 * to_x - c AS dc
        FROM places
    ), borders AS (
        SELECT flight_id, seconds, km, (n - a) / da AS t, n - (da > 0)::INT AS a1, n - (da < 0)::INT AS a2,
            floor(b + t * db) AS b1, b1 AS b2, floor(c + t * dc) AS c1, c1 AS c2
        FROM (SELECT *, unnest(range(floor(least(a, a + da))::INT + 1, floor(greatest(a, a + da))::INT + 1)) AS n FROM steps)
        UNION ALL
        SELECT flight_id, seconds, km, (n - b) / db AS t, floor(a + t * da) AS a1, a1 AS a2,
            n - (db > 0)::INT AS b1, n - (db < 0)::INT AS b2, floor(c + t * dc) AS c1, c1 AS c2
        FROM (SELECT *, unnest(range(floor(least(b, b + db))::INT + 1, floor(greatest(b, b + db))::INT + 1)) AS n FROM steps)
        UNION ALL
        SELECT flight_id, seconds, km, (n - c) / dc AS t, floor(a + t * da) AS a1, a1 AS a2,
            floor(b + t * db) AS b1, b1 AS b2, n - (dc > 0)::INT AS c1, n - (dc < 0)::INT AS c2
        FROM (SELECT *, unnest(range(floor(least(c, c + dc))::INT + 1, floor(greatest(c, c + dc))::INT + 1)) AS n FROM steps)
    ), cells AS (
        SELECT flight_id, seconds * t AS seconds, km * t AS km,
            floor((a1 + b1 + 2) / 3)::INT AS row1, floor((a1 + c1 + 2) / 3)::INT AS place1,
            floor((a2 + b2 + 2) / 3)::INT AS row2, floor((a2 + c2 + 2) / 3)::INT AS place2
        FROM borders
    ), changes AS (
        SELECT flight_id, unnest([row1, row2]) AS row, unnest([place1, place2]) AS place,
            unnest([seconds, -seconds]) AS seconds, unnest([km, -km]) AS km
        FROM cells WHERE row1 <> row2 OR place1 <> place2
        UNION ALL
        SELECT flight_id, floor((floor(a + da) + floor(b + db) + 2) / 3)::INT,
            floor((floor(a + da) + floor(c + dc) + 2) / 3)::INT, seconds, km
        FROM steps
    ), by_flight AS (
        SELECT row, place & ($around - 1)::INT AS place, sum(seconds) AS seconds, sum(km) AS km
        FROM changes GROUP BY 1, 2, flight_id
    ), by_cell AS (
        SELECT hex_cell((place - row / 2) / $around * 360 - 180, degrees(atan(sinh(row * 1.5 / $south))), $level) AS cell,
            sum(seconds) / 60 AS minutes, sum(km) AS km, count(*) FILTER (seconds > 1e-4) AS flights
        FROM by_flight GROUP BY row, place
    )
    SELECT cell, CASE $measure WHEN 'time' THEN minutes / hex_area_km2(cell)
            WHEN 'distance' THEN km / hex_area_km2(cell) ELSE flights END AS density,
        minutes, km, flights, hex_area_km2(cell) AS area_km2,
        hex_longitude(cell) AS longitude, hex_latitude(cell) AS latitude
    FROM by_cell WHERE flights > 0 ORDER BY density DESC, cell"""

#: A line that climbs through several bands is shared out to them, so that a band has the same time here as a density map
#: with this band as its filter. What is exactly on a border belongs to the band above.
BANDS = """
    SELECT band * $step AS from_ft, (band + 1) * $step AS to_ft,
        sum(seconds * share) / 3600 AS hours, sum(km * share) AS km, count(DISTINCT flight_id) AS flights
    FROM (
        SELECT flight_id, seconds, km, band,
            CASE WHEN low < high THEN (least(high, band + 1) - greatest(low, band)) / (high - low) ELSE 1 END AS share
        FROM (
            SELECT flight_id, seconds, km, least(altitude_ft, to_altitude_ft) / $step AS low,
                greatest(altitude_ft, to_altitude_ft) / $step AS high,
                unnest(CASE WHEN low IS NULL THEN [NULL]
                    ELSE range(floor(low)::INT, greatest(floor(low) + 1, ceil(high))::INT) END) AS band
            FROM lines
        )
    )
    GROUP BY band ORDER BY band"""

UNITS = {"time": "min/km²", "distance": "km/km²", "flights": ""}


@plugin.analysis(id="map", title="Density map")
def density_map(ctx: vz.Context, p: Params) -> vz.Result:
    """Time or distance flown per km², or the number of flights, in hexagons of about the same size."""
    ctx.progress(0, "Reading tracks")
    # The middle of the whole dataset, so that other filters do not change the grid.
    (middle,) = ctx.sql("SELECT coalesce(median((south + north) / 2), 0) FROM flights").fetchall()[0]
    level = vz.hexagons.level_for(p.width_km, middle)
    width = vz.hexagons.width_km(level, middle)
    # The queries below use it by the name of this variable.
    lines = lines_within(ctx, p.on_ground)  # noqa: F841

    ctx.progress(0.1, "Sharing out tracks to cells")
    around = 2.0**level
    south = -math.sqrt(3) / (2 * math.pi) * around
    cells = ctx.table("cells", CELLS, level=level, around=around, south=south, measure=p.measure)
    title = {"time": "Time in the air", "distance": "Distance flown", "flights": "Flights"}[p.measure]
    cells.describe(
        title,
        density=vz.Column(title, UNITS[p.measure], decimals=0 if p.measure == "flights" else None),
        minutes=vz.Column("Time", "min", decimals=1),
        km=vz.Column("Distance", "km", decimals=1),
        flights=vz.Column("Flights", hidden=p.measure == "flights"),
        area_km2=vz.Column("Area", "km²", decimals=2, hidden=True),
        longitude=vz.Column("Longitude", "°", decimals=4),
        latitude=vz.Column("Latitude", "°", decimals=4),
    )

    tables, charts = [cells], []
    if p.bands != "none":
        ctx.progress(0.8, "Adding up altitudes")
        bands = ctx.table("bands", BANDS, step=int(p.bands.removesuffix(" ft").replace(",", "")))
        bands.describe(
            "By altitude",
            from_ft=vz.Column("From", "ft", decimals=0),
            to_ft=vz.Column("To", "ft", decimals=0),
            hours=vz.Column("Time", "h", decimals=1),
            km=vz.Column("Distance", "km", decimals=0),
            flights=vz.Column("Flights"),
        )
        tables.append(bands)
        charts.append(vz.Chart(band_chart(p.measure), f"{title} by altitude"))

    minutes, km = ctx.sql("SELECT coalesce(sum(minutes), 0), coalesce(sum(km), 0) FROM cells").fetchall()[0]
    (beyond,) = ctx.sql("SELECT count(*) FROM scoped_flights WHERE north > 85 OR south < -85").fetchall()[0]
    return vz.Result(
        layers=[vz.layers.Hexagons(cells, fill=vz.layers.Color("density", type=p.scale))],
        tables=tables,
        charts=charts,
        facts={
            "Time in the air [h]" if not p.on_ground else "Time [h]": round(minutes / 60, 1),
            "Distance flown [km]" if not p.on_ground else "Distance [km]": round(km),
            "Cell width [km]": round(width, 2),
        },
        notes=notes(p, beyond),
        hide_tracks=True,
    )


def lines_within(ctx: vz.Context, on_ground: bool) -> duckdb.DuckDBPyRelation:
    """The lines, cut at the filters: times in microseconds since 1970, altitudes in feet as exact as ``altitude_ft``."""
    scope = ctx.scope

    def feet(metres: float | None, otherwise: float) -> float:
        return otherwise if metres is None else round(metres / 0.3048, 2)

    limits = {
        "low": feet(scope.altitude_min_m, -1e9),
        "high": feet(scope.altitude_max_m, 1e9),
        # An aircraft that sends no altitude is in no band.
        "banded": scope.altitude_min_m is not None or scope.altitude_max_m is not None,
    }
    if scope.recurring:
        windows = RECURRING
        limits["longest"] = int(ctx.dataset.manifest["options"]["line_gap_s"] // 3600 + 1)
    else:
        windows = WINDOW
        limits["start"] = scope.start.timestamp() * 1e6 if scope.start else -1e18
        limits["end"] = scope.end.timestamp() * 1e6 if scope.end else 1e18
    return ctx.sql(LINES.format(windows=windows), on_ground=on_ground, **limits)


def notes(p: Params, beyond: int) -> list[str]:
    found = [
        "An empty cell can mean no traffic or no reception, which is often poor at low altitude."
        " Holes in reception of more than 2 minutes are left out, because the route is unknown."
    ]
    if p.measure == "flights":
        found.append(
            "All cells look equally wide on the map, but on the ground they get smaller towards the poles, and a"
            " smaller cell is crossed by fewer flights. Compare distant latitudes by time or distance per km²."
        )
    if not p.on_ground:
        found.append(
            "Only aircraft in the air are counted, as far as the source says which are on the ground."
        )
    if beyond:
        found.append(
            f"The map ends at 85 degrees of latitude. What {beyond:,} flights flew beyond is not counted."
        )
    return found


def band_chart(measure: str) -> dict:
    field, title = {
        "time": ("hours", "Hours in the air"),
        "distance": ("km", "Kilometres flown"),
        "flights": ("flights", "Flights"),
    }[measure]
    return {
        "data": {"name": "bands"},
        "transform": [{"filter": "isValid(datum.from_ft)"}],
        "mark": "bar",
        "encoding": {
            "y": {"field": "from_ft", "bin": "binned", "type": "quantitative", "title": "Altitude [ft]"},
            "y2": {"field": "to_ft"},
            "x": {"field": field, "type": "quantitative", "title": title},
        },
    }
