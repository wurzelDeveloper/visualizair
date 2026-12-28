"""For the end-to-end tests: attributes of the flights in the recording "days", and two that do not get ready."""

import time

import visualizair as vz

plugin = vz.Plugin(id="moves", api=1, title="Moves")

#: Callsign, airport, movement, runway, minutes after the plan. They happen a minute after the start or before the end.
#: SUN1 has none, FRI1 and MON1 have two.
MOVES = """
    ('FRI1', 'EDDH', 'departure', '23', 4.0), ('FRI1', 'EDDM', 'landing', '08L', 12.5),
    ('FRI2', 'EDDH', 'landing', '05', 0.0), ('SAT1', 'EDDH', 'landing', '23', -3.0),
    ('SAT2', 'EDDF', 'departure', '25C', 31.0), ('SUN2', 'EDDF', 'landing', '25C', 8.0),
    ('MON1', 'EDDF', 'departure', '25C', 1.0), ('MON1', 'EDDH', 'landing', '23', 6.0),
    ('MON2', 'EDDH', 'landing', '05', NULL)"""


@plugin.flight_attributes(id="runways", title="Runway use")
def runways(ctx: vz.Context) -> vz.Table:
    """Departures and landings, as the tests need them."""
    return ctx.table(
        "runways",
        f"""SELECT flight_id, airport, movement, runway, late,
                CASE movement WHEN 'landing' THEN "end" - INTERVAL 1 MINUTE ELSE start + INTERVAL 1 MINUTE END AS time
            FROM flights JOIN (VALUES {MOVES}) AS moves(callsign, airport, movement, runway, late) USING (callsign)""",
    ).describe(
        airport=vz.Column("Airport"),
        movement=vz.Column("Movement"),
        runway=vz.Column("Runway"),
        late=vz.Column("Late", unit="min"),
        time=vz.Column("At", event=True),
    )


@plugin.flight_attributes(id="broken", title="Broken attributes")
def broken(ctx: vz.Context) -> vz.Table:
    """Has a mistake."""
    return {}["nothing"]


@plugin.flight_attributes(id="slow", title="Slow attributes")
def slow(ctx: vz.Context) -> vz.Table:
    """Takes a minute."""
    for step in range(600):
        ctx.progress(step / 600, "Looking at each flight")
        time.sleep(0.1)
    return ctx.table("slow", "SELECT flight_id, true AS done FROM flights")
