"""visualizAIR: import, store and query recorded air traffic.

import visualizair as vz

vz.inspect("data/EDDH")                      # what are these files, and what is unclear?
ds = vz.import_tracks("data/EDDH", "eddh")   # clean, split into flights, store
ds = vz.open("eddh")
ds.sql("SELECT callsign, start FROM flights WHERE altitude_max_m > 3000")

vz.run("density.map", ds, scope=vz.Scope(altitude_max_m=3000))    # an analysis of a plugin; own ones: docs/plugins.md
vz.download("SOURCE", "my-day", area=(9, 53, 11, 54))              # from a source of a plugin: visualizair download
vz.export(ds, "low", scope=vz.Scope(altitude_max_m=3000), format="csv")    # files for other programs
"""

__version__ = "0.1.0"

from . import aero, hexagons, labels, style
from .dataset import Dataset
from .dataset import open_dataset as open
from .exports import export
from .ingest.download import download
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
from .sources.base import Area, ImportOptions, Inspection, Licence, ReaderError
from .sources.download import (
    Download,
    DownloadContext,
    DownloadError,
    Estimate,
    Key,
    TrajectorySource,
)

__all__ = [
    "Area",
    "Chart",
    "Column",
    "Context",
    "Dataset",
    "Download",
    "DownloadContext",
    "DownloadError",
    "Estimate",
    "ImportOptions",
    "Inspection",
    "Key",
    "Licence",
    "OpenQuestions",
    "Plugin",
    "ReaderError",
    "Recurring",
    "Result",
    "Scope",
    "Table",
    "TrajectorySource",
    "aero",
    "attributes",
    "download",
    "export",
    "hexagons",
    "import_tracks",
    "inspect",
    "labels",
    "layers",
    "open",
    "run",
    "style",
]
