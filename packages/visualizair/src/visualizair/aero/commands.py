"""``visualizair aero list | countries | fetch | inspect | add | issues | remove``."""

from __future__ import annotations

import argparse
import glob
import sys
import textwrap
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import aero
from ..plugins.commands import add_folder_option, use_folders

if TYPE_CHECKING:
    from .model import Progress

#: More issues of one kind are only counted, unless --all is given.
_FEW = 5
#: Letters of terms of use in the list. ``set.json`` has the whole text.
_LONG = 300


def add_aero(parser: argparse.ArgumentParser, make_progress: Callable[[], Progress]) -> None:
    parser.description = (
        "Airspaces, navaids, points and procedures: download them by country, or add own files."
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    known = commands.add_parser("list", help="show what is on this computer")
    known.set_defaults(run=_list)

    countries = commands.add_parser("countries", help="show the countries that can be downloaded")
    countries.add_argument("--source", metavar="ID", help="only of this source")
    add_folder_option(countries)
    countries.set_defaults(run=_countries)

    fetch = commands.add_parser("fetch", help="download countries")
    fetch.add_argument("countries", nargs="+", metavar="COUNTRY", help="two letters, such as DE AT")
    fetch.add_argument("--source", default="openaip", metavar="ID", help="[openaip]")
    add_folder_option(fetch)
    fetch.set_defaults(run=_fetch, make_progress=make_progress)

    inspect = _with_files(
        commands.add_parser("inspect", help="show what files are, without storing anything")
    )
    inspect.set_defaults(run=_inspect)

    add = _with_files(commands.add_parser("add", help="store own files: AIXM 5.1, GeoJSON"))
    for name, text in (
        ("title", "name of the set"),
        ("country", "two letters"),
        ("publisher", "who has published the files"),
        ("licence", "licence or terms of use"),
        ("attribution", "what has to stand on pictures"),
        ("effective-from", "first day on which the data holds, such as 2026-12-24"),
    ):
        add.add_argument(f"--{name}", metavar="TEXT", help=text)
    add.add_argument(
        "--replace",
        metavar="SET",
        help="a set of own files that this one takes the place of, such as files/vfr-hamburg/2026-12-29",
    )
    add.set_defaults(run=_add, make_progress=make_progress)

    issues = commands.add_parser("issues", help="show what could not be read, and why")
    issues.add_argument("set", metavar="SET", help="such as openaip/DE/2026-12-28")
    issues.add_argument("--all", action="store_true", help="every single one")
    issues.set_defaults(run=_issues)

    remove = commands.add_parser("remove", help="delete sets from this computer")
    remove.add_argument("sets", nargs="+", metavar="SET")
    remove.set_defaults(run=_remove)


def _with_files(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
    command.add_argument(
        "files", nargs="+", metavar="FILE", help="files that belong together, a folder, or a zip"
    )
    command.add_argument(
        "--set",
        action="append",
        default=[],
        type=_setting,
        metavar="NAME=VALUE",
        help="an option of the reader; 'inspect' shows them",
    )
    add_folder_option(command)
    return command


def _setting(text: str) -> tuple[str, str]:
    name, equals, value = text.partition("=")
    if not (name and equals):
        raise argparse.ArgumentTypeError("needs the form name=value, such as unit=ft")
    return name, value


def _expanded(files: Sequence[str]) -> list[str]:
    """With wildcards resolved, which the terminals of Windows leave to the programs."""
    found = []
    for file in files:
        path = Path(file).expanduser()
        found += ([] if path.exists() else sorted(glob.glob(str(path)))) or [file]
    return found


def _list(args: argparse.Namespace) -> int:
    found = aero.sets()
    for one in found:
        info = one.answer()
        print(one)
        terms = "not for commercial use" if info["noncommercial"] else None
        unknown = "terms of use in the file" if info["terms"] else "licence unknown"
        facts = [info["publisher"], info["licence"] or unknown, terms]
        if info["effectiveFrom"]:
            facts.append(f"in force from {info['effectiveFrom']}")
        print(f"  {', '.join(fact for fact in facts if fact)}")
        if info["counts"]["rejected"] or info["counts"]["warnings"]:
            counts = info["counts"]
            print(
                f"  {counts['rejected']} records left out, {counts['warnings']} notes: visualizair aero issues {one.id}"
            )
        if info["terms"]:
            print(f"  Terms of use: {textwrap.shorten(info['terms'], _LONG, placeholder=' …')}")
    damaged = aero.damaged()
    for one in damaged:
        print(
            f"{one['id']} cannot be used: {one['reason']}\n  Remove it: visualizair aero remove {one['id']}"
        )
    if not (found or damaged):
        print("There is no aeronautical data yet. Download some with: visualizair aero fetch DE")
    return 0


def _countries(args: argparse.Namespace) -> int:
    use_folders(args)
    sources = aero.sources()
    if args.source and args.source not in sources:
        raise aero.AeroError(f"There is no source {args.source!r}. Available: {', '.join(sorted(sources))}")
    for id, source in sources.items():
        if args.source in (None, id):
            answer = aero.source_answer(source)
            print(f"{id}  {answer['title']}  {answer['licence']}\n  {answer['note']}")
            for country in answer["countries"]:
                print(f"  {country['code']}  {country['name']}")
    return 0


def _fetch(args: argparse.Namespace) -> int:
    """One country that fails does not stop the others."""
    use_folders(args)
    source = aero.sources().get(args.source)
    if source:
        print(f"{source.title}: {aero.source_answer(source)['licence']}")
    failed = 0
    for country in dict.fromkeys(code.upper() for code in args.countries):
        progress = args.make_progress()
        try:
            found = aero.fetch(args.source, country, progress=progress)
        except aero.AeroError as error:
            failed += 1
            print(f"Error: {country}: {error}", file=sys.stderr)
        else:
            print(found)
        finally:
            progress.close()
    return 1 if failed else 0


def _inspect(args: argparse.Namespace) -> int:
    use_folders(args)
    found = aero.inspect(_expanded(args.files), dict(args.set))
    print(found)
    options = found.options["properties"]
    if options:
        print("\nOptions")
    for name, option in options.items():
        values = [str(value) for value in option.get("enum", ()) if value != ""]
        choices = f" (one of {', '.join(values)})" if values else ""
        print(f"  --set {name}={option['default']}  {option.get('title', '')}{choices}")
    return 0


def _add(args: argparse.Namespace) -> int:
    use_folders(args)
    names = ("title", "country", "publisher", "licence", "attribution", "effective_from")
    fields = {name: value for name in names if (value := getattr(args, name)) is not None}
    progress = args.make_progress()
    try:
        found = aero.add(
            _expanded(args.files), dict(args.set), fields, progress=progress, replace=args.replace
        )
    finally:
        progress.close()
    print(found)
    _print_issues(found.issues(), every=False)
    return 0


def _issues(args: argparse.Namespace) -> int:
    found = aero.issues(args.set)
    if not found:
        print("Nothing had to be left out or changed.")
    _print_issues(found, args.all)
    return 0


def _print_issues(issues: list[dict[str, Any]], every: bool) -> None:
    words = {"rejected": "left out", "warning": "note", "info": "for information"}
    counts = Counter((issue["severity"], issue["code"]) for issue in issues)
    for (severity, code), count in counts.items():
        print(f"\n{code.replace('_', ' ').capitalize()} ({words[severity]}): {count:,}")
        same = [issue for issue in issues if (issue["severity"], issue["code"]) == (severity, code)]
        for issue in same if every else same[:_FEW]:
            print(f"  {issue['name'] or issue['file']}: {issue['detail']}")
        if not every and count > _FEW:
            print(f"  and {count - _FEW:,} more")


def _remove(args: argparse.Namespace) -> int:
    for id in args.sets:
        aero.remove(id)
        print(f"Removed {id}")
    return 0
