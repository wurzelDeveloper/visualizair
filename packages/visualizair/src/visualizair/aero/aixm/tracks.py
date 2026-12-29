"""Procedures made of their legs: which fix is where, and one line without gaps where the files allow it.

Two habits of files matter here:

1. Which end of a leg its fix belongs to. AIXM has a start and an end point. Germany gives the first fix of ARINC 424 as
   the start point, and that is where most legs END. So the type of the leg and the leg before it decide, see ``_ends``.
2. What happens between two legs. Lines end at a fix and begin again where the aircraft is on the next one, so the turn is
   missing. If the next line only begins later on the straight way from the fix, it is made longer. If one circular arc
   touches both lines, it is that turn. In all other cases the gap stays, and ``incomplete`` says so. What is added is
   counted in ``Leg.calculated_m``, and a remark names the turns.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from itertools import pairwise

import pyarrow.parquet as parquet
from shapely.geometry import LineString

from ...airports import FILE as AIRPORTS
from ..model import Hold, Leg, Procedure, ProcedurePart
from . import codes, curves
from .content import Content
from .curves import WGS84, Position
from .procedures import Fix, LegData, ProcedureData, TransitionData

#: Places closer than this are the same fix. A navaid and the waypoint of the same name are up to 40 m apart.
_SAME_FIX_M = 100.0
#: A gap up to this is only the rounding of positions.
_TOUCH_M = 1.0
#: How far two directions may differ and still be the same, in degrees; and if no arc fits.
_STRAIGHT = 2.0
_ALMOST_STRAIGHT = 5.0
#: How far the direction from one end of an arc to the other may be off. In the German file it is up to
#: 0.1 for turns, and more only for bends of a few degrees.
_TANGENT = 1.0
#: How far the published course of a leg may be from the straight line between its fixes.
_COURSE = 3.0
#: Corners closer than this say nothing about a direction: their positions are rounded.
_SHORT_M = 50.0
#: Turns of aircraft are not wider than this. The widest in the German file has 20 km.
_MAX_RADIUS_M = 30_000.0
#: Direct to a fix: from here on, in degrees, the turn at the beginning is too large to leave it out.
_SMALL_TURN = 30.0
#: Longer remarks are cut. The longest ones in the German file have 1,526 letters.
_LONG_REMARKS = 2000
_HOLDS = ("HM", "HF", "HA")


@dataclass
class _Way:
    """What has been flown before a leg."""

    #: The end of it. Empty if it is not known where that is.
    points: list[Position] = field(default_factory=list)
    fix: Fix | None = None


class Tracks:
    """All procedures of an import. Legs, waypoints and navaids may be in other files than the procedures."""

    def __init__(self, contents: Sequence[Content]) -> None:
        self.procedures: dict[str, ProcedureData] = {}
        self._legs: dict[str, LegData] = {}
        self._holdings: dict[str, tuple[str, Hold]] = {}
        self._airports: dict[str, str] = {}
        self._runways: dict[str, str] = {}
        self._places: dict[str, Position] = {}
        self._names: dict[str, str] = {}
        for content in contents:
            for data in content.procedures:
                self.procedures.setdefault(data.key, data)
            self._legs = content.legs | self._legs
            self._holdings |= content.holdings
            self._airports |= content.airports
            self._runways |= content.runways
            self._places |= content.runway_points
            for point in content.points:
                self._name(point.key, point.designator or point.name, point.position)
            for navaid in content.navaids:
                self._name(navaid.key, navaid.ident or navaid.name, navaid.position)
        if not self.procedures:
            return
        fixes = [fix for leg in self._legs.values() for fix in (leg.start, leg.end) if fix and fix.key]
        for fix in fixes:
            if fix.title:
                self._names.setdefault(fix.key, fix.title)
        self._learn_places()
        for fix in fixes:
            fix.title = fix.title or self._names.get(fix.key)
            fix.position = fix.position or self._places.get(fix.key)
        self._owned: dict[str, list[LegData]] = {}
        for leg in self._legs.values():
            if leg.procedure:
                self._owned.setdefault(leg.procedure, []).append(leg)

    def _name(self, key: str, name: str, position: Position | None) -> None:
        if name:
            self._names.setdefault(key, name)
        if position:
            self._places.setdefault(key, position)

    def _learn_places(self) -> None:
        """The place of a fix that is in none of the files: where the lines of the legs to it end."""
        found: dict[str, list[Position]] = {}
        for leg in self._legs.values():
            fixes = {fix.key for fix in (leg.start, leg.end) if fix}
            if leg.points and len(fixes) == 1 and leg.type and leg.type != "IF":
                key = fixes.pop()
                if key and key not in self._places and (_ends_at_fix(leg.type) or leg.type[0] == "F"):
                    found.setdefault(key, []).append(leg.points[0 if leg.type[0] == "F" else -1])
        for key, places in found.items():
            if all(curves.distance(places[0], place) < _SAME_FIX_M for place in places[1:]):
                self._places[key] = places[0]

    # ------------------------------------------------------------ one procedure

    def procedure(self, data: ProcedureData) -> Procedure:
        lacks: Counter[str] = Counter()
        transitions = data.transitions
        if not any(one.legs or one.points for one in transitions) and (owned := self._owned.get(data.key)):
            # Legs that know their procedure, which does not know them.
            if any(leg.points for leg in owned):
                transitions = [TransitionData(None, None, [], [leg.key], []) for leg in owned]
                lacks["order"] = 1
        order = codes.PART_ORDER[data.kind]
        default = "approach" if data.kind == "approach" else "common"
        parts: list[ProcedurePart] = []
        landing: list[Position] = []
        for one in sorted(transitions, key=lambda one: order.index(one.role or default)):
            part, flown = self._part(one, one.role or default, landing, lacks)
            if part:
                parts.append(part)
            # A missed approach goes on from the final approach, which says where the first turn begins to turn.
            landing = flown if one.role == "final" else landing
        drawn = any(leg.path is not None for part in parts for leg in part.legs)
        runways = [*data.runways, *(runway for one in data.transitions for runway in one.runways)]
        return Procedure(
            native_id=data.key,
            name=data.name,
            kind=data.kind,
            source_type=data.feature,
            parts=parts,
            document=data.document,
            designator=data.designator,
            airport=self.airport(data),
            runways=self._runway_names(runways),
            rnav=data.rnav,
            description=_joined(data.instructions, " "),
            remarks=self._remarks(data),
            incomplete=_incomplete(lacks, drawn, data),
            valid_from=data.valid_from,
            valid_to=data.valid_to,
        )

    def airport(self, data: ProcedureData) -> str | None:
        """Its ICAO code."""
        given = data.airport
        if given is None:
            return None
        return self._airports.get(given.key) or _icao_code(given.title or "")

    def _runway_names(self, runways: Sequence[Fix]) -> list[str]:
        names = {runway.title or self._runways.get(runway.key) or "" for runway in runways}
        return sorted(name.removeprefix("RWY").strip() for name in names if name)

    def _remarks(self, data: ProcedureData) -> str | None:
        legs = [self._legs[key] for one in data.transitions for key in one.legs if key in self._legs]
        navigation = dict.fromkeys(word for leg in legs for word in leg.navigation)
        remarks = []
        if data.categories:
            some = sorted(set(data.categories))
            remarks.append(f"for aircraft of categor{'y' if len(some) == 1 else 'ies'} {', '.join(some)}")
        if navigation:
            # What is required first, then with which equipment: "RNAV 1, DME/DME, GNSS".
            words = sorted(navigation, key=lambda word: (not word.startswith("RN"), word))
            remarks.append(f"navigation: {', '.join(words)}")
        return _joined([*remarks, *(text.removesuffix(".") for text in data.remarks)], "; ", _LONG_REMARKS)

    # ------------------------------------------------------------ one part

    def _part(
        self, one: TransitionData, role: str, landing: list[Position], lacks: Counter[str]
    ) -> tuple[ProcedurePart | None, list[Position]]:
        """The part, and the last of what is flown in it."""
        legs = [self._legs[key] for key in one.legs if key in self._legs]
        lacks["legs"] += len(one.legs)
        lacks["not in the files"] += len(one.legs) - len(legs)
        way, found = _Way(), []
        if role == "missed" and landing and legs and legs[0].type != "IF" and legs[0].points:
            # It has no first fix: its first line begins somewhere above the runway, but its length counts from the end of
            # the final approach. A short one can lie before the runway for the most part. That one stays as it is.
            joined, gap = _connected(landing, legs[0])
            if not gap and _length(joined.points) > _length(legs[0].points) / 2:
                legs[0] = joined
        for i in range(len(legs)):
            if legs[i].type == "IF" and legs[i].points and i + 1 < len(legs) and legs[i + 1].points:
                # The way from the first fix belongs to the first leg that is flown.
                rest, _ = _connected(legs[i].points, legs[i + 1])
                whole = [*legs[i].points, *rest.points]
                legs[i], legs[i + 1] = replace(legs[i], points=[]), replace(rest, points=whole)
            if leg := self._leg(legs[i], way, lacks):
                found.append(leg)
            if i == 0 and role == "missed" and landing and way.points:
                near = curves.distance(landing[-1], way.points[-1]) < _SAME_FIX_M
                way.points = landing if near and len(way.points) == 1 else way.points
        if one.points and all(leg.path is None for leg in found):
            found = [Leg(path=_line(one.points))]
        part = ProcedurePart(found, one.name, role, self._runway_names(one.runways)) if found else None
        return part, way.points

    def _leg(self, data: LegData, way: _Way, lacks: Counter[str]) -> Leg | None:
        """The leg, and ``way`` as it is after it."""
        start, end = _ends(data, way.fix)
        hold = data.type in _HOLDS
        gap = False
        if data.points and not hold:
            data, gap = _connected(way.points, data)
        elif not data.points and data.type != "IF" and not hold:
            points = _straight(data, way, start, end)
            data = replace(data, points=points, calculated_m=_length(points))
        points = data.points
        nothing = not (points or start or end or data.speed_kt)
        if nothing and data.lower.value is None and data.upper.value is None:
            lacks["empty"] += 1
            lacks["empty and flown"] += data.type != "IF"
            way.points, way.fix = [], None
            return None
        path = _line(points)
        if path is None and data.type != "IF" and not hold:
            lacks["without a line"] += 1
        lacks["gaps"] += gap
        here = end or (start if path is None else None)
        leg = Leg(
            path=path,
            type=data.type,
            start=_name(end if hold else start or way.fix) if data.type != "IF" else None,
            end=_name(end),
            position=here.position if here else None,
            lower=data.lower,
            upper=data.upper,
            height_rule=data.height_rule,
            speed_kt=data.speed_kt,
            speed_rule=data.speed_rule,
            course=data.course if data.type != "IF" else None,
            length_m=data.length_m if data.type != "IF" else None,
            turn=data.turn,
            fly_over=here.fly_over if here else None,
            remarks=self._leg_remarks(data, here),
            calculated_m=round(data.calculated_m, 1),
            hold=self._hold(data) if hold else None,
        )
        way.fix = end
        way.points = points if len(points) > 1 else [end.position] if end and end.position else []
        return leg

    def _leg_remarks(self, data: LegData, fix: Fix | None) -> str | None:
        remarks = [codes.FIXES[fix.role]] if fix and fix.role in codes.FIXES else []
        if data.type in _HOLDS or data.holding:
            words, _ = self._holdings.get(data.holding or "", ("holding pattern", None))
            remarks.append(words)
        return _joined([*remarks, *(text.removesuffix(".") for text in data.remarks)], "; ", _LONG_REMARKS)

    def _hold(self, data: LegData) -> Hold:
        _, hold = self._holdings.get(data.holding or "", ("", Hold()))
        # The leg may say it, too, which is all there is if the holding pattern is in another file.
        minutes = hold.minutes if hold.minutes or hold.length_m or data.length_m else data.minutes
        # Its course is better: in Germany a fifth of the holding patterns have the inbound course as the outbound one.
        return replace(hold, minutes=minutes, course=hold.course if data.course is None else None)


# ---------------------------------------------------------------- fixes


def _ends_at_fix(type: str | None) -> bool:
    """The second letter of ARINC 424 says how a leg ends: F at a fix, M by hand, A at a height, D at a distance …"""
    return type is None or type.endswith("F") or type in _HOLDS


def _ends(leg: LegData, before: Fix | None) -> tuple[Fix | None, Fix | None]:
    """The fixes at the start and at the end of a leg."""
    start, end = leg.start, leg.end
    if start is None or (end is None and not _ends_at_fix(leg.type)):
        return start, end
    if leg.type and leg.type[0] == "F":
        return start, end if end and not _same(start, end) else None
    if end is None:
        # Only one fix, and the leg leads to it, unless the one before has led there already.
        repeated = before is not None and _same(start, before) and leg.type not in ("IF", *_HOLDS)
        return (start, None) if repeated else (None, start)
    if _same(start, end) or (before is not None and not _same(start, before)):
        # Twice the same place. The start point has the name on the chart.
        both = start if start.title else end
        return None, replace(both, position=both.position or start.position or end.position)
    return start, end


def _same(a: Fix, b: Fix) -> bool:
    if a.key and a.key == b.key:
        return True
    return bool(a.position and b.position and curves.distance(a.position, b.position) < _SAME_FIX_M)


def _name(fix: Fix | None) -> str | None:
    return (fix.title or ("runway" if fix.is_runway else None)) if fix else None


def _icao_code(title: str) -> str | None:
    """From what stands beside a reference to an airport: "EDDF", or "EDDF FRANKFURT"."""
    if re.fullmatch(r"[A-Z]{4}", title):
        return title
    words = re.findall(r"\b[A-Z]{4}\b", title)
    return next((word for word in words if word in _known_airports()), None)


@cache
def _known_airports() -> frozenset[str]:
    return frozenset(parquet.read_table(AIRPORTS, columns=["airport"])["airport"].to_pylist())


# ---------------------------------------------------------------- lines


def _line(points: Sequence[Position]) -> LineString | None:
    points = [*points[:1], *(new for old, new in pairwise(points) if new != old)]
    return LineString(points) if len(points) > 1 else None


def _straight(leg: LegData, way: _Way, start: Fix | None, end: Fix | None) -> list[Position]:
    """The line of a leg that has none in the file, if it can only be straight."""
    a = start.position if start and start.position else way.points[-1] if way.points else None
    b = end.position if end else None
    if a is None or b is None or curves.distance(a, b) < _TOUCH_M:
        return []
    ahead = WGS84.inv(*a, *b)[0]
    if leg.type == "CF" and (leg.course is None or abs(_turn(ahead - leg.course)) > _COURSE):
        return []
    if leg.type == "DF" and (
        leg.turn
        or (len(way.points) > 1 and abs(_turn(ahead - _bearing(way.points, last=True))) > _SMALL_TURN)
    ):
        return []
    return curves.geodesic([a, b]).points if leg.type in ("TF", "CF", "DF") else []


def _length(points: Sequence[Position]) -> float:
    return sum(curves.distance(a, b) for a, b in pairwise(points))


def _connected(before: list[Position], leg: LegData) -> tuple[LegData, bool]:
    """The leg with its line from the end of the way before it, and whether a gap is left."""
    points = leg.points
    if not before or curves.distance(before[-1], points[0]) <= _TOUCH_M:
        return leg, False
    here = before[-1]
    ahead, _, apart = WGS84.inv(*here, *points[0])
    out = _bearing(points)
    off = abs(_turn(ahead - out))
    added = curves.geodesic([here, points[0]]).points[:-1]
    straight = replace(leg, points=added + points, calculated_m=leg.calculated_m + apart)
    if off < _STRAIGHT:
        return straight, False
    if off > 180 - _STRAIGHT and curves.distance(points[0], points[1]) > apart:
        # It begins far behind the fix and leads over it.
        return replace(leg, points=[here, *points[1:]]), False
    if apart < _SAME_FIX_M:
        # Too short for a turn. Two lines side by side would even fit to a full circle.
        return straight, False
    if len(before) > 1 and (turn := _arc(before, points, leg.turn)):
        added_m = _length([*turn, points[0]])
        remarks = [*leg.remarks, "turn at its beginning calculated"]
        return replace(
            leg, points=turn + points, calculated_m=leg.calculated_m + added_m, remarks=remarks
        ), False
    if off < _ALMOST_STRAIGHT:
        return straight, False
    return leg, True


def _arc(before: Sequence[Position], after: Sequence[Position], side: str | None) -> list[Position] | None:
    """The turn between two lines, without its end, if one arc touches both. There is only one circle that could."""
    a, b = before[-1], after[0]
    came, goes = _bearing(before, last=True), _bearing(after)
    ahead, _, apart = WGS84.inv(*a, *b)
    right = (goes - came) % 360
    ways = {"right": [right], "left": [right - 360]}.get(side or "", [right, right - 360])
    fits = [angle for angle in ways if abs(_turn(ahead - came - angle / 2)) < _TANGENT]
    half = math.sin(math.radians(abs(fits[0]) / 2)) if fits else 0
    if half < 1e-3 or (radius := apart / 2 / half) > _MAX_RADIUS_M:
        return None
    to_centre = 90 if fits[0] > 0 else -90
    x, y, _ = WGS84.fwd(*a, came + to_centre, radius)
    first = came - to_centre
    return [a, *curves.arc((x, y), radius, first, first + fits[0]).points[1:-1]]


def _bearing(points: Sequence[Position], last: bool = False) -> float:
    """The direction at the beginning of a line, or at its end."""
    here, *others = points[::-1] if last else points
    ahead = max(others, key=lambda one: min(curves.distance(here, one), _SHORT_M))
    return (WGS84.inv(*here, *ahead)[0] + (180 if last else 0)) % 360


def _turn(degrees: float) -> float:
    return (degrees + 180) % 360 - 180


# ---------------------------------------------------------------- words


def _joined(texts: Sequence[str], between: str, longest: int | None = None) -> str | None:
    """Each text once, whatever the size of its letters."""
    once: dict[str, str] = {}
    for text in texts:
        once.setdefault(text.upper(), text)
    text = between.join(once.values())
    if longest and len(text) > longest:
        text = f"{text[:longest].rpartition(' ')[0]} … (cut, the file has {len(text):,} letters)"
    return text or None


def _undrawn(legs: int, elsewhere: int) -> str:
    """The publisher lists legs, but none of them is on the map."""
    if elsewhere == legs:
        its = "Its only leg is" if legs == 1 else f"All of its {legs} legs are"
        return f"{its} missing in these files. The publisher may have another file with the legs."
    its = "Its only leg cannot" if legs == 1 else f"None of its {legs} legs can"
    text = f"{its} be drawn, because the files give no line that can be read, and too little to know the way without it."
    if elsewhere:
        text += f" {elsewhere} of them {'is' if elsewhere == 1 else 'are'} missing in these files."
    return text


def _incomplete(lacks: Counter[str], drawn: bool, data: ProcedureData) -> str | None:
    if not drawn and lacks["legs"] > lacks["empty"]:
        return _undrawn(lacks["legs"], lacks["not in the files"])
    if not drawn and data.instructions:
        return "The file gives its way only in words."
    if not drawn:
        return "The file only names this procedure and does not give its way."
    parts = []
    legs = lacks["without a line"] + lacks["not in the files"] + lacks["empty and flown"]
    if legs:
        verb, them = ("is", "it") if legs == 1 else ("are", "them")
        parts.append(
            f"{legs} of its {lacks['legs']} legs {verb} not drawn, because the file gives no line for {them}."
        )
    if gaps := lacks["gaps"]:
        holes = "a gap" if gaps == 1 else f"{gaps} gaps"
        parts.append(f"Its line has {holes}, because the file leaves out the way between two legs.")
    if lacks["order"]:
        parts.append("The file does not say in which order its legs follow each other.")
    if data.only_listed:
        parts.append("The publisher says that its legs are not complete.")
    return " ".join(parts) or None
