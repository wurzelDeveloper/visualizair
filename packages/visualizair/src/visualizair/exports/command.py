"""``visualizair export``."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from functools import partial
from pathlib import Path

from ..dataset import open_dataset
from ..labels.gold import counts_in_words
from ..plugins.commands import add_scope, in_thread, scope_of, use_labels
from ..plugins.context import Progress
from ..plugins.load import load
from . import FORMATS, LEVELS, export, terms
from .about import about_of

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
        action=argparse.BooleanOptionalAction,
        help="all positions of every flight that meets the filters, not only those that meet them too [only with --labels]",
    )
    parser.add_argument(
        "--implausible",
        action="store_true",
        help="keep positions and altitudes that no aircraft can have had, with a mark (only raw)",
    )
    labels = parser.add_argument_group(
        "labels: flights for teaching and testing a classifier, with what people have said about them"
    )
    labels.add_argument(
        "--labels",
        metavar="SET",
        help="a label set: only flights with a value in all its columns, as columns",
    )
    labels.add_argument(
        "--label-column",
        action="append",
        metavar="COLUMN",
        help="only this column of the set; can be repeated",
    )
    labels.add_argument(
        "--checked", action="store_true", help="only values on which two people or a decision agree"
    )
    labels.add_argument(
        "--carried", action="store_true", help="also values that were given for a longer or shorter flight"
    )
    labels.add_argument("--unlabelled", action="store_true", help="also flights without a value")
    labels.add_argument("--anonymous", action="store_true", help="without the names of the people")
    add_scope(parser)
    parser.set_defaults(run=_export, make_progress=make_progress)


def _export(args: argparse.Namespace) -> int:
    load(args.plugins)
    use_labels(args)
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
        labels=args.labels,
        label_columns=args.label_column,
        checked=args.checked,
        carried=args.carried,
        unlabelled=args.unlabelled,
        anonymous=args.anonymous,
    )
    progress = args.make_progress()
    try:
        files = in_thread(write, _PATIENCE_S, progress=progress)
    finally:
        progress.close()
    print(f"Written to {args.out}:")
    for file in files:
        size = file.stat().st_size
        print(
            f"  {file.relative_to(args.out.expanduser().absolute())}  {f'{size / 1e6:,.1f} MB' if size >= 1e5 else f'{size / 1e3:,.0f} kB'}"
        )
    if args.labels:
        for paragraph in counts_in_words((about_of(args.out.expanduser()) or {})["labels"]):
            print(f"\n{paragraph}")
    for sentence in terms(dataset).sentences:
        print(f"\n{sentence}")
    return 0
