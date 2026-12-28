"""My plugin: a working example. Change it, save it, and the page uses the new version at once.

Try it without the page, first on a small made-up recording, then on your own dataset:

    visualizair plugin check FOLDER_OF_THIS_FILE
    visualizair run my-plugin.slow DATASET --set below_kt=200
"""

from typing import Literal

from pydantic import BaseModel, Field

import visualizair as vz

plugin = vz.Plugin(
    id="my-plugin",
    api=1,
    title="My plugin",
    description="Finds where aircraft are slow.",
)


class Params(BaseModel):
    """Each field becomes an input in the page. Every one needs a default."""

    below_kt: float = Field(180, ge=10, le=700, title="Ground speed below [kt]")
    width_km: Literal[2, 5, 10, 20] = Field(5, title="Width of a cell [km]")


@plugin.analysis(id="slow", title="Where is traffic slow?")
def slow(ctx: vz.Context, p: Params) -> vz.Result:
    """Time flown below a speed, by hexagon and by hour, with the filters of the page."""
    # scoped_flights and scoped_points_5s hold what the filters of the page let through, flights and points_5s everything.
    latitude = ctx.sql("SELECT coalesce(avg((south + north) / 2), 0) FROM scoped_flights").fetchall()[0][0]
    level = vz.hexagons.level_for(p.width_km, latitude)

    ctx.progress(0.1, "Counting cells")
    cells = ctx.table(
        "cells",
        """
        SELECT hex_cell(longitude, latitude, $level) AS cell,
            sum(dt_s) / 60 AS minutes,
            count(DISTINCT flight_id) AS flights
        FROM scoped_points_5s
        WHERE groundspeed_kt < $speed
        GROUP BY cell
        ORDER BY minutes DESC""",
        level=level,
        speed=p.below_kt,
    ).describe(
        "Slow traffic by cell",
        minutes=vz.Column("Time flown", unit="min", decimals=1),
        flights=vz.Column("Flights"),
    )

    ctx.progress(0.6, "Counting hours")
    hours = ctx.table(
        "hours",
        """
        SELECT date_trunc('hour', timestamp) AS hour, sum(dt_s) / 60 AS minutes
        FROM scoped_points_5s
        WHERE groundspeed_kt < $speed
        GROUP BY hour
        ORDER BY hour""",
        speed=p.below_kt,
    ).describe(
        "Slow traffic by hour",
        hour=vz.Column("Hour (UTC)"),
        minutes=vz.Column("Time flown", unit="min", decimals=0),
    )

    # SQL can read the tables from above: "cells" is the variable. The layer "rings" in web/index.js draws this one.
    busiest = ctx.table(
        "busiest",
        """
        SELECT hex_longitude(cell) AS longitude, hex_latitude(cell) AS latitude, minutes
        FROM cells ORDER BY minutes DESC LIMIT 10""",
    ).describe("The ten slowest cells", minutes=vz.Column("Time flown", unit="min", decimals=1))

    chart = {
        "data": {"name": "hours"},
        "mark": "bar",
        "encoding": {
            "x": {"field": "hour", "type": "temporal", "title": "Hour (UTC)"},
            "y": {"field": "minutes", "type": "quantitative", "title": "Time flown [min]"},
        },
    }
    width = vz.hexagons.width_km(level, latitude)
    return vz.Result(
        tables=[cells, hours, busiest],
        layers=[
            vz.layers.Hexagons(cells, fill="minutes"),
            vz.layers.Custom("rings", busiest, title="The ten slowest cells"),
        ],
        # The tracks would cover the hexagons. One click on the legend brings them back.
        hide_tracks=True,
        charts=[vz.Chart(chart, "By hour")],
        facts={
            "Flights within the filters": ctx.flights,
            "Width of a cell": f"{width:.1f} km",
        },
        notes=["Aircraft on the ground are included. Ground speed is not airspeed: wind counts."],
    )


@plugin.flight_attributes(id="speeds", title="Speeds")
def speeds(ctx: vz.Context) -> vz.Table:
    """The lowest and the highest ground speed of each flight in the air."""
    # Calculated once for the whole recording. Then the page can filter by it, and other analyses can use it:
    # ctx.attributes("my-plugin.speeds")
    return ctx.table(
        "speeds",
        """
        SELECT flight_id, min(groundspeed_kt) AS slowest_kt, max(groundspeed_kt) AS fastest_kt
        FROM points_5s
        WHERE on_ground IS NOT TRUE AND groundspeed_kt IS NOT NULL
        GROUP BY flight_id""",
    ).describe(
        "Speeds",
        slowest_kt=vz.Column("Slowest", unit="kt", decimals=0),
        fastest_kt=vz.Column("Fastest", unit="kt", decimals=0),
    )
