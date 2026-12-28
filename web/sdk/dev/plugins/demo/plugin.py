"""Results of every kind, for web/sdk/dev/plugins.mjs. Not part of the product."""

import json

import visualizair as vz
from pydantic import BaseModel

plugin = vz.Plugin(
    id="demo",
    api=1,
    title="Demo",
    description="Every kind of layer, and many mistakes.",
)


class Grid(BaseModel):
    level: int = 14
    longitude: float = 10
    latitude: float = 50
    half: int = 60
    flat: bool = False


@plugin.analysis(id="grid", title="Every cell around a place, without a gap")
def grid(ctx: vz.Context, p: Grid) -> vz.Result:
    cells = ctx.table(
        "cells",
        """SELECT (c >> 41 << 41) + ((((c >> 20) & 2097151) + r) << 20)
                + (((c & 1048575) + q - floor(r / 2)::BIGINT) & ((1::BIGINT << $level) - 1)) AS cell,
            hash(cell) % 256 AS value
        FROM (SELECT hex_cell($longitude, $latitude, $level) AS c),
            range(-$half, $half) AS a(q), range(-$half, $half) AS b(r)""",
        **p.model_dump(exclude={"flat"}),
    )
    fill = (
        "#ff0000"
        if p.flat
        else vz.layers.Color("value", scale="viridis", domain=(0, 255))
    )
    return vz.Result(tables=[cells], layers=[vz.layers.Hexagons(cells, fill=fill)])


class Places(BaseModel):
    level: int = 14
    places: str = "[]"


@plugin.analysis(id="values", title="What the grid shows at these places")
def values(ctx: vz.Context, p: Places) -> vz.Result:
    places = {"longitude": [], "latitude": []}
    for longitude, latitude in json.loads(p.places):
        places["longitude"].append(longitude)
        places["latitude"].append(latitude)
    found = ctx.table(
        "values",
        """SELECT i, (hash(hex_cell(longitude, latitude, $level)) % 256)::INT AS value FROM (
            SELECT unnest(range(len($longitude))) AS i, unnest($longitude::DOUBLE[]) AS longitude,
                unnest($latitude::DOUBLE[]) AS latitude) ORDER BY i""",
        level=p.level,
        **places,
    )
    return vz.Result(tables=[found])


@plugin.analysis(id="cells", title="Points per cell")
def cells(ctx: vz.Context, p: Grid) -> vz.Result:
    found = ctx.table(
        "cells",
        """SELECT hex_cell(longitude, latitude, $level) AS cell, count(*) AS points
        FROM scoped_points_5s GROUP BY 1""",
        level=p.level,
    )
    layer = vz.layers.Hexagons(found, fill=vz.layers.Color("points"))
    return vz.Result(tables=[found], layers=[layer], hide_tracks=True)


@plugin.analysis(id="shapes", title="Points, lines, areas and flights")
def shapes(ctx: vz.Context) -> vz.Result:
    points = ctx.table(
        "points",
        "FROM (VALUES ('low', 9.0, 50.0, 10), ('high', 10.0, 50.0, 40)) t(name, longitude, latitude, size)",
    )
    flights = ctx.table(
        "flights",
        """SELECT flight_id, altitude_max_m, CASE WHEN altitude_max_m < 6000 THEN 'low' ELSE 'high' END AS name
        FROM scoped_flights WHERE altitude_max_m IS NOT NULL""",
    )
    points.flights_from(flights, on="name", flight="flight_id")
    lines = ctx.table(
        "lines", "FROM (VALUES (9.0, 50.5, 10.0, 50.5)) t(x1, y1, x2, y2)"
    )
    # The second one lies across the 180th meridian.
    areas = ctx.table(
        "areas",
        """FROM (VALUES ('home', [[9.2::DOUBLE, 49.6], [9.8, 49.6], [9.8, 49.9], [9.2, 49.9]]),
            ('far', [[178.0, 48.0], [184.0, 48.0], [184.0, 53.0], [178.0, 53.0]])) t(name, ring)""",
    )
    layers = [
        vz.layers.Points(points, radius="size", fill="name", label="name"),
        vz.layers.Lines(
            lines, start=("x1", "y1"), end=("x2", "y2"), color="orange", width=6
        ),
        vz.layers.Polygons(areas, fill="name", line="red"),
        vz.layers.Flights(
            flights, color=vz.layers.Color("altitude_max_m", scale="altitude")
        ),
    ]
    return vz.Result(tables=[points, flights, lines, areas], layers=layers)


class Drawn(BaseModel):
    layer: str = "dots"


@plugin.analysis(id="custom", title="A layer of web/index.js")
def custom(ctx: vz.Context, p: Drawn) -> vz.Result:
    places = ctx.table(
        "places",
        "FROM (VALUES (9.0, 50.0, 5000), (10.0, 50.0, 9000)) t(longitude, latitude, size)",
    )
    return vz.Result(
        tables=[places], layers=[vz.layers.Custom(p.layer, places, color=[255, 0, 0])]
    )
