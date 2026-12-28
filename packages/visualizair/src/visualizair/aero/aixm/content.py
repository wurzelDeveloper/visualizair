"""What is in AIXM files, as plain data: each feature is read on its own here, references stay names.

``volumes`` and ``reader`` put them together afterwards, because a reference may lead to a later place or another file.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from ..model import Activation, AeroError, Document, Issue, Limit
from . import codes, shapes, times
from .curves import Position
from .notes import Notes, read_notes
from .xml import Node, read_features


@dataclass
class Contributor:
    """Another airspace whose shape is taken over."""

    airspace: str
    #: What the publisher writes beside the reference, often its designator.
    title: str | None
    only_outline: bool


@dataclass
class Component:
    """One step of making the shape of an airspace."""

    operation: str
    sequence: int
    patches: list[shapes.Patch]
    contributors: list[Contributor]
    lower: Limit
    upper: Limit


@dataclass
class Layer:
    """A class with the levels it is valid for."""

    icao_class: str | None
    lower: Limit
    upper: Limit


@dataclass
class AirspaceData:
    key: str
    document: Document
    type: str = ""
    local_type: str | None = None
    designator: str | None = None
    name: str = ""
    military: bool = False
    activities: list[str] = field(default_factory=list)
    layers: list[Layer] = field(default_factory=list)
    components: list[Component] = field(default_factory=list)
    activation: list[Activation] = field(default_factory=list)
    remarks: str | None = None
    valid_from: dt.datetime | None = None
    valid_to: dt.datetime | None = None
    #: Why its shape cannot be made.
    broken: str | None = None


@dataclass
class EquipmentData:
    key: str
    document: Document
    feature: str
    ident: str | None = None
    name: str = ""
    position: Position | None = None
    frequency_khz: float | None = None
    channel: str | None = None


@dataclass
class NavaidData:
    key: str
    document: Document
    type: str = ""
    ident: str | None = None
    name: str = ""
    position: Position | None = None
    #: References to its equipment. First the one whose place is that of the navaid, if the file says so.
    equipment: list[str] = field(default_factory=list)


@dataclass
class PointData:
    key: str
    document: Document
    type: str = ""
    designator: str | None = None
    name: str = ""
    position: Position | None = None


@dataclass
class Metadata:
    """What a file says about itself."""

    title: str | None = None
    publisher: str | None = None
    terms: list[str] = field(default_factory=list)


@dataclass
class Content:
    """Everything of one file."""

    document: Document
    version: str
    metadata: Metadata = field(default_factory=Metadata)
    airspaces: list[AirspaceData] = field(default_factory=list)
    borders: dict[str, list[Position]] = field(default_factory=dict)
    navaids: list[NavaidData] = field(default_factory=list)
    equipment: list[EquipmentData] = field(default_factory=list)
    points: list[PointData] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    #: ``gml:id`` to key, for references inside the file.
    ids: dict[str, str] = field(default_factory=dict)
    #: All features by name, and all time slices by interpretation.
    features: Counter[str] = field(default_factory=Counter)
    interpretations: Counter[str] = field(default_factory=Counter)
    #: Paths of elements with content that nobody has read.
    unread: Counter[str] = field(default_factory=Counter)
    latest_begin: dt.datetime | None = None

    def key_of(self, reference: str) -> str:
        """The key of the feature that a reference means: "urn:uuid:…", "#uuid.…" or "#" and an id in this file."""
        target = reference.strip()
        if target.startswith("#") and target[1:] in self.ids:
            return self.ids[target[1:]]
        return re.sub(r"^(#|urn:uuid:|uuid\.|urn\.uuid\.)+", "", target).lower()


def read_content(document: Document, version: str, check: Callable[[], None] = lambda: None) -> Content:
    """Reads a file once. The document gets publisher and dates from it, unless they are known already."""
    content = Content(document, version)
    kinds: dict[str, Callable[[Content, str, Node], None]] = {
        "Airspace": _airspace,
        "GeoBorder": _border,
        "Navaid": _navaid,
        "DesignatedPoint": _point,
        **dict.fromkeys(codes.EQUIPMENT, _equipment),
    }

    def feature(node: Node) -> None:
        content.features[node.name] += 1
        for element in node.element.iterfind("{*}timeSlice/*/{*}interpretation"):
            content.interpretations[(element.text or "").strip()] += 1
        if node.name not in kinds:
            return
        key = (node.text("identifier") or node.gml_id or f"{node.name} {content.features[node.name]}").lower()
        if node.gml_id:
            content.ids[node.gml_id] = key
        chosen = _baseline(content, key, node)
        if chosen is None:
            return
        try:
            kinds[node.name](content, key, chosen)
        except (ValueError, ArithmeticError, LookupError, TypeError) as error:
            name = chosen.text("name") or chosen.text("designator") or ""
            _issue(content, "rejected", "unreadable", key, name, f"{node.name}: {error}")
        for path, count in _unread(node, chosen).items():
            content.unread[path] += count

    read_features(document.path, document.name, feature, lambda node: _metadata(content, node), check)
    if not content.features:
        raise AeroError(f"{document.name} is an AIXM file without any content.")
    return content


def _issue(content: Content, severity: str, code: str, key: str | None, name: str, detail: str) -> None:
    content.issues.append(Issue(severity, code, detail, name, key, content.document))


def _unread(node: Node, chosen: Node) -> Counter[str]:
    """By the names of properties, which begin with small letters. The elements between them only repeat their types."""
    found: Counter[str] = Counter()
    # Other time slices have an issue of their own.
    others = [one for time in node.all("timeSlice") for one in time.children() if one is not chosen]
    node.unread(node.name, found, others)
    short: Counter[str] = Counter()
    for path, count in found.items():
        feature, _, *names = path.split("/")
        if names[-1] not in codes.NOT_NEEDED:
            short["/".join([feature, *(name for name in names if name[0].islower())])] += count
    return short


# ---------------------------------------------------------------- time slices


def _baseline(content: Content, key: str, feature: Node) -> Node | None:
    """The time slice with the state of the feature. The others are changes to it, or its state at other times."""
    slices = [child for time in feature.all("timeSlice") for child in time.children()]
    states = [one for one in slices if one.text("interpretation") in ("BASELINE", "SNAPSHOT")]
    changes = Counter(one.text("interpretation") for one in slices if one not in states)
    if not states:
        name = next((one.text("name") or one.text("designator") or "" for one in slices), "")
        only = f"only as a change ({', '.join(map(str, changes))})" if changes else "without a time slice"
        _issue(content, "rejected", "no_state", key, name, f"{feature.name} is in the file {only}")
        return None
    if len(states) > 1:
        states.sort(key=_order)
        # One slice for each period of validity. The one that counts is the last that has begun when the data takes effect.
        effective = content.document.effective_from
        begun = [
            one
            for one in states
            if effective and (begin := _validity(one)[0]) is not None and begin.date() <= effective
        ]
        chosen = begun[-1] if begun else states[-1]
        begin = _validity(chosen)[0]
        _issue(
            content,
            "info",
            "several_states",
            key,
            chosen.text("name") or "",
            f"the file has {len(states)} states; the one valid from {begin.date() if begin else 'an unknown date'} is used",
        )
    else:
        chosen = states[0]
    if changes:
        _issue(
            content,
            "warning",
            "changes_not_used",
            key,
            chosen.text("name") or "",
            f"changes beside the state are not applied: {', '.join(f'{n} x {kind}' for kind, n in changes.items())}",
        )
    return chosen


def _order(state: Node) -> tuple[int, int]:
    return _number(state.text("sequenceNumber")), _number(state.text("correctionNumber"))


def _number(text: str | None) -> int:
    return int(text) if text and text.isdecimal() else 0


def _float(text: str | None) -> float:
    try:
        return float(text or "nan")
    except ValueError:
        return math.nan


def _validity(state: Node) -> tuple[dt.datetime | None, dt.datetime | None]:
    period = state.one("validTime", "TimePeriod")
    if period is None:
        return _moment(state.text("validTime", "TimeInstant", "timePosition")), None
    return _moment(period.text("beginPosition")), _moment(period.text("endPosition"))


def _moment(text: str | None) -> dt.datetime | None:
    try:
        found = dt.datetime.fromisoformat(text) if text else None
    except ValueError:
        return None
    return found.replace(tzinfo=dt.UTC) if found and found.tzinfo is None else found


# ---------------------------------------------------------------- features


def _airspace(content: Content, key: str, state: Node) -> None:
    data = AirspaceData(key, content.document)
    data.type, data.local_type = state.text("type") or "", state.text("localType")
    data.designator = state.text("designator")
    data.name = state.text("name") or data.designator or ""
    data.military = state.text("controlType") == "MIL"
    data.valid_from, data.valid_to = _validity(state)
    if data.valid_from and (content.latest_begin is None or data.valid_from > content.latest_begin):
        content.latest_begin = data.valid_from
    content.airspaces.append(data)

    notes = read_notes(state)
    extra: list[str] = []
    data.layers = [layer for given in state.all("class") for layer in _layers(given, extra)]
    try:
        data.components = [
            _component(component, notes, extra)
            for given in state.all("geometryComponent")
            for component in given.all("AirspaceGeometryComponent")
        ]
    except (ValueError, ArithmeticError, LookupError, TypeError) as error:
        data.broken = str(error)
    activations = [one for given in state.all("activation") for one in given.all("AirspaceActivation")]
    data.activities = [code for one in activations if (code := one.text("activity"))]
    data.activation = times.read(activations, notes.take("activation"))
    data.remarks = "; ".join(dict.fromkeys([*notes.rest(), *extra])) or None


def _component(node: Node, notes: Notes, extra: list[str]) -> Component:
    given = node.one("theAirspaceVolume", "AirspaceVolume")
    if given is None:
        raise ValueError("a part of its geometry has no volume")
    extra += read_notes(node).rest()
    own = read_notes(given)
    component = Component(
        operation=node.text("operation") or "",
        sequence=_number(node.text("operationSequence")),
        patches=shapes.surface(given.one("horizontalProjection")),
        contributors=[],
        lower=_limit(given, "lower", [*own.limit("lower"), *notes.limit("lower")]),
        upper=_limit(given, "upper", [*own.limit("upper"), *notes.limit("upper")]),
    )
    extra += own.rest()
    for part in given.all("contributorAirspace"):
        dependency = part.one("AirspaceVolumeDependency")
        reference = dependency.one("theAirspace") if dependency else None
        if reference is None or not reference.href:
            raise ValueError("a reference to another airspace is empty")
        only_outline = dependency.text("dependency") == "HORZ_PROJECTION"
        component.contributors.append(Contributor(reference.href, reference.title, only_outline))
    if given.one("centreline") is not None:
        raise ValueError("its shape is given as a line with a width, which is not read yet")
    return component


def _layers(given: Node, extra: list[str]) -> list[Layer]:
    layers = []
    for one in given.all("AirspaceLayerClass"):
        icao_class = one.text("classification")
        extra += read_notes(one).rest()
        levels = [level for levels in one.all("associatedLevels") for level in levels.all("AirspaceLayer")]
        for level in levels:
            notes = read_notes(level)
            lower = _limit(level, "lower", notes.limit("lower"))
            upper = _limit(level, "upper", notes.limit("upper"))
            layers.append(Layer(icao_class, lower, upper))
            extra += [f"class {icao_class}: {text}" if icao_class else text for text in notes.rest()]
        if not levels:
            layers.append(Layer(icao_class, Limit(), Limit()))
    return layers


def _limit(node: Node, side: str, notes: list[str]) -> Limit:
    """A limit as published."""
    text = node.text(f"{side}Limit")
    unit = node.one(f"{side}Limit").attribute("uom") if text else None
    ref = node.text(f"{side}LimitReference")
    meaning, remark = codes.REFERENCES.get(ref or "", (ref, ""))
    second = "minimumLimit" if side == "lower" else "maximumLimit"
    if other := node.text(second):
        words = "at least" if side == "lower" else "at most"
        parts = (words, other, node.one(second).attribute("uom"), node.text(f"{second}Reference"))
        notes = [" ".join(part for part in parts if part), *notes]
    note = "; ".join(dict.fromkeys(filter(None, [remark, *notes]))) or None
    if text is None:
        return Limit(note=note)
    if text == "UNL":
        return Limit(note=note, unlimited=True)
    if text == "GND":
        return Limit(0, "FT", "SFC", note)
    try:
        value = float(text)
    except ValueError:  # FLOOR and CEILING: that of the airspace around it
        return Limit(note="; ".join(filter(None, [text.lower(), note])))
    if unit == "FL":
        return Limit(value, unit, meaning or "STD", note, unlimited=value in codes.UNLIMITED_FL)
    if unit == "SM":  # standard metres: pressure altitude
        return Limit(value, "M", "STD", note)
    return Limit(value, unit, meaning, note)


def _border(content: Content, key: str, state: Node) -> None:
    content.borders[key] = shapes.line(state.one("border"))


def _navaid(content: Content, key: str, state: Node) -> None:
    data = NavaidData(key, content.document, state.text("type") or "", state.text("designator"))
    data.name = state.text("name") or data.ident or ""
    data.position = shapes.position(state.one("location"))
    parts = [part for given in state.all("navaidEquipment") for part in given.all("NavaidComponent")]
    parts.sort(key=lambda part: part.text("providesNavigableLocation") != "YES")
    data.equipment = [link.href for part in parts for link in part.all("theNavaidEquipment") if link.href]
    content.navaids.append(data)


def _equipment(content: Content, key: str, state: Node) -> None:
    data = EquipmentData(
        key, content.document, state.element.tag.rpartition("}")[2].removesuffix("TimeSlice")
    )
    data.ident = state.text("designator")
    data.name = state.text("name") or data.ident or ""
    data.position = shapes.position(state.one("location"))
    data.channel = state.text("channel")
    # A DME is tuned by the frequency of the VOR that would go with its channel, even if there is none.
    given = state.one("frequency") or state.one("ghostFrequency")
    if given is not None:
        unit = (given.attribute("uom") or "").upper()
        frequency = _float(given.value) * codes.FREQUENCIES_KHZ.get(unit, math.nan)
        low, high = codes.NDB_KHZ if data.feature == "NDB" else codes.OTHERS_KHZ
        if low <= frequency <= high:
            data.frequency_khz = round(frequency, 3)
        else:
            why = f"frequency {given.value} {unit or 'without unit'} is not possible for {data.feature} and left out"
            _issue(content, "warning", "unknown_frequency", key, data.name, why)
    content.equipment.append(data)


def _point(content: Content, key: str, state: Node) -> None:
    data = PointData(key, content.document, state.text("type") or "", state.text("designator"))
    data.name = state.text("name") or data.designator or ""
    data.position = shapes.position(state.one("location"))
    content.points.append(data)


# ---------------------------------------------------------------- the file itself


def _metadata(content: Content, node: Node) -> None:
    """ISO 19139. Only a few of its many elements; the rest is about how to reach the publisher."""
    root, found, document = node.element, content.metadata, content.document
    citation = "{*}MD_Metadata/{*}identificationInfo/*/{*}citation/*"
    found.title = _first(root, f"{citation}/{{*}}title/*")
    found.publisher = _first(
        root, f"{citation}/{{*}}citedResponsibleParty/*/{{*}}organisationName/*"
    ) or _first(root, "{*}MD_Metadata/{*}contact/*/{*}organisationName/*")
    for name in ("useLimitation", "otherConstraints", "specificUsage"):
        for element in root.iterfind(f"{{*}}MD_Metadata/{{*}}identificationInfo//{{*}}{name}/*"):
            text = " ".join("".join(element.itertext()).split())
            if text and text not in found.terms:
                found.terms.append(text)
    extent = "{*}MD_Metadata/{*}identificationInfo/*/{*}extent//{*}TimePeriod"
    begin, end = (
        _moment(_first(root, f"{extent}/{{*}}beginPosition")),
        _moment(_first(root, f"{extent}/{{*}}endPosition")),
    )
    document.publisher = document.publisher or found.publisher
    document.terms = document.terms or "; ".join(found.terms) or None
    if document.effective_from is None and begin:
        document.effective_from, document.effective_to = begin.date(), end.date() if end else None


def _first(root, path: str) -> str | None:
    element = root.find(path)
    return " ".join((element.text or "").split()) or None if element is not None else None
