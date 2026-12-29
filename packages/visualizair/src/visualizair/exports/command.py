"""``visualizair export``."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from functools import partial
from pathlib import Path

from ..dataset import open_dataset
from ..plugins.commands import add_scope, in_thread, scope_of
from ..plugins.context import Progress
from ..plugins.load import load
from . import FORMATS, LEVELS, export, terms

#: To remove the files that are not finished.
_PATIENCE_S = 20


def add_export(parser: argparse.ArgumentParser, make_progress: Callable[[], Progress]) -> None:
    parser.description = (
        "Write the flights and positions that the filters leave into a new folder, for R, Python, QGIS, Excel and other"
        " programs. README.txt in it says what every column means and whether the data may be passed on."
    )
    parser.add_argument("dataset", metavar="DATASET", help="folder of the dataset")
    parser.add_argument("--out", required=True, type=Path, metavar="DIR", help="the new folder")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an older export in DIR, unless other files have been put there",
    )
    parser.add_argument(
        "--format",
        choices=FORMATS,
        default="parquet",
        help="parquet or csv: tables that can be imported again; geojson: lines for maps such as QGIS; traffic: for the"
        " Python library traffic [parquet]",
    )
    parser.add_argument(
        "--level",
        choices=LEVELS,
        default="raw",
        help="raw: every position; 5s and 30s: fewer, for smaller files [raw]",
    )
    parser.add_argument("--flights-only", action="store_true", help="only the list of flights")
    parser.add_argument(
        "--whole-flights",
        action="store_true",
        help="all positions of every flight that meets the filters, not only those that meet them too",
    )
    parser.add_argument(
        "--implausible",
        action="store_true",
        help="keep positions and altitudes that no aircraft can have had, with a mark (only raw)",
    )
    add_scope(parser)
    parser.set_defaults(run=_export, make_progress=make_progress)


def _export(args: argparse.Namespace) -> int:
    load(args.plugins)
    dataset = open_dataset(args.dataset)
    write = partial(
        export,
        dataset,
        args.out,
        scope=scope_of(args),
        format=args.format,
        level=args.level,
        points=not args.flights_only,
        whole_flights=args.whole_flights,
        implausible=args.implausible,
        overwrite=args.overwrite,
    )
    progress = args.make_progress()
    try:
        files = in_thread(write, _PATIENCE_S, progress=progress)
    finally:
        progress.close()
    print(f"Written to {args.out}:")
    for file in files:
        size = file.stat().st_size
        print(f"  {file.name}  {f'{size / 1e6:,.1f} MB' if size >= 1e5 else f'{size / 1e3:,.0f} kB'}")
    for sentence in terms(dataset).sentences:
        print(f"\n{sentence}")
    return 0
