"""Command line: ``visualizair inspect | import | download | keys | info | run | attributes | labels | export | plugin |
aero``, and commands that other packages add.

A package adds a command with an entry point in the group ``visualizair.commands``: the name of the command, and a
function that gets its parser, adds the arguments and sets ``run``. It is loaded only when the command is used.
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
import warnings
from collections.abc import Sequence
from dataclasses import replace
from importlib.metadata import entry_points
from typing import Any, get_args

import visualizair as vz

from . import keys, plugins, shell
from .aero import commands as aero_commands
from .exports import command as export_command
from .exports.terms import sources_of
from .ingest.inputs import make_options
from .ingest.run import import_from
from .labels import commands as label_commands
from .plugins import commands as plugin_commands
from .sources import commands as source_commands
from .sources.base import ImportOptions, Question, ReaderError
from .terminal import LiveLine, finishing, prepare_output

#: Options that need another form on the command line than one value.
_SPECIAL = ("columns", "units", "area")
#: Commands of packages that a user may not have: what they do, and the package.
_ELSEWHERE = {"serve": ("show datasets in the browser", "visualizair-server")}


def main(arguments: Sequence[str] | None = None) -> int:
    prepare_output()
    given = _join_area(sys.argv[1:] if arguments is None else arguments)
    parser = _parser(given[0] if given else "")
    args, unknown = parser.parse_known_args(given)
    if unknown and args.run is not _not_installed:
        # One of them can be a key, which must not get into the log of a script.
        advice = getattr(args, "unknown", None)
        parser.error(advice or f"unrecognized arguments: {' '.join(unknown)}")
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # so that a killed import also cleans up
    warnings.showwarning = lambda message, *_: print(keys.mask(f"Note: {message}"), file=sys.stderr)
    try:
        return args.run(args)
    except vz.OpenQuestions as error:
        _print_questions(error.questions, sys.stderr)
    except (ReaderError, plugins.PluginError, plugins.ParameterError, OSError) as error:
        print(keys.mask(f"Error: {error}"), file=sys.stderr)
    except (KeyboardInterrupt, RuntimeError) as error:
        # DuckDB turns Ctrl+C during a query into a RuntimeError.
        if isinstance(error, RuntimeError) and "interrupted" not in str(error):
            raise
        print("\nCancelled. Nothing was written.", file=sys.stderr)
        return 130
    return 2


# --- Arguments --------------------------------------------------------------------------------------------------


def _parser(wanted: str = "") -> argparse.ArgumentParser:
    """``wanted`` is the command that will run. Those of other packages are only loaded for it."""
    parser = argparse.ArgumentParser(
        prog="visualizair", description="Import, store and query recorded air traffic."
    )
    parser.add_argument("--version", action="version", version=vz.__version__)
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    options = _option_parser()

    inspect = commands.add_parser(
        "inspect", parents=[options], help="show what files are and what is unclear, without writing anything"
    )
    inspect.set_defaults(run=_inspect)
    load = commands.add_parser("import", parents=[options], help="import files into a new dataset")
    load.add_argument("--out", required=True, metavar="DIR", help="folder of the new dataset")
    load.add_argument("--overwrite", action="store_true", help="replace the dataset in DIR if there is one")
    load.set_defaults(run=_import)
    for command in (inspect, load):
        command.add_argument("paths", nargs="+", metavar="PATH", help="file, folder or wildcard")
        plugin_commands.add_folder_option(command)
    source_commands.add_download(
        commands.add_parser(
            "download", help="download a recording from a source, and import it", add_help=False
        ),
        *(_ProgressLine, _area, _print_dataset),
    )
    source_commands.add_keys(commands.add_parser("keys", help="your keys for sources that need one"))
    info = commands.add_parser("info", help="show what is in a dataset")
    info.add_argument("dataset", metavar="DATASET")
    info.set_defaults(run=_info)
    plugin_commands.add_run(commands.add_parser("run", help="run an analysis on a dataset"), _ProgressLine)
    plugin_commands.add_attributes(
        commands.add_parser("attributes", help="show what is known about each flight"), _ProgressLine
    )
    label_commands.add_labels(commands.add_parser("labels", help="what people say about flights"))
    export_command.add_export(
        commands.add_parser("export", help="write flights and positions for other programs"), _ProgressLine
    )
    plugin_commands.add_plugin(commands.add_parser("plugin", help="list, create and check plugins"))
    aero_commands.add_aero(
        commands.add_parser("aero", help="airspaces, navaids and points: download, add, list"), _ProgressLine
    )
    _add_commands(commands, wanted)
    return parser


def _add_commands(commands: Any, wanted: str) -> None:
    found = {entry.name: entry for entry in entry_points(group="visualizair.commands")}
    for name in sorted(found.keys() | _ELSEWHERE.keys()):
        if name in commands.choices:
            continue
        text, package = _ELSEWHERE.get(name, ("", ""))
        if name in found:
            added = commands.add_parser(name, help=text or f"from the package {found[name].dist.name}")
            if name == wanted:
                found[name].load()(added)
        else:
            added = commands.add_parser(name, help=f"{text} (needs the package {package})", add_help=False)
            added.set_defaults(run=_not_installed, command=name, package=package)


def _not_installed(args: argparse.Namespace) -> int:
    print(
        # Not the name alone behind "pip install": it is not on PyPI, where somebody else could take it.
        f"Error: 'visualizair {args.command}' needs one more package. To install it, type this in the folder of"
        f" visualizAIR: pip install ./packages/{args.package}",
        file=sys.stderr,
    )
    return 2


def _option_parser() -> argparse.ArgumentParser:
    """One flag per field of ``ImportOptions``. Flags that are not given stay absent, so defaults live in one place."""
    parser = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    group = parser.add_argument_group("import options")
    group.add_argument("--area", type=_area, metavar="W,S,E,N", help="keep only this box, in degrees")
    group.add_argument(
        "--column", action="append", type=_pair, metavar="ROLE=NAME", help="which column holds a role"
    )
    group.add_argument("--unit", action="append", type=_pair, metavar="ROLE=UNIT", help="unit of a column")
    for name, field in ImportOptions.model_fields.items():
        if name in _SPECIAL:
            continue
        text = " ".join(part for part in (field.description, _default_text(field.default)) if part)
        if field.annotation is bool:
            group.add_argument(_flag(name), action=argparse.BooleanOptionalAction, help=text)
        else:
            group.add_argument(_flag(name), metavar=_metavar(field.annotation), help=text)
    return parser


def _flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def _default_text(default: Any) -> str:
    return "" if default is None else f"[{default}]"


def _metavar(annotation: Any) -> str:
    kinds = {getattr(kind, "__name__", "") for kind in (annotation, *get_args(annotation))}
    if "datetime" in kinds:
        return "TIME"
    return "NUMBER" if kinds & {"int", "float"} else "TEXT"


def _join_area(arguments: Sequence[str]) -> list[str]:
    """Write ``--area -10,50,5,55`` as one word; argparse would take the leading minus for another flag."""
    joined: list[str] = []
    for argument in arguments:
        if joined and joined[-1] == "--area":
            joined[-1] += f"={argument}"
        else:
            joined.append(argument)
    return joined


def _area(text: str) -> tuple[float, ...]:
    try:
        west, south, east, north = map(float, text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("needs four numbers W,S,E,N such as 9.3,53.2,10.7,54.0") from None
    return west, south, east, north


def _pair(text: str) -> tuple[str, str]:
    role, equals, value = text.partition("=")
    if not (role and equals and value):
        raise argparse.ArgumentTypeError("needs the form role=value, such as altitude=ft")
    return role, value


def _options(args: argparse.Namespace) -> dict[str, Any]:
    given = vars(args)
    options = {
        name: given[name] for name in ImportOptions.model_fields if name in given and name not in _SPECIAL
    }
    if "area" in given:
        options["area"] = given["area"]
    options["columns"] = dict(given.get("column", ()))
    options["units"] = dict(given.get("unit", ()))
    return options


# --- Commands ---------------------------------------------------------------------------------------------------


def _inspect(args: argparse.Namespace) -> int:
    plugin_commands.use_folders(args)
    found = vz.inspect(args.paths, **_options(args))
    print(replace(found, questions=[]))  # they follow with the flags that answer them
    if found.free_columns and "altitude" in found.free_roles:
        print(
            "\nTo name the column with the altitude and its unit: --column altitude=NAME --unit altitude=ft"
        )
    if not found.ready:
        print()
        _print_questions(found.questions, sys.stdout)
    return 0


def _import(args: argparse.Namespace) -> int:
    plugin_commands.use_folders(args)
    progress = _ProgressLine()
    try:
        with finishing() as begin:
            dataset = import_from(
                args.paths,
                args.out,
                make_options(_options(args)),
                overwrite=args.overwrite,
                progress=progress,
                finishing=begin,
            )
    finally:
        progress.close()
    _print_dataset(dataset)
    return 0


def _info(args: argparse.Namespace) -> int:
    _print_dataset(vz.open(args.dataset))
    return 0


class _ProgressLine:
    """Progress on standard error: one line that is rewritten in a terminal, a line per step elsewhere."""

    def __init__(self) -> None:
        self._start = time.monotonic()
        self._live = LiveLine() if sys.stderr.isatty() else None
        self._last = ""
        self._next = 0.0

    def __call__(self, fraction: float, text: str) -> None:
        if self._live:
            seconds = time.monotonic() - self._start
            self._live.show(f"{fraction:4.0%} {seconds:5.0f} s  {text[:100]}")
        elif (step := text.split()[0]) != self._last or time.monotonic() > self._next:
            self._last = step
            self._next = time.monotonic() + 30  # in a log, long work still shows that it is alive
            print(f"{fraction:4.0%}  {text}", file=sys.stderr, flush=True)

    def close(self) -> None:
        if self._live:
            print(file=sys.stderr)


# --- Output -----------------------------------------------------------------------------------------------------


def _print_table(rows: Sequence[tuple[str, str]], indent: str = "") -> None:
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        print(f"{indent}{label:<{width}}  {value}")


def _print_questions(questions: Sequence[Question], file) -> None:
    print("The import needs these answers first:", file=file)
    for question in questions:
        print(f"\n  {question.text}\n    Answer with: {_answer(question)}", file=file)


def _answer(question: Question) -> str:
    """The flag that answers a question, with every possible answer."""
    flag = {"columns": "--column", "units": "--unit"}.get(question.option, _flag(question.option))
    prefix = f"{question.key}=" if question.key else ""
    return " or ".join(f"{flag} {shell.quote(prefix + choice)}" for choice in question.choices or ("...",))


def _print_dataset(dataset: vz.Dataset) -> None:
    manifest = dataset.manifest
    counts = manifest["counts"]
    start, end = (moment[:16].replace("T", " ") for moment in manifest["time_range"])
    box = manifest["box"]
    size = sum(file["bytes"] for file in manifest["files"])
    _print_table(
        [
            ("Dataset", str(dataset.path)),
            ("Period", f"{start} to {end} UTC"),
            ("Area", _area_text(box)),
            ("Flights", f"{counts['flights']['total']:,} ({_list(counts['flights']['kind'])})"),
            ("Points", ", ".join(f"{level}: {n:,}" for level, n in manifest["rows"].items())),
            ("Size", f"{size / 1e6:,.1f} MB"),
        ]
    )
    print("\nRows")
    _print_table(
        [
            ("from the reader", f"{counts['input_rows']:,}"),
            *((f"removed: {_words(rule)}", f"{n:,}") for rule, n in counts["removed"].items() if n),
            *((f"marked: {_words(rule)}", f"{n:,}") for rule, n in counts["marked"].items() if n),
            *((f"reader: {_words(rule)}", f"{n:,}") for rule, n in counts["reported_by_reader"].items() if n),
        ],
        indent="  ",
    )
    print("\nFlights")
    _print_table(
        [
            ("start", _list(counts["flights"]["start_reason"])),
            ("end", _list(counts["flights"]["end_reason"])),
            ("cut at", _list(counts["flights"]["split_by"])),
        ],
        indent="  ",
    )
    if download := manifest.get("download"):
        print(f"\nDownloaded from {download['title']} on {download['time'][:16].replace('T', ' ')} UTC")
        chosen = [(name, str(value)) for name, value in download["options"].items()]
        if download["area"]:
            chosen.append(("area", ", ".join(f"{degrees:g}" for degrees in download["area"].values())))
        if chosen:
            _print_table(chosen, indent="  ")
    print("\nSources")
    for source in manifest["sources"]:
        for origin in sources_of({"sources": [source]}):
            licence = origin["licence"]["name"] if origin["licence"] else "licence unknown"
            print(
                f"  {source['input_group']}: {origin['name'] or 'unknown source'}, {licence}, {source['variant']}"
            )
            if origin["licence"] and origin["licence"]["attribution"]:
                print(f"    Attribution: {origin['licence']['attribution']}")
    notes = [
        *(download or {}).get("notes", ()),
        *(note for source in manifest["sources"] for note in source["notes"]),
    ]
    for note in dict.fromkeys(notes):
        print(f"\nNote: {note}")


def _area_text(box: dict[str, float | None]) -> str:
    if None in box.values():
        return "no plausible positions"
    return ", ".join(f"{side} {value:.2f}" for side, value in box.items())


def _words(rule: str) -> str:
    return rule.replace("_", " ")


def _list(counts: dict[str, int]) -> str:
    return ", ".join(f"{_words(name)} {n:,}" for name, n in sorted(counts.items(), key=lambda item: -item[1]))


if __name__ == "__main__":
    sys.exit(main())
