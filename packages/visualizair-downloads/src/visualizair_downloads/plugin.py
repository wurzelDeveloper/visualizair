"""The plugin that visualizAIR finds when this package is installed.

This runs at every start of the program, so the modules of the sources load only what describes them. What a download needs,
``transport`` above all, is imported in ``fetch``. A test holds that.
"""

import visualizair as vz

from . import adsblol, opensky

plugin = vz.Plugin(
    id="downloads",
    api=1,
    title="Downloads",
    description="Recordings from adsb.lol and the OpenSky Network",
)

# A new source is named in SOURCES of its package, not here.
for source in (*adsblol.SOURCES, *opensky.SOURCES):
    plugin.trajectory_source(source)
