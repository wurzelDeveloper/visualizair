"""A plugin without any trouble."""

import visualizair as vz
from pydantic import BaseModel, Field

plugin = vz.Plugin(id="simple", api=1, title="Simple")


class Params(BaseModel):
    above_m: float = Field(0, ge=0, title="Altitude above [m]")


@plugin.analysis(id="flights", title="Flights above an altitude")
def flights(ctx: vz.Context, p: Params) -> vz.Result:
    print("counting")
    ctx.progress(0.5, "Counting")
    points = ctx.table(
        "flights",
        """SELECT flight_id, callsign, start, altitude_max_m FROM scoped_flights
           WHERE altitude_max_m > $above ORDER BY flight_id""",
        above=p.above_m,
    )
    colour = ctx.settings["bubble"]
    return vz.Result(
        tables=[points],
        layers=[vz.layers.Flights(points, color="altitude_max_m")],
        charts=[{"data": {"name": "flights"}, "mark": "bar", "encoding": {}}],
        facts={"Flights": len(points), "Colour": colour},
    )
