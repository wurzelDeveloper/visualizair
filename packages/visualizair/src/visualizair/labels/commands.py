"""``visualizair labels list | me | new | column | import | merge | info | export``."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.parquet as pq

from .. import labels
from ..dataset import Dataset, open_dataset
from ..exports.files import CsvFile, neutral_name
from ..plugins.commands import add_labels_option, use_labels
from .importing import in_words
from .labelset import LabelSet
from .model import KINDS, LabelColumn, LabelError, column_id
from .places import how_to_begin, name_of

#: So many values of a column are shown.
_FEW = 30


def add_labels(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Labels are what people say about flights, such as VFR or IFR. They are kept in label sets, which are folders that"
        " several people can copy, share and merge."
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    known = _command(commands, "list", _list, "show all label sets and what is wrong with them")
    known.description = "Show all label sets: those of the data folder and those of --labels-from."

    me = _command(commands, "me", _me, "show or set the short name under which you label")
    me.add_argument("name", nargs="?", metavar="NAME", help="your initials or a number are enough")

    new = _command(commands, "new", _new, "create a label set")
    new.add_argument("title", metavar="TITLE", help='such as "EDDH flight rules"')
    new.add_argument("--folder", type=Path, metavar="DIR", help="where the folder of the set is made")
    _add_by(new)

    column = _command(commands, "column", _column, "add a column to a label set, or change one")
    column.description = (
        "Add a column, or change the one that has this name already. Nothing is ever deleted: a value that nobody shall"
        " choose any more is retired, and a column that nobody needs is hidden."
    )
    column.add_argument("set", metavar="SET")
    column.add_argument(
        "column", metavar="COLUMN", help='title of a new column, such as "Flight rules", or its id'
    )
    column.add_argument(
        "--kind",
        choices=KINDS,
        help="only for a new column: choice (one of its values), choices (several of them), yesno, number or text [choice]",
    )
    column.add_argument(
        "--value", action="append", default=[], metavar="TITLE", help="a new value; can be repeated"
    )
    column.add_argument("--ordered", action="store_true", help="of choices: the order counts, as in a route")
    column.add_argument("--unit", metavar="TEXT", help="of numbers")
    column.add_argument("--title", metavar="TEXT", help="a new title for an existing column")
    column.add_argument("--description", metavar="TEXT")
    column.add_argument(
        "--retire",
        action="append",
        default=[],
        metavar="VALUE",
        help="a value that nobody shall choose any more",
    )
    column.add_argument(
        "--hide", action=argparse.BooleanOptionalAction, help="hide the column, or show it again"
    )
    _add_by(column)

    load = _command(commands, "import", _import, "take over labels from a CSV or Parquet file")
    load.description = (
        "Take over labels that were made elsewhere. The file needs a row per flight with its start and end and its aircraft"
        " address or callsign. Importing twice adds nothing."
    )
    load.add_argument("set", metavar="SET")
    load.add_argument("file", type=Path, metavar="FILE")
    load.add_argument(
        "recording",
        nargs="?",
        metavar="RECORDING",
        help="also say how the labels meet the flights of this dataset",
    )
    load.add_argument(
        "--column",
        action="append",
        required=True,
        type=_pair,
        metavar="FROM=TO",
        help='a column of the file and the one of the set for it, such as "label=Flight rules"; can be repeated',
    )
    who = load.add_argument_group("who has judged (one of these)")
    who.add_argument("--by", metavar="NAME", help="one person; with --by-rule: who imports")
    who.add_argument("--person", metavar="COLUMN", help="the column of the file with the names")
    who.add_argument("--by-rule", metavar="NAME", help="a rule or a model, which is no opinion of a person")
    _add_pairs(who, "--person-name", "OLD=SHORT", "a short name for one in the file")
    _add_pairs(load, "--value", "OLD=NEW", "another name for a value of the file")
    load.add_argument("--at", metavar="COLUMN", help="the column with the time of labelling")
    load.add_argument("--source", metavar="TEXT", help="stored with each label [the name of the file]")
    for name, text in (
        ("aircraft", "aircraft address (ICAO)"),
        ("callsign", "callsign"),
        ("start", "first moment of the flight"),
        ("end", "last moment of the flight"),
    ):
        load.add_argument(
            f"--{name}", metavar="COLUMN", help=f"the column with the {text}, if its name is unusual"
        )

    merge = _command(commands, "merge", _merge, "bring another copy of a label set together with yours")
    merge.description = "Add everything from another copy that is missing. Merging twice changes nothing."
    merge.add_argument(
        "source", metavar="COPY", help="name or folder of the other copy, which is not changed"
    )
    merge.add_argument("into", metavar="SET")
    _add_pairs(merge, "--rename", "OLD=NEW", "bring a column in under another name")
    merge.add_argument(
        "--other-set", action="store_true", help="also if it is no copy, but another label set"
    )

    info = _command(commands, "info", _info, "show columns, values, people and problems of a label set")
    info.add_argument("set", metavar="SET")
    info.add_argument(
        "recording",
        nargs="?",
        metavar="RECORDING",
        help="also say how the labels meet the flights of this dataset",
    )

    export = _command(commands, "export", _export, "write the labels of a recording into one table")
    export.description = "Write one row per flight with a label. For the flights with their positions use: visualizair export --labels SET"
    export.add_argument("set", metavar="SET")
    export.add_argument("recording", metavar="RECORDING")
    export.add_argument("--out", required=True, type=Path, metavar="FILE", help="ends with .csv or .parquet")
    export.add_argument("--column", action="append", metavar="COLUMN", help="only this one; can be repeated")
    export.add_argument("--overwrite", action="store_true", help="replace FILE")


def _command(commands: Any, name: str, run: Any, text: str) -> argparse.ArgumentParser:
    command = commands.add_parser(name, help=text)
    add_labels_option(command)
    command.set_defaults(run=run)
    return command


def _add_by(command: argparse.ArgumentParser) -> None:
    command.add_argument("--by", metavar="NAME", help="your short name [that of 'visualizair labels me']")


def _add_pairs(command: Any, name: str, form: str, text: str) -> None:
    command.add_argument(
        name, action="append", default=[], type=_pair, metavar=form, help=f"{text}; can be repeated"
    )


def _pair(text: str) -> tuple[str, str]:
    old, sign, new = text.partition("=")
    if not (sign and old.strip() and new.strip()):
        raise argparse.ArgumentTypeError(f"{text!r} needs the form OLD=NEW")
    return old.strip(), new.strip()


def _open(args: argparse.Namespace, name: str) -> LabelSet:
    use_labels(args)
    return labels.open(name)


def _recording(args: argparse.Namespace) -> Dataset | None:
    return open_dataset(args.recording) if args.recording else None


# --- The commands -----------------------------------------------------------------------------------------------


def _list(args: argparse.Namespace) -> int:
    labels.use_folders(args.labels_from)
    found = labels.sets()
    for name, one in found.items():
        print(f"{name}  {one.title}, {one.labels:,} labels" + (", without names" if one.anonymous else ""))
        for column in one.columns.values():
            print(f"  labels.{name}.{column.id}  {_in_short(column)}")
        print(f"  {one.folder}")
        for problem in one.problems:
            print(f"  Note: {problem}")
    if not found:
        print(f"There are no label sets yet. {how_to_begin()}")
    for problem in labels.problems():
        print(f"Note: {problem}")
    return 0


def _in_short(column: LabelColumn) -> str:
    kind = f"{column.kind}, ordered" if column.ordered else column.kind
    return f"{column.title} ({kind}{', hidden' if column.hidden else ''}), {column.labels:,} labels"


def _me(args: argparse.Namespace) -> int:
    name = labels.set_me(args.name) if args.name else labels.me()
    print(
        f"You label as {name}."
        if name
        else "You have no short name yet. Set it with: visualizair labels me NAME"
    )
    return 0


def _new(args: argparse.Namespace) -> int:
    use_labels(args)
    made = labels.create(args.title, folder=args.folder, by=args.by)
    print(f"Created the label set {made.name} in {made.folder}")
    print(f'Next, a column: visualizair labels column {made.name} "Flight rules" --value VFR --value IFR')
    return 0


def _column(args: argparse.Namespace) -> int:
    found = _open(args, args.set)
    known = found.columns
    id = args.column if args.column in known else column_id(args.column)
    if id in known:
        if args.kind and args.kind != known[id].kind:
            raise LabelError(f"{known[id].title} is of the kind {known[id].kind}, which never changes")
        if args.ordered and not known[id].ordered:
            raise LabelError("Whether the order counts is said when a column is made, and never changes")
        titles = {value.title.casefold(): value.id for value in known[id].values}
        retired = [{"id": titles.get(value.casefold(), value), "retired": True} for value in args.retire]
        changed = {
            "title": args.title,
            "description": args.description,
            "unit": args.unit,
            "hidden": args.hide,
        }
        column = found.change_column(id, args.by, **changed, values=[*retired, *args.value])
    else:
        if args.title or args.retire or args.hide is not None:
            raise LabelError(
                f"There is no column {args.column!r} yet, so nothing of it can be changed. It has: {_names(known)}"
            )
        kind = args.kind or "choice"
        column = found.add_column(
            args.column, kind, args.value, args.description or "", args.ordered, args.unit or "", args.by
        )
    print(f"labels.{found.name}.{column.id}  {_in_short(column)}")
    _print_values(column)
    return 0


def _names(names: Sequence[str] | dict[str, Any]) -> str:
    return ", ".join(names) or "none"


def _print_values(column: LabelColumn, counts: dict[Any, int] | None = None) -> None:
    for value in column.values:
        number = "" if counts is None else f"  {counts.get(value.id, 0):,}"
        print(f"    {value.id}  {value.title}{' (retired)' if value.retired else ''}{number}")


def _import(args: argparse.Namespace) -> int:
    found = _open(args, args.set)
    report = found.import_labels(
        args.file,
        dict(args.column),
        by=args.by,
        person=args.person,
        by_rule=args.by_rule,
        at=args.at,
        names=dict(args.person_name),
        values=dict(args.value),
        source=args.source,
        ds=_recording(args),
        aircraft=args.aircraft,
        callsign=args.callsign,
        start=args.start,
        end=args.end,
    )
    print(report)
    return 0


def _merge(args: argparse.Namespace) -> int:
    use_labels(args)
    try:
        into = labels.open(args.into)
    except LabelError:
        given = Path(args.source).expanduser()
        if not given.is_dir() or name_of(given) in labels.versions():
            raise
        # Somebody has received a set and has none yet. A new one with this title would be another set.
        name = name_of(labels.open(given).folder)
        raise LabelError(
            f'There is no label set "{args.into}" yet that something could be merged into. To use the set that you have'
            f" received, copy its folder to {labels.folder() / name}. Merge later, when both of you have gone on labelling"
        ) from None
    print(into.merge(args.source, dict(args.rename), args.other_set))
    return 0


def _info(args: argparse.Namespace) -> int:
    found = _open(args, args.set)
    ds = _recording(args)
    summary = found.summary(ds)
    print(f"{found.title}{', without names' if found.anonymous else ''}")
    print(f"  {found.folder}")
    print(f"  id {found.id or 'unknown'}, version {found.version}, {found.labels:,} labels")
    if found.note:
        print(f"  {found.note}")
    for id, column in found.columns.items():
        counts = summary.columns[id]
        print(f"\nlabels.{found.name}.{id}  {_in_short(column)}, of which {counts.labels:,} stand now")
        if column.description:
            print(f"  {column.description}")
        if column.values:
            _print_values(column, counts.values)
        elif column.kind in ("yesno", "number", "text") and counts.values:
            shown = list(counts.values.items())[:_FEW]
            more = f", and {len(counts.values) - _FEW:,} others" if len(counts.values) > _FEW else ""
            print(f"    {', '.join(f'{_shown(value)} {number:,}' for value, number in shown)}{more}")
        if counts.people:
            print(f"  People: {', '.join(f'{name} {number:,}' for name, number in counts.people.items())}")
        if ds is not None:
            for text in in_words(counts):
                print(f"  {text[0].upper()}{text[1:]}")
    if found.problems:
        print("\nProblems:")
        for problem in found.problems:
            print(f"  {problem}")
    return 0


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    text = str(value)
    return text if len(text) <= 40 else f"{text[:40]}..."


def _export(args: argparse.Namespace) -> int:
    found = _open(args, args.set)
    ending = args.out.suffix.lower()
    if ending not in (".csv", ".parquet"):
        raise LabelError(f"{args.out} must end with .csv or .parquet")
    if args.out.exists() and not args.overwrite:
        raise LabelError(f"{args.out} already exists. Choose another name, or add --overwrite")
    table = found.wide(open_dataset(args.recording), args.column)
    if ending == ".csv":
        table = table.rename_columns([neutral_name(name) for name in table.column_names])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if ending == ".csv":
        with duckdb.connect() as con:
            con.execute("SET TimeZone = 'UTC'")
            con.register("labelled", table)
            file = CsvFile(
                con, args.out, lambda: None
            )  # texts that a spreadsheet would run get an apostrophe
            file.add("SELECT * FROM labelled")
            file.close()
    else:
        pq.write_table(table, args.out, compression="zstd")
    print(f"Written to {args.out}: {len(table):,} flights with a label")
    return 0
