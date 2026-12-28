"""Which parts of larger airspaces need not be drawn, because what they show is already there."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import shapely
from shapely.geometry.base import BaseGeometry

#: This share of a part may stick out: neighbours are often drawn with borders that differ by some metres.
_TOLERANCE = 0.005
_FAMILY = {"msl": "msl", "assumed_msl": "msl", "pressure": "pressure", "above_ground": "ground"}


@dataclass(frozen=True)
class Level:
    metres: float | None
    basis: str
    text: str


@dataclass(frozen=True)
class Body:
    """A volume, as far as this question needs it."""

    shape: BaseGeometry
    lower: Level
    upper: Level
    icao_class: str | None


@dataclass
class Candidate:
    uid: str
    kind: str
    group: str
    bodies: Sequence[Body]
    parts_of: Sequence[str] = field(default_factory=list)


def covered(airspaces: Sequence[Candidate]) -> dict[str, str]:
    """uid of a part -> uid of the visible airspace that covers it completely in area, height and class.

    Only for what the source calls a part: that a danger area lies inside a control zone does not make it superfluous. The
    larger one must be of the same kind, because a filter that shows the part would otherwise show neither.
    """
    known = {airspace.uid: airspace for airspace in airspaces}
    found: dict[str, str] = {}

    def visible(uid: str) -> str:
        """What covers a part may be covered itself. The one that is shown in the end counts."""
        while uid in found:
            uid = found[uid]
        return uid

    for part in airspaces:
        for whole in _wholes(part, known):
            same_kind = whole.kind == part.kind and whole.group == part.group
            # Two equal ones that name each other as the whole must not both disappear.
            if same_kind and visible(whole.uid) != part.uid and _covers(whole.bodies, part.bodies):
                found[part.uid] = whole.uid
                break
    return {uid: visible(uid) for uid in found}


def _wholes(part: Candidate, known: Mapping[str, Candidate]) -> list[Candidate]:
    """What it is a part of, directly or over several steps, the nearest first. A circle in the data ends the search."""
    order, seen = list(part.parts_of), {part.uid}
    wholes = []
    while order:
        uid = order.pop(0)
        if uid in seen or uid not in known:
            continue
        seen.add(uid)
        wholes.append(known[uid])
        order += known[uid].parts_of
    return wholes


def _covers(whole: Sequence[Body], part: Sequence[Body]) -> bool:
    return bool(part) and all(_covers_one(whole, body) for body in part)


def _covers_one(whole: Sequence[Body], body: Body) -> bool:
    same_class = [other for other in whole if other.icao_class == body.icao_class]
    full_height = [
        other for other in same_class if _below(other.lower, body.lower) and _above(other.upper, body.upper)
    ]
    if full_height and _covers_area(full_height, body.shape):
        return True
    # Several volumes of the larger airspace can lie on top of each other: each layer must be covered.
    lower, upper = _family(body.lower), _family(body.upper)
    if lower is None or lower != upper:
        return False
    stack = [other for other in same_class if _family(other.lower) == lower == _family(other.upper)]
    edges = {level.metres for other in stack for level in (other.lower, other.upper)}
    bottom, top = body.lower.metres, body.upper.metres
    steps = sorted({bottom, top, *(edge for edge in edges if bottom < edge < top)})
    return all(
        _covers_area([o for o in stack if o.lower.metres <= low and o.upper.metres >= high], body.shape)
        for low, high in zip(steps, steps[1:], strict=False)
    )


def _family(level: Level) -> str | None:
    """Heights can only be compared if they are measured from the same thing."""
    return _FAMILY.get(level.basis)


def _below(level: Level, other: Level) -> bool:
    if level.basis == "surface" or (level.basis, level.text) == (other.basis, other.text):
        return True
    family = _family(level)
    return family is not None and family == _family(other) and level.metres <= other.metres


def _above(level: Level, other: Level) -> bool:
    if level.basis == "unlimited" or (level.basis, level.text) == (other.basis, other.text):
        return True
    family = _family(level)
    return family is not None and family == _family(other) and level.metres >= other.metres


def _covers_area(bodies: Sequence[Body], shape: BaseGeometry) -> bool:
    if not bodies:
        return False
    if any(body.shape.equals(shape) for body in bodies):
        return True
    return (
        shape.difference(shapely.union_all([body.shape for body in bodies])).area <= _TOLERANCE * shape.area
    )
