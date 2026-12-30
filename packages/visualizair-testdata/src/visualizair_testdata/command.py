"""``visualizair testdata example``: a recording to try the program with."""

from __future__ import annotations

import argparse
import sys
import time

import visualizair as vz
from visualizair.terminal import LiveLine

from .example_day import example


def testdata(parser: argparse.ArgumentParser) -> None:
    """Adds the arguments. The engine finds this function through the entry point ``visualizair.commands``."""
    parser.description = "Make a recording to try visualizAIR with."
    commands = parser.add_subparsers(required=True, metavar="WHAT")

    made_up = commands.add_parser(
        "example",
        help="a made-up day over northern Germany: ready in half a minute, no internet needed",
        description="Make the example day: invented flights over northern Germany with real airports and runways. It needs no "
        "internet, is the same every time, and may be passed on (CC0).",
    )
    made_up.add_argument(
        "--out", default="example-day", metavar="DIR", help="folder of the new dataset [example-day]"
    )
    made_up.add_argument(
        "--overwrite", action="store_true", help="replace the dataset in DIR if there is one"
    )
    made_up.set_defaults(run=_example)

    moved = commands.add_parser(
        "adsblol", help="moved: see 'visualizair download adsblol-day'", add_help=False
    )
    moved.add_argument("rest", nargs=argparse.REMAINDER)
    moved.set_defaults(run=_adsblol)


def _example(args: argparse.Namespace) -> int:
    with _ProgressLine() as progress:
        dataset = example(args.out, overwrite=args.overwrite, progress=progress)
    _print_result(dataset)
    return 0


def _adsblol(args: argparse.Namespace) -> int:
    print(
        "Error: This moved: visualizair download adsblol-day --set date=2023-07-23\n"
        "It needs the package visualizair-downloads. 'visualizair download' shows whether you have it.",
        file=sys.stderr,
    )
    return 2


def _print_result(dataset: vz.Dataset) -> None:
    manifest = dataset.manifest
    size = sum(file["bytes"] for file in manifest["files"]) / 1e6
    flights, points = manifest["counts"]["flights"]["total"], manifest["rows"]["raw"]
    print(f"Dataset: {dataset.path}")
    print(f"{flights:,} flights, {points:,} points, {size:,.0f} MB")
    source = manifest["sources"][0]
    print(f"Source: {source['name']}, {source['licence']['name']}")


class _ProgressLine:
    """Progress on standard error: one line that is rewritten in a terminal, a line per step elsewhere."""

    def __init__(self) -> None:
        self._live = LiveLine() if sys.stderr.isatty() else None
        self._start = time.monotonic()
        self._last = ""

    def __enter__(self) -> _ProgressLine:
        return self

    def __exit__(self, *_) -> None:
        if self._live and self._last:
            print(file=sys.stderr)

    def __call__(self, fraction: float, text: str) -> None:
        step = text.split()[0]
        if self._live:
            self._live.show(f"{fraction:4.0%} {time.monotonic() - self._start:5.0f} s  {text[:100]}")
        elif step != self._last:
            print(f"{fraction:4.0%}  {text}", file=sys.stderr, flush=True)
        self._last = step
