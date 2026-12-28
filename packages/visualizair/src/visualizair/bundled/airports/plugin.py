"""Arrivals and departures per airport, and the runway of each landing and take-off."""

from collections import Counter
from typing import Literal

import pyarrow as pa
from pydantic import BaseModel, Field

import visualizair as vz

from .movements import find_movements
from .runways import find_runways

plugin = vz.Plugin(
    id="airports",
    api=1,
    title="Airport movements",
    description="Arrivals and departures per airport, and the runways they use.",
)


class Params(BaseModel):
    airport: str = Field(
        "",
        title="Only this airport",
        description="Four letters, such as EDDF. Empty: all airports",
        max_length=10,
    )
    per: Literal["automatic", "hour", "day", "hour of the day"] = Field(
        "automatic", title="Chart per", description="Automatic: per hour up to three days, else per day"
    )


MOVEMENTS = """
    SELECT time, airport, movement, evidence, callsign, typecode, flight_id
    FROM found JOIN flights USING (flight_id) JOIN airports USING (airport)
    WHERE $wanted IN ('', airport, iata)
    ORDER BY time, flight_id, movement"""

AIRPORTS = """
    SELECT *, CASE WHEN total > 0 AND rank() OVER (ORDER BY total DESC) <= 30 THEN airport END AS label
    FROM (
        SELECT airport, count(*) FILTER (movement = 'arrival') AS arrivals,
            count(*) FILTER (movement = 'departure') AS departures, arrivals + departures AS total, name,
            count(*) FILTER (movement = 'arrival' AND evidence = 'observed') AS arrivals_observed,
            count(*) FILTER (movement = 'arrival' AND evidence = 'inferred') AS arrivals_inferred,
            count(*) FILTER (movement = 'departure' AND evidence = 'observed') AS departures_observed,
            count(*) FILTER (movement = 'departure' AND evidence = 'inferred') AS departures_inferred,
            count(*) FILTER (movement NOT IN ('arrival', 'departure')) AS touches,
            country, kind, longitude, latitude
        FROM movements JOIN airports USING (airport) GROUP BY ALL
    )
    ORDER BY total DESC, touches DESC, airport"""

#: Days and hours are those of the clock that the filter "weekday and time" goes by, otherwise UTC.
COUNTS = """
    SELECT CASE $per WHEN 'day' THEN date_trunc('day', clock) AT TIME ZONE 'UTC' ELSE date_trunc('hour', time) END AS begin,
        count(*) AS number, movement, evidence, hour(clock) AS hour,
        sum(CASE movement WHEN 'arrival' THEN 1 ELSE -1 END) AS bar
    FROM (SELECT *, time AT TIME ZONE $zone AS clock FROM movements)
    WHERE movement IN ('arrival', 'departure') GROUP BY ALL
    ORDER BY begin, movement, evidence, hour"""


@plugin.analysis(id="movements", title="Arrivals and departures")
def count_movements(ctx: vz.Context, p: Params) -> vz.Result:
    """Counts arrivals and departures per airport and hour. Those seen near the ground are listed separately from those
    that only follow from where a track ends."""
    ctx.progress(0, "Looking for aircraft near the ground")
    found = find_movements(ctx)

    ctx.progress(0.9, "Counting")
    movements = ctx.table("movements", MOVEMENTS, wanted=p.airport.strip().upper()).describe(
        "Movements",
        time=vz.Column("First or last contact"),
        airport=vz.Column("Airport"),
        movement=vz.Column("Movement"),
        evidence=vz.Column("Evidence"),
        callsign=vz.Column("Callsign"),
        typecode=vz.Column("Aircraft"),
        flight_id=vz.Column("Flight"),
    )
    airports = ctx.table("airports", AIRPORTS).describe(
        "Airports",
        airport=vz.Column("Airport"),
        arrivals=vz.Column("Arrivals"),
        departures=vz.Column("Departures"),
        total=vz.Column("Movements"),
        name=vz.Column("Name"),
        country=vz.Column("Country"),
        kind=vz.Column("Kind"),
        arrivals_observed=vz.Column("Arrivals observed"),
        arrivals_inferred=vz.Column("Arrivals inferred"),
        departures_observed=vz.Column("Departures observed"),
        departures_inferred=vz.Column("Departures inferred"),
        touches=vz.Column("Touch-and-go or low pass"),
        label=vz.Column("Label", hidden=True),
        longitude=vz.Column("Longitude", "°", hidden=True),
        latitude=vz.Column("Latitude", "°", hidden=True),
    )
    airports.flights_from(movements, on="airport")
    per = p.per
    if per == "automatic":
        (long,) = ctx.sql("SELECT max(time) - min(time) > INTERVAL 3 days FROM movements").fetchall()[0]
        per = "day" if long else "hour"
    zone = ctx.scope.recurring.zone if ctx.scope.recurring else "UTC"
    counts = ctx.table("counts", COUNTS, per="day" if per == "day" else "hour", zone=zone).describe(
        f"By {per}",
        begin=vz.Column(f"Day ({zone})" if per == "day" else "From"),
        number=vz.Column("Movements"),
        movement=vz.Column("Movement"),
        evidence=vz.Column("Evidence"),
        hour=vz.Column(f"Hour of the day ({zone})"),
        bar=vz.Column("Bar", hidden=True),
    )
    return vz.Result(
        tables=[airports, movements, counts],
        layers=[vz.layers.Points(airports, radius="total", fill="orange", label="label", opacity=0.7)],
        charts=[
            vz.Chart(chart(per), f"Arrivals and departures per {per} ({'UTC' if per == 'hour' else zone})")
        ],
        facts=facts(ctx),
        notes=(
            ["There is no movement at an airport with this code."] if p.airport and not len(movements) else []
        )
        + notes(ctx, found),
    )


def facts(ctx: vz.Context) -> dict[str, float]:
    rows = ctx.sql("SELECT movement, evidence, count(*) FROM movements GROUP BY ALL").fetchall()
    count = {(movement, evidence): number for movement, evidence, number in rows}
    found = {
        "Arrivals observed": count.get(("arrival", "observed"), 0),
        "Arrivals inferred": count.get(("arrival", "inferred"), 0),
        "Departures observed": count.get(("departure", "observed"), 0),
        "Departures inferred": count.get(("departure", "inferred"), 0),
        "Touch-and-go or low pass": count.get(("touch-and-go or low pass", "observed"), 0),
    }
    if ctx.scope.recurring:
        ((hours,),) = ctx.sql('SELECT sum(epoch("end" - start)) / 3600 FROM scoped_times').fetchall()
        found["Hours counted"] = round(hours or 0, 1)
    return found


def notes(ctx: vz.Context, found: pa.Table) -> list[str]:
    ends = Counter(found["evidence"].to_pylist())
    texts = [
        "Observed: seen on the ground or below 150 m (500 ft) at the airport. Inferred: the track begins or ends low in"
        " the air, in line with the airport. About 1 in 100 of the inferred ones is wrong at large airports, 1 to 2 in 10"
        " at others.",
        f"Not counted: {ends['cut']:,} ends of tracks at the edge of the data, {ends['lost']:,} in the air near no fitting"
        f" airport, {ends['elsewhere']:,} on the ground elsewhere. Small airfields can have more movements than shown.",
        "Heliports count where a helicopter was slower than 36 km/h (20 kt) at most 500 m from one, or its track ended low"
        " within 2 km. A landing elsewhere, such as at an accident, can count for the airport around it.",
        "Times are the first or last contact near the ground, not landing or take-off.",
    ]
    if ctx.scope.altitude_min_m is not None or ctx.scope.altitude_max_m is not None:
        texts.append(
            "The altitude filter only selects flights. Each of them is counted with all its movements."
        )
    return texts


def chart(per: str) -> dict:
    """Arrivals upwards, departures downwards, inferred ones paler."""
    if per == "hour of the day":
        time = {"field": "hour", "type": "ordinal", "title": "Hour of the day", "axis": {"labelAngle": 0}}
    else:
        unit = "yearmonthdate" if per == "day" else "yearmonthdatehours"
        time = {"field": "begin", "type": "temporal", "timeUnit": unit, "title": None}
    return {
        "data": {"name": "counts"},
        "mark": "bar",
        "encoding": {
            "x": time,
            "y": {
                "field": "bar",
                "type": "quantitative",
                "aggregate": "sum",
                "title": "Departures | Arrivals",
                "axis": {"labelExpr": "format(abs(datum.value), ',')"},
            },
            "color": {"field": "movement", "type": "nominal", "title": None},
            "opacity": {
                "field": "evidence",
                "type": "ordinal",
                "sort": ["observed", "inferred"],
                "title": None,
                "scale": {"range": [1, 0.45]},
            },
            "tooltip": [
                time | {"title": "Time"},
                {"field": "movement", "type": "nominal", "title": "Movement"},
                {"field": "evidence", "type": "nominal", "title": "Evidence"},
                {"field": "number", "type": "quantitative", "aggregate": "sum", "title": "Number"},
            ],
        },
    }


RUNWAYS = """
    SELECT flight_id, movement, airport, runway, to_timestamp(second) AS time,
        CASE WHEN runway IS NULL THEN 'no clear runway' WHEN sure THEN 'on the runway' ELSE 'in line with it' END AS evidence
    FROM found ORDER BY flight_id, second"""

WITHOUT = """
    SELECT count(*) FILTER (movement = 'landing') AS landings, count(*) FILTER (movement = 'take-off') AS take_offs,
        count(*) FILTER (airport NOT IN (SELECT airport FROM runways)) AS unknown
    FROM found WHERE runway IS NULL"""

SHARES = """
    SELECT kind, count(*) FILTER (runway IS NULL) / count(*) AS without
    FROM found JOIN airports USING (airport)
    WHERE airport IN (SELECT airport FROM runways) AND kind IN ('large', 'medium', 'small')
    GROUP BY kind ORDER BY without"""


@plugin.flight_attributes(id="runways", title="Runways")
def runways(ctx: vz.Context) -> vz.Result:
    """Landings and take-offs with their airport and, where it is clear, their runway. A touch-and-go or a low pass is neither."""
    ctx.progress(0, "Looking for landings and take-offs")
    found = find_runways(ctx)
    ((landings, take_offs, unknown),) = ctx.sql(WITHOUT).fetchall()
    shares = ", ".join(f"{share:.0%} at {kind} airports" for kind, share in ctx.sql(SHARES).fetchall())
    table = ctx.table("runways", RUNWAYS).describe(
        "Runways",
        flight_id=vz.Column("Flight"),
        movement=vz.Column("Movement"),
        airport=vz.Column("Airport"),
        runway=vz.Column("Runway"),
        time=vz.Column("Threshold or lift-off", event=True),
        evidence=vz.Column("Seen"),
    )
    return vz.Result(
        tables=[table],
        facts={"Landings and take-offs": len(found), "Without a runway": landings + take_offs},
        notes=[
            f"{landings:,} of the landings and {take_offs:,} of the take-offs have no runway here, {unknown:,} of them at"
            " heliports and at airfields whose runways are not in the list. The others were not seen near enough, or two"
            " runways fit nearly as well, such as grass strips beside each other.",
            *(
                [
                    f"Without a clear runway at airports with known ones: {shares}. Compare the use of runways only with this"
                    " in mind: at small airfields the numbers are far too low."
                ]
                if shares
                else []
            ),
            "On the runway: at least two points on it. In line with it: only seen in the air. Checked by taking away the"
            " points near the airport from tracks whose runway is known: at most 3 in 1,000 were then wrong.",
            "The time of a landing is that over the threshold, to a few seconds; if the track ends before, it is reckoned"
            " from the speed. The time of a take-off is that of the lift-off, to about 20 s, reckoned back from the climb."
            " Without a clear runway it is the first or last contact near the ground.",
            "Runways are those of today. After a change of their numbers, older recordings get the new ones.",
        ],
    )
