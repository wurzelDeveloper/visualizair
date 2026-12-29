"""Departures, arrivals and approaches with their legs, as plain data. References stay names, as in ``content``.

``tracks`` puts them together: a procedure lists its legs by reference, and they stand anywhere in the files.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from ..model import Document, Hold, Limit
from . import codes, shapes
from .curves import Position
from .fields import limit, measure, number, validity, whole_number
from .notes import read_notes
from .xml import Node


@dataclass
class Fix:
    """A place that a leg begins or ends at: a waypoint, a navaid, the threshold of a runway."""

    #: Of the feature. Empty if the file gives only a position.
    key: str
    #: What the publisher writes beside the reference: the name on the chart.
    title: str | None = None
    position: Position | None = None
    role: str | None = None
    fly_over: bool | None = None
    is_runway: bool = False


@dataclass
class LegData:
    key: str
    document: Document
    feature: str
    #: References to the procedures that it says it belongs to.
    procedure: str | None = None
    type: str | None = None
    start: Fix | None = None
    end: Fix | None = None
    points: list[Position] = field(default_factory=list)
    lower: Limit = field(default_factory=Limit)
    upper: Limit = field(default_factory=Limit)
    height_rule: str | None = None
    speed_kt: float | None = None
    speed_rule: str | None = None
    course: float | None = None
    length_m: float | None = None
    turn: str | None = None
    holding: str | None = None
    #: How long it is flown straight in a hold.
    minutes: float | None = None
    remarks: list[str] = field(default_factory=list)
    navigation: list[str] = field(default_factory=list)
    #: Metres of ``points`` that are not from the file.
    calculated_m: float = 0.0


@dataclass
class TransitionData:
    """A part of a procedure."""

    name: str | None
    role: str | None
    runways: list[Fix]
    #: References, in the order of flight.
    legs: list[str]
    points: list[Position]


@dataclass
class ProcedureData:
    key: str
    document: Document
    feature: str
    kind: str
    name: str = ""
    designator: str | None = None
    airport: Fix | None = None
    runways: list[Fix] = field(default_factory=list)
    rnav: bool | None = None
    transitions: list[TransitionData] = field(default_factory=list)
    instructions: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    remarks: list[str] = field(default_factory=list)
    #: The publisher says that there are no legs, or not all of them.
    only_listed: bool = False
    valid_from: dt.datetime | None = None
    valid_to: dt.datetime | None = None


#: Told in words what could not be read.
Problem = Callable[[str], None]


# ---------------------------------------------------------------- procedures


def read_procedure(
    key: str, document: Document, feature: str, state: Node, problem: Problem
) -> ProcedureData:
    data = ProcedureData(key, document, feature, codes.PROCEDURES[feature][0])
    given, name = state.text("designator"), state.text("name")
    if data.kind == "approach":
        data.designator, data.name = _approach_name(name or given or "")
    else:
        data.designator, data.name = given, _route_name(given or name or "")
    data.valid_from, data.valid_to = validity(state)
    data.airport = _reference(state.one("airportHeliport"))
    data.rnav = {"YES": True, "NO": False}.get(state.text("RNAV") or "")
    if data.kind == "approach" and data.airport and data.airport.title:
        # Germany: "EDXX ILS RWY 23". The airport is shown beside the name anyway.
        data.name = re.sub(rf"^{re.escape(data.airport.title)}(?: -)? (?=\S)", "", data.name)
    data.runways = _runways([one for name in ("takeoff", "arrival", "landing") for one in state.all(name)])
    data.transitions = [
        _transition(one, data.instructions, problem)
        for given in state.all("flightTransition")
        for one in given.all("ProcedureTransition")
    ]
    if text := state.text("instruction"):
        data.instructions.insert(0, text)
    for group in (
        one for given in state.all("missedInstruction") for one in given.all("MissedApproachGroup")
    ):
        if text := group.text("instruction"):
            data.instructions.append(f"Missed approach: {text}")
    data.categories = [
        category.removeprefix("OTHER:")
        for given in state.all("aircraftCharacteristic")
        for one in given.all("AircraftCharacteristic")
        if (category := one.text("aircraftLandingCategory"))
    ]
    notes = read_notes(state, codes.MACHINE_PURPOSES).rest()
    data.remarks = [text for text in notes if not re.match(codes.ONLY_LISTED, text)]
    data.only_listed = len(data.remarks) < len(notes)
    return data


def _route_name(designator: str) -> str:
    """As pilots write it: "AMLUH 4B" for "AMLUH4B"."""
    found = re.fullmatch(r"([A-Z]{2,5}) ?(\d[A-Z]?)", designator)
    return f"{found[1]} {found[2]}" if found else designator


def _approach_name(name: str) -> tuple[str | None, str]:
    """Germany: the code of the approach in ARINC 424 stands in front: "I109-Z: ILS-Z RWY09"."""
    found = re.fullmatch(r"([A-Z][A-Z0-9-]{2,6}) ?: (.+)", name)
    return (found[1].rstrip("-"), found[2]) if found else (None, name)


def _transition(node: Node, instructions: list[str], problem: Problem) -> TransitionData:
    name, role = node.text("transitionId"), codes.PHASES.get(node.text("type") or "")
    listed = [one for given in node.all("transitionLeg") for one in given.all("ProcedureTransitionLeg")]
    listed.sort(key=lambda one: whole_number(one.text("seqNumberARINC")))
    legs = [link.href for one in listed for link in one.all("theSegmentLeg") if link.href]
    if text := node.text("instruction"):
        about = "Missed approach" if role == "missed" else name
        instructions.append(f"{about}: {text}" if about else text)
    if role in ("final", "missed"):
        # There is one of each, and the names are no more than "FINAL", "MISS" or "MAPCH".
        name = None
    runways = _runways(node.all("departureRunwayTransition"))
    return TransitionData(name, role, runways, legs, _track(node, problem))


def _runways(places: list[Node]) -> list[Fix]:
    links = [
        link
        for place in places
        for area in place.all("LandingTakeoffAreaCollection")
        for link in area.all("runway")
    ]
    return [found for link in links if (found := _reference(link))]


def _reference(node: Node | None) -> Fix | None:
    if node is None or not node.href:
        return None
    return Fix(node.href, _title(node))


def _title(link: Node) -> str | None:
    """Some titles are a description of the feature: "urn:aixm:DesignatedPoint(…;aixm:designator=ABCDE;…)"."""
    title = " ".join((link.title or "").split())
    if title.startswith("urn:"):
        found = re.search(r"[:;(]designator=([^;()]+)", title)
        return found[1].strip() or None if found else None
    return title or None


def _track(node: Node, problem: Problem) -> list[Position]:
    try:
        return shapes.track(node.one("trajectory"))
    except (ValueError, ArithmeticError, LookupError, TypeError) as error:
        problem(f"its line cannot be read: {error}")
        return []


# ---------------------------------------------------------------- legs


def read_leg(key: str, document: Document, feature: str, state: Node, problem: Problem) -> LegData:
    data = LegData(key, document, feature)
    owner = next(filter(None, map(state.one, ("departure", "arrival", "approach"))), None)
    data.procedure = owner.href if owner and owner.href else None
    data.type = state.text("legTypeARINC")
    data.start, data.end = _fix(state.one("startPoint")), _fix(state.one("endPoint"))
    data.points = _track(state, problem)
    _heights(data, state)
    _speed(data, state)
    _course(data, state)
    data.length_m = measure(state.one("length"), codes.LENGTHS_M)
    data.turn = codes.TURNS.get(state.text("turnDirection") or "")
    holding = state.one("holding", "HoldingUse", "theHoldingPattern")
    data.holding = holding.href if holding and holding.href else None
    data.minutes = measure(state.one("duration"), codes.MINUTES)
    for craft in (
        one for given in state.all("aircraftCategory") for one in given.all("AircraftCharacteristic")
    ):
        for name in ("navigationSpecification", "navigationEquipment"):
            if code := craft.text(name):
                words = codes.NAVIGATION.get(code) or code.removeprefix("OTHER:").replace("_", " ")
                data.navigation.append(words)
    data.remarks += [text for text in read_notes(state).rest() if not re.fullmatch(codes.MACHINE_NOTES, text)]
    return data


def _fix(node: Node | None) -> Fix | None:
    given = next(iter(node.children()), None) if node else None
    if given is None:
        return None
    fix = Fix("")
    for child in given.children():
        if child.name == "pointChoice_position":
            fix.position = shapes.position(child)
        elif child.name.startswith("pointChoice_") and child.href:
            fix.key, fix.title = child.href, _title(child)
            fix.is_runway = child.name == "pointChoice_runwayPoint"
    fix.role = given.text("role")
    fix.fly_over = {"YES": True, "NO": False}.get(given.text("flyOver") or "")
    return fix if fix.key or fix.position else None


def _heights(data: LegData, state: Node) -> None:
    data.lower, data.upper = (limit(state, side, [], "Altitude") for side in ("lower", "upper"))
    use = state.text("altitudeInterpretation")
    data.height_rule = codes.RULES.get(use or "")
    if use in codes.USES:
        data.remarks.append(f"height {codes.USES[use]}")
    lower, upper = (one.value is not None or one.unlimited for one in (data.lower, data.upper))
    needed = {"at_or_above": lower, "at": lower, "at_or_below": upper, "between": lower and upper}
    if data.height_rule and not needed[data.height_rule]:
        # "Between" with one height only, or a rule for the height that is not there.
        data.height_rule = {(True, False): "at_or_above", (False, True): "at_or_below"}.get((lower, upper))


def _speed(data: LegData, state: Node) -> None:
    given = state.one("speedLimit")
    if given is None:
        return
    use = state.text("speedInterpretation")
    data.speed_kt = measure(given, codes.SPEEDS_KT)
    if data.speed_kt is None:
        data.remarks.append(f"speed {given.value} {given.attribute('uom') or '(unit not published)'}")
        return
    data.speed_kt = round(data.speed_kt, 1)
    data.speed_rule = codes.RULES.get(use or "")
    if data.speed_rule == "between":
        data.speed_rule = None
    if use in codes.USES:
        data.remarks.append(f"speed {codes.USES[use]}")
    if (reference := state.text("speedReference")) not in (None, "IAS"):
        data.remarks.append(f"speed is {reference}")


def _course(data: LegData, state: Node) -> None:
    kind, course = state.text("courseType"), number(state.text("course"))
    if not 0 <= course <= 360:
        return
    if kind in codes.TRUE_COURSES:
        data.course = round(course, 2)
    else:
        what = "magnetic" if kind in codes.MAGNETIC_COURSES else (kind or "reference not published")
        data.remarks.append(f"course {course:05.1f}° ({what})")


def resolve(
    procedures: Iterable[ProcedureData], legs: Iterable[LegData], key_of: Callable[[str], str]
) -> None:
    """Turns references into keys. Only possible at the end of a file, because they may lead to a later place."""
    for data in procedures:
        for one in data.transitions:
            one.legs = list(map(key_of, one.legs))
        for fix in filter(
            None, [data.airport, *data.runways, *(r for one in data.transitions for r in one.runways)]
        ):
            fix.key = key_of(fix.key)
    for leg in legs:
        leg.procedure = key_of(leg.procedure) if leg.procedure else None
        leg.holding = key_of(leg.holding) if leg.holding else None
        for fix in (leg.start, leg.end):
            if fix and fix.key:
                fix.key = key_of(fix.key)


# ---------------------------------------------------------------- what legs refer to


def read_holding(state: Node) -> tuple[str, Hold]:
    """A holding pattern in words, and for drawing it."""
    parts = []
    turn = codes.TURNS.get(state.text("turnDirection") or "")
    if turn:
        parts.append(f"{turn} turns")
    minutes = measure(
        state.one("outboundLegSpan_endTime", "HoldingPatternDuration", "duration"), codes.MINUTES
    )
    metres = measure(
        state.one("outboundLegSpan_endDistance", "HoldingPatternDistance", "length"), codes.LENGTHS_M
    )
    if minutes:
        parts.append(f"{round(minutes, 1):g} min")
    if metres:
        parts.append(f"{round(metres / codes.LENGTHS_M['NM'], 1):g} NM")
    speed = measure(state.one("speedLimit"), codes.SPEEDS_KT)
    if speed:
        parts.append(f"max {speed:.0f} kt")
    # AIXM says only of the outbound course what it is measured from. The other way is the course to the fix.
    course = number(state.text("outboundCourse"))
    is_true = state.text("outboundCourseType") in codes.TRUE_COURSES and 0 <= course <= 360
    hold = Hold(
        turn,
        minutes or None,
        metres or None,
        round(speed, 1) if speed else None,
        (course + 180) % 360 if is_true else None,
        limit(state, "lower", []),
    )
    return f"holding pattern: {', '.join(parts)}" if parts else "holding pattern", hold


def read_airport(state: Node) -> str | None:
    """Its ICAO code."""
    code = state.text("locationIndicatorICAO") or state.text("designator")
    return code if code and re.fullmatch(r"[A-Z]{4}", code) else None
