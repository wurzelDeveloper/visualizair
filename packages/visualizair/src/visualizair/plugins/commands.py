"""``visualizair run``, ``visualizair attributes`` and ``visualizair plugin list | new | check``."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import warnings
from collections.abc import Callable
from concurrent.futures import Future, wait
from pathlib import Path
from typing import Any

from .. import shell
from ..dataset import Dataset, open_dataset
from ..disk import files_like
from ..exports.terms import terms
from ..model import FT
from .check import check_plugin
from .context import Cancel, Progress
from .create import create_plugin
from .define import Analysis, FlightAttributes, Plugin
from .errors import ParameterError, problem_of
from .export import export
from .flight_attributes import execute_attributes
from .load import load
from .names import find_attributes
from .recurring import Recurring
from .result import Result
from .run import execute
from .scope import Scope


def add_folder_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--plugins",
        action="append",
        default=[],
        metavar="DIR",
        help="also use this plugin, or the plugins in this folder",
    )


def add_labels_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--labels-from",
        action="append",
        default=[],
        type=Path,
        metavar="DIR",
        help="also use the label sets in this folder",
    )


def use_labels(args: argparse.Namespace) -> None:
    from .. import labels

    labels.use_folders(args.labels_from)
    for problem in labels.problems():
        warnings.warn(problem, stacklevel=2)


def use_folders(args: argparse.Namespace) -> None:
    """For commands that find the readers and sources of the usual plugins by themselves."""
    if args.plugins:
        for problem in load(args.plugins).problems:
            warnings.warn(f"A plugin cannot be used. {problem}", stacklevel=2)


def add_run(parser: argparse.ArgumentParser, make_progress: Callable[[], Progress]) -> None:
    parser.description = (
        "Run an analysis and print its result. 'visualizair plugin list' shows what there is."
    )
    parser.add_argument("analysis", metavar="ANALYSIS", help="such as density.map")
    parser.add_argument("dataset", metavar="DATASET", help="folder of the dataset")
    parser.add_argument(
        "--set", action="append", default=[], type=_setting, metavar="NAME=VALUE", help="a parameter"
    )
    _add_output(parser, "write tables and charts into this folder")
    add_scope(parser)
    parser.set_defaults(run=_run, make_progress=make_progress)


def add_scope(parser: argparse.ArgumentParser) -> None:
    """The filters, for ``scope_of``."""
    add_folder_option(parser)
    add_labels_option(parser)
    scope = parser.add_argument_group("only a part of the traffic")
    scope.add_argument("--start", metavar="TIME", help="such as 2025-07-10T06:00, UTC")
    scope.add_argument("--end", metavar="TIME")
    scope.add_argument("--altitude-min-ft", type=float, metavar="NUMBER")
    scope.add_argument("--altitude-max-ft", type=float, metavar="NUMBER")
    scope.add_argument(
        "--where", metavar="SQL", help="condition on the table flights, such as \"typecode = 'A320'\""
    )
    scope.add_argument(
        "--attributes",
        nargs=2,
        action="append",
        default=[],
        metavar=("NAME", "SQL"),
        help="condition on what is known about flights: airports.runways \"runway = '23'\", points.squawk"
        " \"value = '7000'\", or labels.SET.COLUMN \"value = 'vfr'\"",
    )
    scope.add_argument("--days", metavar="DAYS", help="weekdays that count, such as Mon-Fri or Sat,Sun")
    scope.add_argument("--time", metavar="FROM-TO", help="hours that count on each day, such as 06:00-09:00")
    scope.add_argument("--zone", metavar="ZONE", help="of --days and --time, such as Europe/Berlin [UTC]")


def scope_of(args: argparse.Namespace) -> Scope:
    return Scope(
        start=args.start,
        end=args.end,
        altitude_min_m=None if args.altitude_min_ft is None else args.altitude_min_ft * FT,
        altitude_max_m=None if args.altitude_max_ft is None else args.altitude_max_ft * FT,
        where=args.where,
        recurring=_recurring(args),
        attributes=dict(args.attributes),
    )


def add_attributes(parser: argparse.ArgumentParser, make_progress: Callable[[], Progress]) -> None:
    parser.description = (
        "Print or save what is known about each flight: by a plugin, such as the runways it used, from its positions, such"
        " as points.squawk, or from the labels of people, labels.SET.COLUMN. 'visualizair plugin list' and"
        " 'visualizair labels list' show what there is."
    )
    parser.add_argument("attributes", metavar="NAME", help="such as airports.runways")
    parser.add_argument("dataset", metavar="DATASET", help="folder of the dataset")
    _add_output(parser, "write the table into this folder, as CSV and Parquet")
    add_folder_option(parser)
    add_labels_option(parser)
    parser.set_defaults(run=_attributes, make_progress=make_progress)


def _add_output(parser: argparse.ArgumentParser, text: str) -> None:
    parser.add_argument("--out", type=Path, metavar="DIR", help=text)
    parser.add_argument("--overwrite", action="store_true", help="replace files in the folder of --out")


def add_plugin(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "See, create and check plugins: own analyses, attributes of flights, layers, panels and readers."
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    known = commands.add_parser("list", help="show all plugins, what they can do and what is wrong")
    add_folder_option(known)
    known.set_defaults(run=_list)
    new = commands.add_parser("new", help="create a plugin that works, to start from")
    new.add_argument("name", metavar="NAME", help="small letters, digits and -, such as slow-traffic")
    new.add_argument("--in", dest="folder", type=Path, metavar="DIR", help="default: your plugin folder")
    new.add_argument(
        "--typescript", action="store_true", help="web part in TypeScript; building it needs Node"
    )
    new.set_defaults(run=_new)
    check = commands.add_parser("check", help="load a plugin and try it on a small recording")
    check.add_argument("folder", type=Path, metavar="DIR")
    check.set_defaults(run=_check)


def _setting(text: str) -> tuple[str, str]:
    name, equals, value = text.partition("=")
    if not (name and equals):
        raise argparse.ArgumentTypeError("needs the form name=value, such as width_km=5")
    return name, value


def _run(args: argparse.Namespace) -> int:
    # Without a screen or with one: figures are only written into files.
    os.environ.setdefault("MPLBACKEND", "Agg")
    use_labels(args)
    loaded = load(args.plugins)
    analysis = loaded.analysis(args.analysis)
    dataset = open_dataset(args.dataset)
    scope = scope_of(args)
    return _calculate(
        args,
        analysis,
        dataset,
        lambda **options: execute(analysis, dataset, dict(args.set), scope, **options),
    )


def _attributes(args: argparse.Namespace) -> int:
    use_labels(args)
    load(args.plugins)
    dataset = open_dataset(args.dataset)
    attributes = find_attributes(args.attributes, dataset)
    return _calculate(
        args, attributes, dataset, lambda **options: execute_attributes(attributes, dataset, **options)
    )


def _recurring(args: argparse.Namespace) -> Recurring | None:
    if args.days is None and args.time is None:
        if args.zone is not None:
            raise ParameterError("--zone is the zone of --days and --time. Add one of them.")
        return None
    start, dash, end = (args.time or "").partition("-")
    if args.time is not None and not (start and dash and end):
        raise ParameterError(f"--time needs a beginning and an end, such as 06:00-09:00, not {args.time!r}")
    return Recurring(args.days, start or None, end or None, args.zone or "UTC")


def _calculate(
    args: argparse.Namespace,
    wanted: Analysis | FlightAttributes,
    dataset: Dataset,
    calculate: Callable[..., Result],
) -> int:
    """Calculate, print and write the result."""
    progress = args.make_progress()
    try:
        result = in_thread(calculate, progress=progress)
    except ParameterError:
        raise
    except (Exception, SystemExit) as error:
        problem = problem_of(error, wanted.plugin.folder, wanted.name)
        print(f"{problem.detail}\nError in {problem}", file=sys.stderr)
        return 1
    finally:
        progress.close()
    print(result)
    if args.out:
        origin = terms(dataset)
        files = export(result, args.out, origin, args.overwrite)
        print(f"\nWritten to {args.out}: {', '.join(file.name for file in files)}")
        print("\n".join(origin.sentences))
    return 0


def in_thread(calculate: Callable[..., Any], patience: float = 2, **options: Any) -> Any:
    """``calculate`` gets a ``cancel`` and has ``patience`` seconds to end after Ctrl+C.

    In a thread, because DuckDB does not notice Ctrl+C in every query. The main thread does, and cancels."""
    cancel, outcome = Cancel(), Future()

    def work() -> None:
        try:
            outcome.set_result(calculate(**options, cancel=cancel))
        except BaseException as error:
            outcome.set_exception(error)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    # The result says when the work is done. The thread does not: Python 3.11 takes it for ended after Ctrl+C in join().
    try:
        while not wait([outcome], 0.2).done:  # without a limit Windows would not deliver Ctrl+C
            pass
    except KeyboardInterrupt:
        cancel.cancel()
        if not wait([outcome], patience).done:
            # Python code that asks for nothing goes on, and ending Python around it can crash.
            print("\nCancelled. Nothing was written.", file=sys.stderr, flush=True)
            sys.stdout.flush()
            os._exit(130)
        # It still lets go of its queries. Before Python 3.12 the program crashes if it ends during that.
        thread.join(patience)
        raise
    return outcome.result()


def _list(args: argparse.Namespace) -> int:
    loaded = load(args.plugins)
    for plugin in loaded.plugins:
        print(f"{plugin.id}  {plugin.title}  ({'bundled' if plugin.bundled else plugin.folder})")
        for analysis in plugin.analyses.values():
            print(f"  {analysis.name}  {analysis.title}")
            for name, field in analysis.answer()["parameters"]["properties"].items():
                print(f"    {name} = {field['default']}  {_explained(field)}".rstrip())
        for attributes in plugin.attributes.values():
            print(f"  {attributes.name}  {attributes.title}  (attributes of flights)")
        for part in _other_parts(plugin):
            print(f"  {part}")
    if not loaded.plugins:
        print("There is no plugin yet. Create one with: visualizair plugin new NAME")
    for problem in loaded.problems:
        print(f"\n{problem.message if problem.hint else f'Problem in {problem}'}", file=sys.stderr)
    return 0 if all(problem.hint for problem in loaded.problems) else 1


def _explained(field: dict[str, Any]) -> str:
    choices = f"one of {', '.join(map(str, field['enum']))}" if "enum" in field else ""
    return ", ".join(part for part in (field.get("title"), choices, field.get("description")) if part)


def _other_parts(plugin: Plugin) -> list[str]:
    parts = [f"reader {id}: {reader.title}" for id, reader in plugin.readers.items()]
    parts += [
        f"source of recordings {id}: {source.title}" for id, source in plugin.trajectory_sources.items()
    ]
    parts += [
        f"source of aeronautical data {id}: {source.title}" for id, source in plugin.aero_sources.items()
    ]
    parts += [
        f"reader of aeronautical data {id}: {reader.title}" for id, reader in plugin.aero_readers.items()
    ]
    if plugin.web_folder:
        parts.append("layers and panels for the page")
    if plugin.folder:
        parts += [f"table profile {file.stem}" for file in files_like(plugin.folder / "profiles", "*.toml")]
    return parts


def _new(args: argparse.Namespace) -> int:
    folder = _as_others_see_it(create_plugin(args.name, args.folder, args.typescript))
    path = shell.quote(str(folder))
    own = "" if args.folder is None else f" --plugins {path}"
    print(f"Created {folder}")
    print("\nTry it:")
    print(f"  visualizair plugin check {path}")
    print(f"  visualizair run {args.name}.slow DATASET{own}")
    print(f"  visualizair serve DATASETS{own}")
    print(
        "\nplugin.py holds the analysis and what the page can filter by, web/index.js the layer and the panel."
        " Save a file and the page reloads it."
    )
    if args.typescript:
        # Without cd and &&, which not every terminal of Windows understands. And "npm" alone is a script that it often refuses.
        npm = "npm.cmd" if sys.platform == "win32" else "npm"
        print("The web part is built from src/index.ts:")
        print(f"  {npm} --prefix {path} install")
        print(f"  {npm} --prefix {path} run watch")
    return 0


def _as_others_see_it(folder: Path) -> Path:
    """Python from the Microsoft Store writes into a folder of its own what should be below AppData. Only there an editor
    finds it."""
    real = Path(os.path.realpath(folder)) if sys.platform == "win32" else folder
    return real if "LocalCache" in real.parts else folder


def _check(args: argparse.Namespace) -> int:
    began, wrong = time.monotonic(), 0
    for finding in check_plugin(args.folder):
        wrong += not finding.ok
        print(f"{'ok     ' if finding.ok else 'PROBLEM'}  {finding.text}", flush=True)
        if finding.detail:
            print("".join(f"         {line}\n" for line in finding.detail.splitlines()), end="")
    seconds = time.monotonic() - began
    print(f"\n{'Everything works' if not wrong else f'{wrong} to repair'} ({seconds:.1f} s)")
    return 1 if wrong else 0
