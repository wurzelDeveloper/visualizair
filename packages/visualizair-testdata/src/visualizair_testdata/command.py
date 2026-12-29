"""``visualizair testdata example | adsblol``: recordings to try the program with."""

from __future__ import annotations

import argparse
import sys
import time

import visualizair as vz

from .adsblol_days import adsblol, download_folder
from .example_day import example


def testdata(parser: argparse.ArgumentParser) -> None:
    """Adds the arguments. The engine finds this function through the entry point ``visualizair.commands``."""
    parser.description = "Make or download recordings to try visualizAIR with."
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

    real = commands.add_parser(
        "adsblol",
        help="a real day from adsb.lol, 1 to 5 GB to download",
        description="Download a real day of adsb.lol from GitHub and import it. If the download breaks, the same command "
        "continues it. The data has the licence ODbL 1.0.",
    )
    real.add_argument("date", metavar="DATE", help="day in UTC such as 2023-07-23; the first is 2023-02-16")
    real.add_argument(
        "--area",
        metavar="W,S,E,N",
        type=_area,
        help="import only this box, in degrees, such as 5.5,47,15.5,55.5; without it the whole world",
    )
    real.add_argument("--out", metavar="DIR", help="folder of the new dataset [adsblol-DATE]")
    real.add_argument("--overwrite", action="store_true", help="replace the dataset in DIR if there is one")
    real.add_argument(
        "--download-to", metavar="DIR", help="where to put the archive during the import [beside the dataset]"
    )
    real.add_argument(
        "--keep", action="store_true", help="keep the archive after the import, for example for another area"
    )
    real.set_defaults(run=_adsblol)


def _area(text: str) -> tuple[float, ...]:
    try:
        west, south, east, north = map(float, text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("needs four numbers W,S,E,N such as 9.3,53.2,10.7,54.0") from None
    return west, south, east, north


def _example(args: argparse.Namespace) -> int:
    with _ProgressLine() as progress:
        dataset = example(args.out, overwrite=args.overwrite, progress=progress)
    _print_result(dataset)
    return 0


def _adsblol(args: argparse.Namespace) -> int:
    try:
        with _ProgressLine() as progress:
            dataset = adsblol(
                args.date,
                args.out,
                area=args.area,
                download_to=args.download_to,
                keep=args.keep,
                overwrite=args.overwrite,
                progress=progress,
                announce=progress.say,
            )
    except KeyboardInterrupt:
        print(
            "Stopped. No dataset was written. What was downloaded stays: run the same command again to continue.",
            file=sys.stderr,
        )
        return 130
    if args.keep:
        print(f"Archive: {download_folder(args.date, dataset.path, args.download_to)}")
    _print_result(dataset)
    return 0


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
        self._live = sys.stderr.isatty()
        self._start = time.monotonic()
        self._last = ""
        self._next = 0.0

    def __enter__(self) -> _ProgressLine:
        return self

    def __exit__(self, *_) -> None:
        if self._live and self._last:
            print(file=sys.stderr)

    def __call__(self, fraction: float, text: str) -> None:
        now = time.monotonic()
        step = text.split()[0]
        if self._live:
            print(
                f"\r\033[K{fraction:4.0%} {now - self._start:5.0f} s  {text[:100]}",
                end="",
                file=sys.stderr,
                flush=True,
            )
        elif step != self._last or now > self._next:  # in a log a download still shows that it is alive
            self._next = now + 30
            print(f"{fraction:4.0%}  {text}", file=sys.stderr, flush=True)
        self._last = step

    def say(self, text: str) -> None:
        print(text, file=sys.stderr, flush=True)
