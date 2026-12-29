"""From files to a set: recognise, read, check, store. The same way for downloads and for files of the user."""

from __future__ import annotations

import datetime as dt
import hashlib
import warnings
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__, patient, shell
from ..plugins.errors import ParameterError
from ..plugins.parameters import check_parameters, plain_parameters, schema_of
from . import files, registry, store
from .countries import NAMES
from .model import AeroError, AeroReader, Document, Licence, Match, Probe, Progress, SetFields

if TYPE_CHECKING:
    from ..plugins import Cancel

#: Source part of the id of what users add themselves.
ADDED = "files"
#: Reading ends at this part of the progress; writing is the rest.
_READ_SHARE = 0.9

_CAMEL = {"effectiveFrom": "effective_from"}


@dataclass
class Inspection:
    """What files are, and what somebody has to say before they can be added."""

    reader: str
    title: str
    contents: list[tuple[str, int]]
    proposed: SetFields
    #: JSON schema of the options, with the proposed values as defaults.
    options: dict[str, Any]
    #: Names of options that somebody has to confirm.
    confirm: list[str]
    notes: list[str] = field(default_factory=list)

    def answer(self) -> dict[str, Any]:
        """``AeroInspection`` in web/sdk/src/aero/types.ts."""
        proposed = self.proposed
        return {
            "reader": self.reader,
            "title": self.title,
            "contents": [{"label": label, "count": count} for label, count in self.contents],
            "proposed": {
                "title": proposed.title,
                "country": proposed.country,
                "publisher": proposed.publisher,
                "licence": proposed.licence,
                "attribution": proposed.attribution,
                "effectiveFrom": proposed.effective_from.isoformat() if proposed.effective_from else None,
            },
            "options": self.options,
            "confirm": self.confirm,
            "notes": self.notes,
        }

    def __str__(self) -> str:
        lines = [self.title, *(f"  {label}: {count:,}" for label, count in self.contents)]
        lines += [f"Note: {note}" for note in self.notes]
        for name in self.confirm:
            option = self.options["properties"][name]
            lines.append(
                f"Please confirm: {option.get('title', name)} ({name}, proposed: {option['default']})"
            )
        return "\n".join(lines)


def inspect(
    paths: Sequence[str | Path], options: Mapping[str, Any], replaced: str | None = None
) -> Inspection:
    with _workplace() as folder:
        documents, notes = files.collect(paths, folder)
        reader, match = _recognise(documents, options)
        if replaced and (chosen := _chosen_before(replaced, reader, match, options)):
            reader, match = _recognise(documents, {**chosen, **options})
            match.options |= chosen
        return Inspection(
            reader=reader.id,
            title=match.title,
            contents=match.contents,
            proposed=match.fields,
            options=_schema(reader, match, options),
            confirm=[name for name in match.confirm if name not in options],
            notes=[*match.notes, *notes],
        )


def add(
    paths: Sequence[str | Path],
    options: Mapping[str, Any],
    given: SetFields | Mapping[str, Any] | None,
    progress: Progress,
    cancel: Cancel | None,
    replaced: str | None = None,
) -> store.AeroSet:
    old = _own(replaced) if replaced else None
    with _workplace() as folder:
        progress(0.0, "Looking at the files")
        documents, _ = files.collect(paths, folder, cancel.check if cancel else lambda: None)
        reader, match = _recognise(documents, options)
        if open_ones := [name for name in match.confirm if name not in options]:
            proposed = _schema(reader, match, options)["properties"]
            settings = [
                part for name in open_ones for part in ("--set", f"{name}={proposed[name]['default']}")
            ]
            raise AeroError(
                "Please confirm first: "
                + ", ".join(f"{name} ({proposed[name].get('title', name)})" for name in open_ones)
                + f". The file does not say it. The proposal is: {shell.join(settings)}"
            )
        wanted = _fields(_kept(match.fields, old) if old else match.fields, given)
        _apply(documents, match.fields, wanted)
        used = documents if match.documents is None else match.documents
        date = wanted.effective_from or dt.datetime.now(dt.UTC).date()
        name, wanted.title = _free(wanted.title, date, used, old)
        return _make(
            reader,
            match,
            used,
            options,
            wanted,
            folder,
            ADDED,
            name,
            date,
            progress,
            cancel,
            old.id if old else None,
        )


def _own(id: str) -> store.AeroSet:
    """The set that is to be replaced. Downloads are replaced by a newer download, and never by a file of the user."""
    if id.split("/")[0] != ADDED:
        raise AeroError(f"{id} is a download. Only sets of own files can be replaced by a file.")
    return store.open_set(id)


def _kept(proposed: SetFields, old: store.AeroSet) -> SetFields:
    """What the old set says about itself goes on to the new one, but not from which day on it holds."""
    names = ("title", "country", "publisher", "licence", "attribution")
    return replace(proposed, **{name: value for name in names if (value := old.facts["info"][name])})


def _chosen_before(id: str, reader: AeroReader, match: Match, options: Mapping[str, Any]) -> dict[str, Any]:
    """The options that a set was made with, as far as they fit other files: what they do not have cannot be chosen."""
    try:
        facts = _own(id).facts
    except AeroError:  # there is no such set, so there is nothing to propose
        return {}
    if facts.get("reader") != reader.id or not isinstance(facts.get("options"), dict):
        return {}
    chosen = {
        name: value
        for name, value in facts["options"].items()
        # Empty: the old files had no such property, which says nothing about the new ones.
        if value != "" and name not in options and value in match.choices.get(name, [value])
    }
    try:
        check_parameters(reader.Options, {**match.options, **chosen, **options})
    except ParameterError:  # stored by another version of the reader
        return {}
    return chosen


def fetch(source_id: str, country: str, progress: Progress, cancel: Cancel | None) -> store.AeroSet:
    from .network import DownloadError, Downloads, NoSuchFile

    source = registry.source(source_id)
    country = country.upper()
    # The list of a source can be older than what it offers, so any country may be asked for.
    if country not in NAMES and country not in source.countries():
        raise AeroError(f"{country} is not a country code of two letters, such as DE.")
    title = f"{source.title} {NAMES.get(country, country)}"
    ctx = Downloads(
        source,
        store.downloads_folder() / store.part(source.id),
        lambda share, text: progress(share * 0.5, text),
        cancel,
    )
    by_hand = f"You can also download the file yourself at {source.url} and add it here."
    nothing = f"{source.title} has no data for {NAMES.get(country, country)}."
    try:
        documents = source.fetch(ctx, country)
    except NoSuchFile as error:
        raise AeroError(nothing) from error
    except DownloadError as error:
        raise type(error)(f"{error} {by_hand}") from error
    if not documents:
        raise AeroError(nothing)
    for document in documents:
        document.country = document.country or country
    with _workplace() as folder:
        try:
            reader, match = _recognise(documents, {})
        except AeroError as error:
            raise AeroError(
                f"{source.title} has sent something else than expected. {error} {by_hand}"
            ) from error
        wanted = replace(match.fields, title=title, country=country)
        used = documents if match.documents is None else match.documents
        date = dt.datetime.now(dt.UTC).date()
        return _make(
            reader,
            match,
            used,
            {},
            wanted,
            folder,
            source.id,
            country,
            date,
            lambda share, text: progress(0.5 + share * 0.5, text),
            cancel,
        )


# ---------------------------------------------------------------- steps


@contextmanager
def _workplace():
    """A folder beside the finished sets, for what is unpacked and for the new set. It is always deleted."""
    folder = store.new_folder()
    try:
        yield folder
    finally:
        patient.remove_folder(folder)


def _recognise(documents: list[Document], options: Mapping[str, Any]) -> tuple[AeroReader, Match]:
    """The reader that is most certain. Files that it does not take are named in its notes."""
    probe = Probe(documents, dict(options))
    best: tuple[AeroReader, Match] | None = None
    failed = []
    for reader in registry.readers().values():
        try:
            match = reader.detect(probe)
        except AeroError:
            raise
        except Exception as error:
            # A mistake in one plugin must not make the files of all other readers unreadable.
            failed.append(f"The reader {reader.id!r} failed ({type(error).__name__}: {error})")
            warnings.warn(failed[-1], stacklevel=2)
            continue
        if match and (best is None or match.confidence > best[1].confidence):
            best = reader, match
    problems = {id(one): f"{one.name} {problem}." for one in documents if (problem := one.problem())}
    if best is None:
        if problems:
            raise AeroError(" ".join(list(problems.values())[:5]))
        names = _shortened([document.name for document in documents])
        if failed:
            raise AeroError(f"{names} cannot be read. {'. '.join(failed)}.")
        raise AeroError(
            f"No reader knows {names}. Possible are openAIP and other GeoJSON files, and AIXM 5.1. More readers can"
            " come with plugins."
        )
    match = best[1]
    if match.documents is not None:
        used = {id(document) for document in match.documents}
        left = [document for document in documents if id(document) not in used]
        left = [document for document in left if not any(document.name in note for note in match.notes)]
        match.notes += [
            f"Not read: {problems[id(document)]}" for document in left if id(document) in problems
        ][:5]
        if others := [document.name for document in left if id(document) not in problems]:
            match.notes.append(f"Not read: {_shortened(others)}")
    return best


def _shortened(names: Sequence[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _schema(reader: AeroReader, match: Match, options: Mapping[str, Any]) -> dict[str, Any]:
    schema = schema_of(reader.Options)
    for name, value in {**match.options, **options}.items():
        if name in schema["properties"]:
            schema["properties"][name]["default"] = value
    for name, choices in match.choices.items():
        schema["properties"][name]["enum"] = choices
    return schema


def _fields(proposed: SetFields, given: SetFields | Mapping[str, Any] | None) -> SetFields:
    if given is None:
        return proposed
    if isinstance(given, Mapping):
        named = {_CAMEL.get(name, name): value for name, value in given.items()}
        known = {one.name for one in fields(SetFields)}
        if unknown := [name for name in named if name not in known]:
            raise AeroError(f"A set has no field {unknown[0]!r}, only {', '.join(sorted(known))}.")
        given = replace(proposed, **named)
    wanted = replace(given, title=(given.title or "").strip() or proposed.title or "Own file")
    for name in ("country", "publisher", "licence", "attribution"):
        setattr(wanted, name, (getattr(wanted, name) or "").strip() or None)
    if wanted.country:
        wanted.country = wanted.country.upper()
        if wanted.country not in NAMES:
            raise AeroError(f"{wanted.country} is not a country code of two letters, such as DE.")
    if isinstance(wanted.effective_from, str):
        try:
            wanted.effective_from = (
                dt.date.fromisoformat(wanted.effective_from) if wanted.effective_from else None
            )
        except ValueError:
            raise AeroError(f"{wanted.effective_from!r} is not a date such as 2026-12-24.") from None
    return wanted


def _apply(documents: Sequence[Document], proposed: SetFields, wanted: SetFields) -> None:
    """What the user has changed holds for all files. What was only proposed stays as each file says it."""
    for document in documents:
        if wanted.country != proposed.country or document.country is None:
            document.country = wanted.country
        if wanted.publisher != proposed.publisher or document.publisher is None:
            document.publisher = wanted.publisher
        if wanted.effective_from != proposed.effective_from or document.effective_from is None:
            document.effective_from = wanted.effective_from
        changed = (wanted.licence, wanted.attribution) != (proposed.licence, proposed.attribution)
        if changed or document.licence is None:
            document.licence = _licence(wanted)


def _licence(wanted: SetFields) -> Licence | None:
    if not wanted.licence:
        return Licence("", wanted.attribution) if wanted.attribution else None
    return Licence(wanted.licence, wanted.attribution or "", noncommercial=_noncommercial(wanted.licence))


def _noncommercial(licence: str) -> bool | None:
    """Only for licences whose name says it. None: not known, which the page treats like True."""
    words = licence.lower().replace("-", " ").split()
    text = " ".join(words)
    if "nc" in words or "noncommercial" in words or "non commercial" in text or "not for commercial" in text:
        return True
    free = ("cc0", "cc by", "public domain", "odbl", "open government licence", "ogl")
    return False if any(text.startswith(name) for name in free) else None


def _free(
    title: str, date: dt.date, documents: Sequence[Document], old: store.AeroSet | None
) -> tuple[str, str]:
    """Name and title, with a number if another set has them. Only the same files with the same title replace a set, or
    any files the set ``old``."""
    mine = sorted(map(_digest, documents))
    known = {found.id: found for found in store.stored()}
    name, number = store.part(title), 1
    while True:
        end = (f"-{number}", f" ({number})") if number > 1 else ("", "")
        free, called = store.as_stored(store.aero_folder() / ADDED, name + end[0]), title + end[1]
        folder = store.aero_folder() / ADDED / free / date.isoformat()
        same = known.get(f"{ADDED}/{free}/{date.isoformat()}")
        if same and old and same.id == old.id:
            return free, called
        if same and same.title == called:
            if sorted(document["sha256"] for document in same.facts["documents"]) == mine:
                return free, called
        elif not folder.exists():
            return free, called
        number += 1


def _digest(document: Document) -> str:
    with document.path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _make(
    reader: AeroReader,
    match: Match,
    documents: Sequence[Document],
    options: Mapping[str, Any],
    wanted: SetFields,
    workplace: Path,
    source: str,
    name: str,
    date: dt.date,
    progress: Progress,
    cancel: Cancel | None,
    replaced: str | None = None,
) -> store.AeroSet:
    from .checks import Checked  # brings shapely

    try:
        parsed = check_parameters(reader.Options, {**match.options, **options})
    except ParameterError as error:
        raise AeroError(str(error)) from None
    expected = sum(count for _, count in match.contents) or None
    checked = Checked(documents)
    progress(0.0, "Reading")
    for number, record in enumerate(reader.read(documents, parsed)):
        if cancel:
            cancel.check()
        checked.add(record)
        if number % 200 == 0:
            share = min(1.0, number / expected) if expected else 0.5
            progress(share * _READ_SHARE, f"Reading, {number:,} records")
    if not (checked.airspaces or checked.navaids or checked.points or checked.procedures):
        reasons = Counter(f"{issue['code']}: {issue['detail']}" for issue in checked.issues).most_common(3)
        raise AeroError(
            "There is nothing in these files that can be used."
            + "".join(f" {reason} ({count} times)." for reason, count in reasons)
        )
    if cancel:
        cancel.check()
    progress(_READ_SHARE, "Checking which airspaces cover others")
    checked.finish()
    if cancel:
        cancel.check()
    progress(0.95, "Storing")
    return store.write(
        workplace / "set",
        source,
        name,
        date,
        checked,
        _info(documents, wanted, source, date),
        {"reader": reader.id, "options": plain_parameters(parsed), "engine": __version__},
        replaced,
    )


def _info(documents: Sequence[Document], wanted: SetFields, source: str, date: dt.date) -> dict[str, Any]:
    """What ``AeroSetInfo`` says about the set as a whole, from all its files."""
    licences = [document.licence for document in documents]
    noncommercial = {licence.noncommercial if licence else None for licence in licences}
    until = [document.effective_to for document in documents if document.effective_to]
    since = [document.effective_from for document in documents if document.effective_from]
    retrieved = [document.retrieved for document in documents if document.retrieved]
    return {
        "source": source,
        "title": wanted.title,
        "country": wanted.country,
        "retrieved": (min(retrieved).date() if retrieved else dt.datetime.now(dt.UTC).date()).isoformat(),
        "effectiveFrom": max(since).isoformat() if since else None,
        "effectiveTo": min(until).isoformat() if until else None,
        "publisher": _joined(document.publisher for document in documents),
        "licence": _joined(licence.name for licence in licences if licence),
        "attribution": _joined(licence.attribution for licence in licences if licence),
        "terms": _joined(document.terms for document in documents),
        # The strictest counts, and not known is stricter than free.
        "noncommercial": True if True in noncommercial else None if None in noncommercial else False,
        "added": source == ADDED,
    }


def _joined(texts: Any) -> str | None:
    return "; ".join(dict.fromkeys(text for text in texts if text)) or None
