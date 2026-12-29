"""visualizAIR: import, store and query recorded air traffic.

import visualizair as vz

vz.inspect("data/EDDH")                      # what are these files, and what is unclear?
ds = vz.import_tracks("data/EDDH", "eddh")   # clean, split into flights, store
ds = vz.open("eddh")
ds.sql("SELECT callsign, start FROM flights WHERE altitude_max_m > 3000")

vz.run("density.map", ds, scope=vz.Scope(altitude_max_m=3000))    # an analysis of a plugin; own ones: docs/plugins.md
vz.export(ds, "low", scope=vz.Scope(altitude_max_m=3000), format="csv")    # files for other programs
"""

__version__ = "0.1.0"

from . import aero, hexagons, style
from .dataset import Dataset
from .dataset import open_dataset as open
from .exports import export
from .ingest.run import OpenQuestions, import_tracks
from .ingest.run import inspect_tracks as inspect
from .plugins import (
    Chart,
    Column,
    Context,
    Plugin,
    Recurring,
    Result,
    Scope,
    Table,
    attributes,
    layers,
    run,
)
from .sources.base import Area, ImportOptions, Inspection, ReaderError

__all__ = [
    "Area",
    "Chart",
    "Column",
    "Context",
    "Dataset",
    "ImportOptions",
    "Inspection",
    "OpenQuestions",
    "Plugin",
    "ReaderError",
    "Recurring",
    "Result",
    "Scope",
    "Table",
    "aero",
    "attributes",
    "export",
    "hexagons",
    "import_tracks",
    "inspect",
    "layers",
    "open",
    "run",
    "style",
]
