"""Labels: what people say about flights, for research and as gold data for machine learning.

    from visualizair import labels

    s = labels.create("EDDH flight rules", by="lt")
    s.add_column("Flight rules", "choice", ["VFR", "IFR", "Unclear"], by="lt")
    s.set(ds, 17, "flight-rules", "vfr", by="lt")
    s.table("flight-rules", ds)                       # one row per labelled flight, and how sure it is
    vz.Scope(attributes={"labels.eddh-flight-rules.flight-rules": "value = 'vfr'"})

A set is a folder with plain text files to which lines are only ever added (``files``). A label names an aircraft and a
time, never the number of a flight, so it survives a new import. ``rules`` says what counts for a flight.
"""

from .files import About
from .labelset import Change, ColumnSummary, LabelSet, State, Summary
from .model import KINDS, Kind, LabelColumn, LabelError, LabelValue, NotSaved, person_name
from .places import create, me, named, problems, set_me, sets, use_folders, version, versions
from .places import new_folder as folder
from .places import open_set as open

__all__ = [
    "KINDS",
    "About",
    "Change",
    "ColumnSummary",
    "Kind",
    "LabelColumn",
    "LabelError",
    "LabelSet",
    "LabelValue",
    "NotSaved",
    "State",
    "Summary",
    "create",
    "folder",
    "me",
    "named",
    "open",
    "person_name",
    "problems",
    "set_me",
    "sets",
    "use_folders",
    "version",
    "versions",
]
