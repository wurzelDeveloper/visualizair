"""Plugins: how to write them (``visualizair as vz``), and how a program finds and runs them (this module).

    loaded = plugins.load(["my-plugins"])         # runs the code of all plugins; what is broken is in loaded.problems
    loaded.describe()                             # PluginInfo[] for the page, plain JSON
    analysis = loaded.analysis("density.map")
    result = plugins.execute(analysis, dataset, {"width_km": 5}, scope, progress, cancel=cancel)
    result.save(folder, {"id": ..., "dataset": ..., "datasetVersion": ...})

``fingerprint`` finds changes without running any code of a plugin, so a server can call it in its own process.
"""

from . import layers
from .context import Cancel, Context
from .define import Analysis, FlightAttributes, Plugin
from .errors import Cancelled, ParameterError, PluginError, Problem, problem_of
from .flight_attributes import attributes, execute_attributes, reads_labels, result_key
from .folders import cache_folder, config_folder, data_folder, results_folder, servers_folder
from .load import (
    Plugins,
    aero_readers,
    aero_sources,
    current,
    fingerprint,
    load,
    plugin_folders,
    profile_folders,
    readers,
    style_defaults,
    trajectory_sources,
)
from .names import find_attributes
from .recurring import Recurring
from .result import Chart, Result
from .run import execute, run
from .sample import sample_dataset
from .scope import Scope
from .tables import Column, Table, write_csv

__all__ = [
    "Analysis",
    "Cancel",
    "Cancelled",
    "Chart",
    "Column",
    "Context",
    "FlightAttributes",
    "ParameterError",
    "Plugin",
    "PluginError",
    "Plugins",
    "Problem",
    "Recurring",
    "Result",
    "Scope",
    "Table",
    "aero_readers",
    "aero_sources",
    "attributes",
    "cache_folder",
    "config_folder",
    "current",
    "data_folder",
    "execute",
    "execute_attributes",
    "find_attributes",
    "fingerprint",
    "layers",
    "load",
    "plugin_folders",
    "problem_of",
    "profile_folders",
    "readers",
    "reads_labels",
    "result_key",
    "results_folder",
    "run",
    "sample_dataset",
    "servers_folder",
    "style_defaults",
    "trajectory_sources",
    "write_csv",
]
