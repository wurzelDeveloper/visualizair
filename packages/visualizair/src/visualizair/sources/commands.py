"""``visualizair download`` and ``visualizair keys list | set | forget``."""

from __future__ import annotations

import argparse
import getpass
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import keys, plugins, shell
from ..ingest.download import (
    CONTINUES,
    FETCHING,
    KEEP_DAYS,
    NO_SOURCES,
    SignIn,
    TermsNotAccepted,
    check_keys,
    estimate,
    fetch_files,
    find_source,
    import_fetched,
    kept_folder,
)
from ..plugins.commands import add_folder_option, use_folders
from ..plugins.errors import PluginError, problem_of
from ..publish import NotPublished
from ..terminal import finishing
from .base import ReaderError
from .download import DownloadError, TrajectorySource, source_answer

if TYPE_CHECKING:
    from ..dataset import Dataset

_NO_KEY_HERE = (
    "Do not type a key into a command, because it stays in the history of your terminal. Leave it out, and you are"
    " asked for it. If the one you have typed is real, better replace it with a new one."
)
#: How the state of a key is said.
_STATES = {
    "environment": "from the environment variable {}",
    "file": "saved on this computer",
    None: "not set",
}


def add_download(
    parser: argparse.ArgumentParser,
    make_progress: Callable[[], Any],
    area: Callable[[str], Any],
    show: Callable[[Dataset], None],
) -> None:
    """``area`` reads four numbers, ``show`` prints a finished recording. Both are those of ``visualizair import``."""
    parser.description = (
        "Download a recording from a source and import it. Without a source, all of them are listed. 'visualizair download"
        " SOURCE --help' shows what you can choose there. If a download breaks, the same command continues it."
    )
    # The help of a source is written here, because only the source knows its options.
    parser.add_argument("-h", "--help", action="store_true", help="show this, or the options of SOURCE")
    parser.add_argument("source", nargs="?", metavar="SOURCE", help="id of a source")
    parser.add_argument(
        "--out", metavar="DIR", help="folder of the new dataset [a name that fits the choices]"
    )
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        type=_setting,
        metavar="NAME=VALUE",
        help="an option of the source",
    )
    parser.add_argument("--area", type=area, metavar="W,S,E,N", help="only this box, in degrees")
    parser.add_argument("--overwrite", action="store_true", help="replace the dataset in DIR if there is one")
    parser.add_argument(
        "--keep", action="store_true", help="keep the downloaded files beside the dataset, in DIR-download"
    )
    parser.add_argument(
        "--accept-terms", action="store_true", help="agree to the terms of the source without being asked"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="only say what would be downloaded, without the network"
    )
    add_folder_option(parser)
    parser.set_defaults(
        run=lambda args: _download(args, parser, make_progress, show),
        unknown="Something in this command has no place in it. It is not repeated here, because it could be a key. The"
        " options of a source have the form --set NAME=VALUE, and a key is saved with: visualizair keys set SOURCE",
    )


def _setting(text: str) -> tuple[str, str]:
    name, equals, value = text.partition("=")
    if not (name and equals):
        raise argparse.ArgumentTypeError("needs the form name=value, such as date=2026-12-29")
    return name, value


def _download(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    make_progress: Callable[[], Any],
    show: Callable[[Dataset], None],
) -> int:
    if args.help and not args.source:
        parser.print_help()
        return 0
    use_folders(args)
    if not args.source:
        return _list_sources()
    source = find_source(args.source)
    if args.help:
        _explain(source)
        _explain_defaults(source, args.area)
        return 0
    terminal = sys.stderr

    def sign_in(url: str | None, text: str) -> None:
        if url:  # past the mask, which hides it everywhere else
            print(f"\n{text}\n{url}", file=terminal, flush=True)

    try:
        with keys.masked_output():
            return _fetch(args, source, make_progress, show, sign_in)
    except (ReaderError, PluginError, NotPublished) as error:
        if detail := getattr(error, "detail", None):  # a mistake in the source, for its author
            print(keys.mask(detail), file=sys.stderr)
        if CONTINUES in str(error) and (command := _named_command(args)):
            raise DownloadError(f"{error}. That is: {command}") from None
        raise  # their messages say everything
    except KeyboardInterrupt:
        return _stopped(args)
    except (Exception, SystemExit) as error:
        if isinstance(error, RuntimeError) and "interrupted" in str(error):  # DuckDB, after Ctrl+C in a query
            return _stopped(args)
        owner = next((p for p in plugins.current().plugins if source.id in p.trajectory_sources), None)
        problem = problem_of(error, owner and owner.folder, source.id)
        print(keys.mask(f"{problem.detail}\nError in the source {problem}"), file=sys.stderr)
        return 1


def _fetch(
    args: argparse.Namespace,
    source: TrajectorySource,
    make_progress: Callable[[], Any],
    show: Callable[[Dataset], None],
    sign_in: SignIn,
) -> int:
    options = dict(args.set)
    guess = estimate(source.id, options, args.area)
    args.proposed = guess.name
    out = Path(args.out or guess.name).expanduser().resolve()
    if args.dry_run:
        _explain(source, options)
        print(f"\n{guess.text}\nNew dataset: {out}\nNothing was downloaded.")
        return 0
    check_keys(source)  # before anybody reads terms
    print(f"{source.title}: {guess.text}\nLicence: {source.licence.name}", file=sys.stderr)
    if source.licence.attribution:
        print(f"  {source.licence.attribution}", file=sys.stderr)
    accepted = args.accept_terms or not source.terms or _agrees(source)
    progress = make_progress()
    try:
        fetched = fetch_files(
            source.id,
            out,
            options,
            area=args.area,
            overwrite=args.overwrite,
            accept_terms=accepted,
            progress=lambda fraction, text: progress(FETCHING * fraction, text or "Downloading"),
            sign_in=sign_in,
        )
        kept = kept_folder(out)
        with finishing() as begin:
            dataset = import_fetched(
                fetched,
                out,
                overwrite=args.overwrite,
                keep=args.keep,
                progress=lambda fraction, text: progress(FETCHING + (1 - FETCHING) * fraction, text),
                finishing=begin,
            )
    finally:
        progress.close()
    if args.keep:
        print(f"Files:    {kept}")
    show(dataset)
    return 0


def _stopped(args: argparse.Namespace) -> int:
    text = f"\nStopped. No dataset was written. What was downloaded is kept for {KEEP_DAYS} days: the same command continues it"
    if command := _named_command(args):
        text += f", if it names the dataset: {command}"
    print(keys.mask(f"{text}." if not command else text), file=sys.stderr)
    return 130


def _named_command(args: argparse.Namespace) -> str | None:
    """The command with the name that was proposed. An hour later another one may be proposed, and nothing is found under it.

    None if the user has chosen the name, or nothing has begun yet.
    """
    if args.out or not (name := getattr(args, "proposed", "")):
        return None
    words = ["visualizair", "download", args.source, "--out", name]
    for given in args.set:
        words += ["--set", "=".join(given)]
    if args.area:
        words += [f"--area={','.join(f'{side:.10g}' for side in args.area)}"]
    for folder in args.plugins or ():
        words += ["--plugins", str(folder)]
    for option in ("overwrite", "keep", "accept_terms"):
        if getattr(args, option):
            words.append("--" + option.replace("_", "-"))
    return shell.join(words)


def _agrees(source: TrajectorySource) -> bool:
    print(f"\n{source.title} has terms:\n\n{source.terms}\n", file=sys.stderr)
    if not sys.stdin or not sys.stdin.isatty():
        raise TermsNotAccepted(
            "If you agree to these terms, run the command again with --accept-terms.", source.terms
        )
    print("Do you agree to these terms? (y/N) ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip().lower() not in ("y", "yes"):
        raise TermsNotAccepted("Without your consent nothing is downloaded.", source.terms)
    return True


def _list_sources() -> int:
    known = plugins.trajectory_sources()
    if not known:
        print(NO_SOURCES)
        return 0
    for source in known.values():
        print(f"{source.id}  {source.title}\n  {source.note}\n  Licence: {source.licence.name}")
        if source.keys:
            states = {_state(key.variable) for key in source.keys}
            print(f"  Needs your own key: {', '.join(sorted(states))}")
    print("\nThe options of a source: visualizair download SOURCE --help")
    return 0


def _state(variable: str) -> str:
    return _STATES[keys.where(variable)].format(variable)


def _explain(source: TrajectorySource, given: Mapping[str, Any] | None = None) -> None:
    """All that the user can choose, with the values that hold now."""
    answer, given = source_answer(source), given or {}
    print(f"{source.title}  ({source.id})\n{source.note}\n{source.url}")
    print(f"\nServers: {', '.join(source.hosts)}\nLicence: {source.licence.name}")
    if source.licence.attribution:
        print(f"  {source.licence.attribution}")
    if source.keys:
        print(f"\nKeys{f', from {source.keys_url}' if source.keys_url else ''}")
        for key in source.keys:
            print(f"  {key.variable}  {key.title}: {_state(key.variable)}")
        print(f"  Set them with: visualizair keys set {source.id}")
    if source.terms:
        print(f"\nTerms\n  {source.terms}")
    print("\nOptions")
    for name, field in answer["schema"]["properties"].items():
        choices = f"one of {', '.join(map(str, field['enum']))}" if "enum" in field else ""
        text = ", ".join(part for part in (field.get("title"), choices, field.get("description")) if part)
        print(f"  --set {name}={given.get(name, field.get('default'))}  {text}".rstrip())
    if source.area != "none":
        needed = "needed" if source.area == "required" else "may be left out"
        print(f"  --area W,S,E,N  only this box, in degrees, such as 9.3,53.2,10.7,54.0; {needed}")


def _explain_defaults(source: TrajectorySource, area: Any) -> None:
    try:
        print(f"\n{estimate(source.id, None, area).text}")
    except DownloadError:  # the defaults alone make no download, which the options explain
        pass


# --- Keys -------------------------------------------------------------------------------------------------------


def add_keys(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Keys for sources that need one of yours. They are read from the environment, or from a private file on this"
        " computer, and are never shown."
    )
    add_folder_option(parser)
    parser.set_defaults(run=_list_keys, unknown=_NO_KEY_HERE)
    commands = parser.add_subparsers(metavar="COMMAND")
    known = commands.add_parser("list", help="show which keys there are, without their values")
    known.set_defaults(run=_list_keys)
    save = commands.add_parser(
        "set", help="save a key on this computer; it is asked for, never typed behind this"
    )
    save.add_argument("name", metavar="VARIABLE|SOURCE", help="one key, or all keys of a source")
    save.add_argument("--from-file", metavar="FILE", help="take them from the file that the source gave you")
    # Somebody will type the key here, see _without_what_was_typed.
    save.add_argument("rest", nargs="*", help=argparse.SUPPRESS)
    save.set_defaults(run=_set_keys)
    forget = commands.add_parser("forget", help="delete a key from this computer")
    forget.add_argument("name", metavar="VARIABLE|SOURCE")
    forget.set_defaults(run=_forget_keys)
    for part in (parser, known, save, forget):
        part.error = _without_what_was_typed(part)


def _without_what_was_typed(parser: argparse.ArgumentParser) -> Callable[[str], None]:
    """Somebody will type the key somewhere here. argparse repeats what it does not understand, and a script keeps that."""
    usual = parser.error

    def error(message: str) -> None:
        harmless = re.match(r"the following arguments are required: |argument [^:]+: expected ", message)
        usual(message if harmless else _NO_KEY_HERE)

    return error


def _known_keys() -> dict[str, list[TrajectorySource]]:
    """Every variable, and the sources that need it."""
    found: dict[str, list[TrajectorySource]] = {}
    for source in plugins.trajectory_sources().values():
        for key in source.keys:
            found.setdefault(key.variable, []).append(source)
    return found


def _list_keys(args: argparse.Namespace) -> int:
    use_folders(args)
    known = _known_keys()
    for variable, sources in known.items():
        key = next(key for key in sources[0].keys if key.variable == variable)
        print(f"{variable}  {key.title}: {_state(variable)}")
        print(f"  for {', '.join(source.title for source in sources)}")
    unused = [variable for variable in keys.stored() if variable not in known]
    for variable in unused:
        if end := keys.expires(variable):
            print(
                f"{variable}: from your sign-in, saved on this computer until {end.astimezone():%Y-%m-%d %H:%M}"
            )
        else:
            print(f"{variable}: saved on this computer, but no source needs it")
    if not (known or unused):
        print("No source needs a key.")
    elif known:
        print("\nSave one with: visualizair keys set VARIABLE")
    return 0


def _wanted(name: str) -> tuple[list[str], TrajectorySource | None]:
    """The variables that are meant by the name of one, or of a source."""
    known, sources = _known_keys(), plugins.trajectory_sources()
    if name in known:
        return [name], known[name][0]
    if name in sources:
        if not sources[name].keys:
            raise DownloadError(f"{sources[name].title} needs no key.")
        return [key.variable for key in sources[name].keys], sources[name]
    offered = ", ".join([*known, *(id for id, source in sources.items() if source.keys)])
    # Without the name: it could be the key itself.
    raise DownloadError(
        "This is neither the variable of a key nor a source that needs one. "
        + (f"There are: {offered}" if offered else "No source needs a key.")
    )


def _set_keys(args: argparse.Namespace) -> int:
    use_folders(args)
    if args.rest:
        raise DownloadError(_NO_KEY_HERE)
    variables, source = _wanted(args.name)
    if args.from_file:
        found = _from_file(Path(args.from_file).expanduser(), source, variables)
    elif sys.stdin and sys.stdin.isatty():
        found = {variable: _ask(source, variable) for variable in variables}
    else:
        lines = sys.stdin.read().splitlines() if sys.stdin else []
        lines = [line for line in lines if line.strip()]
        if len(lines) != len(variables):
            raise DownloadError(
                f"{len(variables)} {'line is' if len(variables) == 1 else 'lines are'} needed, one for each of"
                f" {', '.join(variables)}, but {len(lines)} came. Nothing was saved."
            )
        found = dict(zip(variables, lines, strict=True))
    for variable, value in found.items():
        keys.store(variable, value)
        print(f"{variable} is saved in {keys.file()}")
        if keys.where(variable) == "environment":
            print(f"  But the environment variable {variable} is set as well, and it goes first.")
    return 0


def _ask(source: TrajectorySource | None, variable: str) -> str:
    key = next(key for key in source.keys if key.variable == variable)
    text = f"{key.title}{f' ({key.hint})' if key.hint else ''}: "
    if key.secret:
        return getpass.getpass(text)
    print(text, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline()


def _from_file(file: Path, source: TrajectorySource, variables: list[str]) -> dict[str, str]:
    read = getattr(source, "keys_from_file", None)
    if read is None:
        raise DownloadError(
            f"{source.title} gives out no file with keys. Leave --from-file out, and you are asked."
        )
    text = file.read_text(encoding="utf-8-sig", errors="replace")
    try:
        found = {variable: read(text)[variable] for variable in variables}
        if not all(isinstance(value, str) and value.strip() for value in found.values()):
            raise ValueError
    except Exception:  # whatever its message is, it can quote the file
        found = None
    if found is None:
        where = f", from {source.keys_url}" if source.keys_url else ""
        raise DownloadError(
            f"{file} does not hold what is needed: {', '.join(variables)}. It has to be the file that {source.title} gives"
            f" out{where}."
        )
    return found


def _forget_keys(args: argparse.Namespace) -> int:
    use_folders(args)
    # A key of a plugin that is not there any more can be deleted as well.
    variables = [args.name] if args.name in keys.stored() else _wanted(args.name)[0]
    for variable in variables:
        gone = keys.forget(variable)
        print(f"{variable} is deleted." if gone else f"{variable} was not saved on this computer.")
        if keys.where(variable) == "environment":
            print(f"  The environment variable {variable} is still set, and it is used.")
    return 0
