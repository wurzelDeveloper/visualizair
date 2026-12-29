"""The reader for AIXM 5.1 and 5.1.1: recognises files, and turns what ``content`` found in them into records."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass

import pyarrow.compute as pc
import pyarrow.parquet as parquet

from ...airports import FILE as AIRPORTS
from ..model import (
    AeroError,
    Airspace,
    Document,
    Issue,
    Match,
    Navaid,
    NoOptions,
    Point,
    Probe,
    Record,
    SetFields,
)
from . import codes
from .codes import Kind
from .content import AirspaceData, Content, EquipmentData, NavaidData, read_content
from .tracks import Tracks
from .volumes import Library

_NAMESPACE = re.compile(rb"aixm\.aero/schema/(\d+(?:\.\d+)*)")
_TESTED = ("5.1", "5.1.1")
_CACHE = "aixm"
#: Terms of use in the notes of an inspection are cut after this many letters.
_LONG_TEXT = 300


class AixmReader:
    """Airspaces, navaids, designated points, departures, arrivals and approaches from AIXM files."""

    id = "aixm"
    title = "AIXM 5.1"
    Options = NoOptions

    def detect(self, probe: Probe) -> Match | None:
        found = [document for document in probe.documents if _version(document)]
        if not found:
            return None
        contents = [_content(document) for document in found]
        changes = [content for content in contents if _only_changes(content)]
        whole = [content for content in contents if content not in changes]
        if not whole:
            names = ", ".join(content.document.name for content in changes)
            raise AeroError(
                f"{names} holds only changes to an earlier edition (AIXM delta file), not whole airspaces. "
                "Add the complete file of the same date instead; publishers call it baseline or full data set."
            )
        versions = sorted({content.version for content in whole})
        notes = [
            f"{content.document.name} is left out: it holds only changes to an earlier edition."
            for content in changes
        ]
        if untested := [version for version in versions if version not in _TESTED]:
            notes.append(
                f"This reader is made for AIXM 5.1. Version {', '.join(untested)} may contain things it misses."
            )
        notes += _notes(whole)
        return Match(
            confidence=0.5 if untested else 0.99,
            title=f"AIXM {', '.join(versions)}",
            notes=notes,
            contents=_contents(whole),
            fields=_fields(whole),
            documents=[content.document for content in whole],
        )

    def read(self, documents: Sequence[Document], options: NoOptions) -> Iterator[Record]:
        contents = [_content(document) for document in documents]
        library = Library(contents)
        for content in contents:
            yield from content.issues
        yield from _double(contents)
        yield from _airspaces(library)
        yield from _navaids(contents)
        yield from _points(contents)
        yield from _procedures(contents)
        used = _used_holdings(contents)
        for content in contents:
            yield from _not_read(content, used)
            content.document.cache.pop(_CACHE, None)


def _version(document: Document) -> str | None:
    head = document.head()
    if b"<AIXM-Snapshot" in head or b"<AIXM-Update" in head:
        raise AeroError(
            f"{document.name} is an AIXM 4.5 file. Only AIXM 5.1 can be read; ask the publisher for that version."
        )
    if b"AIXMBasicMessage" not in head:
        return None
    found = _NAMESPACE.search(head)
    return found[1].decode() if found else None


def _content(document: Document) -> Content:
    """Read once, for ``detect`` and ``read``."""
    if _CACHE not in document.cache:
        document.cache[_CACHE] = read_content(document, _version(document) or "")
    return document.cache[_CACHE]


def _only_changes(content: Content) -> bool:
    kinds = content.interpretations
    return bool(kinds) and not (kinds["BASELINE"] or kinds["SNAPSHOT"])


# ---------------------------------------------------------------- what the files say about themselves


def _contents(contents: Sequence[Content]) -> list[tuple[str, int]]:
    total: Counter[str] = Counter()
    used = _used_holdings(contents)
    for content in contents:
        total.update(content.features)
        total["HoldingPattern"] -= len(used & content.holdings.keys())
    read = {"Airspace": "airspaces", "Navaid": "navaids", "DesignatedPoint": "points"}
    read |= {name: label for name, (_, label) in codes.PROCEDURES.items()}
    listed = [(label, total[name]) for name, label in read.items() if total[name]]
    return listed + [
        (f"{label}, not read yet", total[name]) for name, label in codes.FEATURES.items() if total[name] > 0
    ]


def _used_holdings(contents: Sequence[Content]) -> set[str]:
    """Holding patterns that belong to a leg of a procedure. They are drawn with it, or at least named."""
    return {leg.holding for content in contents for leg in content.legs.values() if leg.holding}


def _fields(contents: Sequence[Content]) -> SetFields:
    first = contents[0]
    publishers = dict.fromkeys(filter(None, (content.document.publisher for content in contents)))
    dates = [content.document.effective_from for content in contents if content.document.effective_from]
    begins = [content.latest_begin for content in contents if content.latest_begin]
    return SetFields(
        title=first.metadata.title or first.document.name.rpartition("/")[2].rpartition(".")[0],
        country=next(filter(None, (content.document.country for content in contents)), None)
        or _country(contents),
        publisher=", ".join(publishers) or None,
        attribution=", ".join(publishers) or None,
        effective_from=max(dates) if dates else max(begins).date() if begins else None,
    )


def _country(contents: Sequence[Content]) -> str | None:
    """From the letters that most designators begin with, if the airports with such codes are in one country."""
    begins = Counter(
        code[:2]
        for content in contents
        for code in (
            *(data.designator for data in content.airspaces),
            *(data.airport.title for data in content.procedures if data.airport),
        )
        if code and code[:2].isalpha()
    )
    if not begins:
        return None
    prefix, count = begins.most_common(1)[0]
    if count <= begins.total() / 2:
        return None
    airports = parquet.read_table(AIRPORTS, columns=["airport", "country"])
    countries = airports.filter(pc.starts_with(airports["airport"], prefix))["country"].to_pylist()
    found = Counter(countries).most_common(1)
    return found[0][0] if found and found[0][1] > len(countries) / 2 else None


def _notes(contents: Sequence[Content]) -> list[str]:
    notes = []
    if not any(content.document.effective_from for content in contents):
        begins = [content.latest_begin for content in contents if content.latest_begin]
        if begins:
            what = "airspace" if any(content.airspaces for content in contents) else "procedure"
            notes.append(
                f"The files do not say when they take effect. The newest {what} is valid from {max(begins).date()}."
            )
    for terms in dict.fromkeys(term for content in contents for term in content.metadata.terms):
        notes.append(f"Terms of use in the file: {_short(terms)}")
    return notes


def _short(text: str) -> str:
    return text if len(text) <= _LONG_TEXT else f"{text[:_LONG_TEXT].rpartition(' ')[0]} …"


def _double(contents: Sequence[Content]) -> Iterator[Issue]:
    """What is in the files more than once. The first one counts, so there is nothing to choose."""
    for name in ("airspaces", "navaids", "points", "procedures"):
        homes: dict[str, str] = {}
        for content in contents:
            again: Counter[str] = Counter()
            for data in getattr(content, name):
                if data.key in homes:
                    again[homes[data.key]] += 1
                else:
                    homes[data.key] = content.document.name
            for home, count in again.items():
                text = f"{count:,} {name} are there more than once; the first ones, in {home}, are used"
                yield Issue("warning", "double", text, name, None, content.document)


# ---------------------------------------------------------------- airspaces


def _airspaces(library: Library) -> Iterator[Record]:
    for key, data in library.airspaces.items():
        volumes = library.volumes(key)
        kind, known = _kind(library, data)
        if not known:
            yield Issue(
                "warning",
                "unknown_type",
                f'type {_source_type(data)} is not known, so its kind is "other"',
                data.name,
                key,
                data.document,
            )
        if not volumes:
            if not data.broken:
                why = "; ".join(library.missing.get(key, ())) or "the file gives no shape for it"
                yield Issue("rejected", "no_shape", why, data.name, key, data.document)
            continue
        yield Airspace(
            native_id=key,
            name=data.name,
            kind=kind.kind,
            source_type=_source_type(data),
            volumes=volumes,
            document=data.document,
            designator=data.designator,
            activity=kind.activity or _activity(data),
            military=kind.military or data.military,
            activation=data.activation,
            remarks=data.remarks,
            parts_of=library.wholes.get(key, []),
            incomplete="; ".join(library.missing.get(key, ())) or None,
            valid_from=data.valid_from,
            valid_to=data.valid_to,
        )
    yield from library.issues


def _source_type(data: AirspaceData) -> str:
    return "/".join(filter(None, (data.type, data.local_type))) or "none"


def _kind(library: Library, data: AirspaceData) -> tuple[Kind, bool]:
    """The kind, and whether the type is known."""
    if data.type == "PART":
        wholes = [library.airspaces[key] for key in library.wholes.get(data.key, ())]
        kinds = Counter(_kind(library, whole)[0] for whole in wholes if whole.type != "PART")
        return (kinds.most_common(1)[0][0], True) if kinds else (Kind("other"), True)
    kind = data.type.removesuffix("_P")
    local = (data.local_type or "").upper()
    found = (
        codes.LOCAL_TYPES.get((kind, local)) or codes.LOCAL_TYPES.get((None, local)) or codes.TYPES.get(kind)
    )
    if kind in codes.CONTROLLED_TYPES and _is_centre(library, data):
        found = codes.CENTRE
    return (found, True) if found else (Kind("other"), False)


def _is_centre(library: Library, data: AirspaceData) -> bool:
    return (
        library.gives_classes
        and not data.layers
        and all(volume.icao_class is None for volume in library.volumes(data.key))
    )


def _activity(data: AirspaceData) -> str | None:
    found = [codes.ACTIVITIES.get(code, "other") for code in data.activities]
    return next(filter(None, found), None)


# ---------------------------------------------------------------- navaids and points


@dataclass
class _Tuned:
    """What the equipment of a navaid adds to it."""

    position: tuple[float, float] | None = None
    frequency_khz: float | None = None
    channel: str | None = None


def _navaids(contents: Sequence[Content]) -> Iterator[Record]:
    equipment = {one.key: one for content in contents for one in content.equipment}
    used: set[str] = set()
    seen: set[str] = set()
    for content in contents:
        for data in content.navaids:
            if data.key in seen:
                continue
            seen.add(data.key)
            keys = [content.key_of(reference) for reference in data.equipment]
            used.update(keys)
            yield _navaid(data, [equipment[key] for key in keys if key in equipment], len(keys))
    for one in equipment.values():
        # Some files list the equipment only.
        if one.key not in used and one.feature not in codes.ONLY_PARTS:
            alone = NavaidData(one.key, one.document, one.feature, one.ident, one.name, one.position)
            yield _navaid(alone, [one], 1, codes.EQUIPMENT[one.feature])


def _navaid(
    data: NavaidData, parts: list[EquipmentData], listed: int, kind: str | None = None
) -> Navaid | Issue:
    tuned = _tuned(parts)
    position = data.position or tuned.position
    if position is None:
        why = (
            "neither it nor its equipment has a position"
            if parts or not listed
            else "its equipment is not in the file"
        )
        return Issue(
            "rejected", "no_position", f"Navaid {data.ident or ''}: {why}", data.name, data.key, data.document
        )
    return Navaid(
        native_id=data.key,
        name=data.name or data.ident or "",
        ident=data.ident,
        kind=kind or codes.NAVAIDS.get(data.type, "other"),
        source_type=data.type or "none",
        longitude=position[0],
        latitude=position[1],
        document=data.document,
        frequency_khz=tuned.frequency_khz,
        channel=tuned.channel,
    )


def _tuned(parts: list[EquipmentData]) -> _Tuned:
    """Position from the part that the file names for it, else from the most important one, which also has the frequency."""
    order = list(codes.EQUIPMENT)
    by_rank = sorted(parts, key=lambda part: order.index(part.feature))
    first = lambda values: next((value for value in values if value is not None), None)  # noqa: E731
    return _Tuned(
        position=first(part.position for part in (parts[:1] + by_rank)),
        frequency_khz=first(part.frequency_khz for part in by_rank),
        channel=first(part.channel for part in by_rank),
    )


def _points(contents: Sequence[Content]) -> Iterator[Record]:
    seen: set[str] = set()
    for data in (data for content in contents for data in content.points):
        if data.key in seen:
            continue
        seen.add(data.key)
        if data.position is None:
            yield Issue("rejected", "no_position", "DesignatedPoint", data.name, data.key, data.document)
            continue
        visual = re.fullmatch(codes.VFR_DESIGNATOR, data.designator or "") or any(
            re.search(codes.VRP, text) for text in data.remarks
        )
        airports = [code for code in dict.fromkeys(data.airports) if re.fullmatch(r"[A-Z]{4}", code)]
        name = data.name or data.designator or ""
        # Germany: "EDXX NOVEMBER 1". The airport has a field of its own.
        name = next((name[5:] for code in airports if name.startswith(f"{code} ") and name[5:]), name)
        yield Point(
            native_id=data.key,
            name=name,
            kind="vfr" if visual else codes.POINTS.get(data.type, "other"),
            source_type=data.type or "none",
            longitude=data.position[0],
            latitude=data.position[1],
            document=data.document,
            ident=data.designator if data.designator != name else None,
            airports=airports,
            remarks="; ".join(text for text in dict.fromkeys(data.remarks) if text != "VRP") or None,
        )


# ---------------------------------------------------------------- procedures


def _procedures(contents: Sequence[Content]) -> Iterator[Record]:
    tracks = Tracks(contents)
    for data in tracks.procedures.values():
        try:
            yield tracks.procedure(data)
        except (ValueError, ArithmeticError, LookupError, TypeError) as error:
            detail = f"{data.feature}: {type(error).__name__}: {error}"
            yield Issue("rejected", "unreadable", detail, data.name, data.key, data.document)


def _not_read(content: Content, used_holdings: set[str]) -> Iterable[Issue]:
    """What is in the file and goes nowhere: whole features, and single elements of those that are read."""
    read = {"Airspace", "GeoBorder", "Navaid", "DesignatedPoint", *codes.EQUIPMENT}
    read |= {*codes.PROCEDURES, *codes.LEGS}
    features = content.features.copy()
    features["HoldingPattern"] -= len(used_holdings & content.holdings.keys())
    for name, count in features.most_common():
        if name not in read and count > 0:
            label = codes.FEATURES.get(name, name)
            yield Issue("info", "not_read_yet", f"{count:,} {label}", label, None, content.document)
    for path, count in content.unread.most_common():
        yield Issue("info", "element_not_read", f"{count:,} x {path}", path, None, content.document)
