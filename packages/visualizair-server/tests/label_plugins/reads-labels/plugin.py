"""Analyses with and without labels of flights."""

import os
import time
from pathlib import Path

import visualizair as vz

plugin = vz.Plugin(id="reads-labels", api=1, title="Reads labels")


@plugin.analysis(id="count", labels=True)
def count(ctx: vz.Context) -> vz.Result:
    """How many flights are VFR, after the file LABELS_GO is there."""
    ctx.progress(0.25, "Waiting")
    while not Path(os.environ["LABELS_GO"]).exists():
        time.sleep(0.02)
    ctx.attributes("labels.rules.rules", name="rules")
    ((vfr,),) = ctx.sql("SELECT count(*) FROM rules WHERE value = 'vfr'").fetchall()
    return vz.Result(facts={"VFR": vfr})


@plugin.analysis(id="plain")
def plain(ctx: vz.Context) -> vz.Result:
    return vz.Result(facts={"Flights": ctx.flights})
