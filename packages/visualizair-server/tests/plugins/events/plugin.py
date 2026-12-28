"""Attributes of flights, and what can go wrong with them."""

import os
import time
from pathlib import Path

import visualizair as vz

plugin = vz.Plugin(id="events", api=1, title="Events")


def attributes(function):
    return plugin.flight_attributes(id=function.__name__.replace("_", "-"), title="Some events")(function)


@attributes
def halves(ctx: vz.Context) -> vz.Table:
    """Two rows for each flight but the first."""
    ctx.progress(0.5, "Halving")
    return ctx.table(
        "halves",
        """SELECT flight_id, unnest(['first', 'second']) AS half, altitude_max_m AS height
           FROM flights WHERE callsign <> 'TEST0'""",
    ).describe(height=vz.Column("Height", "m"))


@attributes
def wait(ctx: vz.Context) -> vz.Table:
    ctx.progress(0.25, "Waiting")
    while not Path(os.environ["EVENTS_GO"]).exists():
        time.sleep(0.02)
    return ctx.table("t", "SELECT flight_id, 'old' AS value FROM flights")


@attributes
def many(ctx: vz.Context) -> vz.Table:
    return ctx.table(
        "t", "SELECT (SELECT min(flight_id) FROM flights) AS flight_id, range AS number FROM range(2100000)"
    )


@attributes
def too_many(ctx: vz.Context) -> vz.Table:
    return ctx.table("t", "SELECT 0 AS flight_id, true AS value FROM range(5000001)")


@attributes
def unknown_flight(ctx: vz.Context) -> vz.Table:
    return ctx.table("t", "SELECT 99 AS flight_id, true AS value")


@attributes
def mistake(ctx: vz.Context) -> vz.Table:
    print("before the mistake")
    return {}["missing"]


@plugin.analysis(id="uses")
def uses(ctx: vz.Context) -> vz.Result:
    ctx.attributes("events.halves", name="halves")
    return vz.Result(tables=[ctx.table("t", "SELECT half, count(*) AS n FROM halves GROUP BY half")])
