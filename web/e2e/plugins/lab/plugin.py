"""For the end-to-end tests: an analysis with an awkward form, one that takes long, and a layer and a panel of its own."""

import time
from typing import Literal

import visualizair as vz
from pydantic import BaseModel, Field

plugin = vz.Plugin(id="lab", api=1, title="Lab")

MISTAKE = [{"calculate": "datum.((", "as": "x"}]


class Params(BaseModel):
    above_ft: float = Field(
        1000,
        ge=0,
        le=60000,
        title="Highest altitude of a flight that is counted, which is more than fits into one line [ft]",
    )
    at_most: int = Field(1000, gt=0, title="At most", description="Whole flights")
    order: Literal["the highest flights first", "in the order of the callsigns"] = Field(
        "in the order of the callsigns", title="Order"
    )
    level: Literal[1, 2, 3] = Field(2, title="Size [px]")
    callsign: str = Field("", title="Callsign begins with", max_length=8)
    shown: bool = Field(True, title="Show them on the map")


@plugin.analysis(id="flights", title="High flights")
def flights(ctx: vz.Context, p: Params) -> vz.Result:
    """Finds the flights that were high enough."""
    found = ctx.table(
        "found",
        """
        SELECT flight_id, callsign, altitude_max_m / 0.3048 AS top_ft, start,
            (west + east) / 2 AS longitude, (south + north) / 2 AS latitude
        FROM scoped_flights
        WHERE altitude_max_m >= $above * 0.3048 - 1 AND starts_with(callsign, $callsign)
        ORDER BY CASE WHEN $highest THEN -altitude_max_m END, callsign LIMIT $most""",
        above=p.above_ft,
        callsign=p.callsign.upper(),
        most=p.at_most,
        highest=p.order.startswith("the highest"),
    ).describe("Flights", callsign=vz.Column("Callsign"), top_ft=vz.Column("Top", unit="ft", decimals=0))
    chart = {
        "data": {"name": "found"},
        "mark": "bar",
        "encoding": {
            "x": {"field": "start", "type": "temporal", "timeUnit": "yearmonthdatehours", "title": None},
            "y": {"aggregate": "count", "title": "Flights"},
        },
    }
    return vz.Result(
        tables=[found.flights_from(found, on="flight_id")],
        layers=[
            *([vz.layers.Custom("middles", found, title="Middles")] if p.shown else []),
            vz.layers.Flights(found, color=vz.layers.Color("top_ft"), title="Top of the flight", visible=False),
        ],
        charts=[vz.Chart(chart, "By hour"), vz.Chart({**chart, "transform": MISTAKE}, "Broken")],
        facts={"Flights": len(found), "Version": "first"},
    )


@plugin.analysis(id="long", title="Long calculation")
def long(ctx: vz.Context) -> vz.Result:
    """Takes a minute."""
    for step in range(600):
        ctx.progress(step / 600, "Taking time")
        time.sleep(0.1)
    return vz.Result(facts={"Done": "yes"})
