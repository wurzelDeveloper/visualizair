"""Heights: metres that can be compared, how far to trust them, and a text for people."""

from __future__ import annotations

import math

from ..model import FT
from .model import Basis, Limit

#: Metres in one unit.
_METRES = {"FT": FT, "M": 1.0, "FL": 100 * FT}
_REFERENCES = {"SFC": "AGL", "MSL": "MSL", "STD": "STD", "W84": "above the WGS84 ellipsoid"}
_BASIS: dict[str | None, Basis] = {
    "SFC": "above_ground",
    "MSL": "msl",
    "STD": "pressure",
    "W84": "ellipsoid",
}


def metres(limit: Limit) -> float | None:
    """The height in metres, without any correction for pressure or ground. None if unlimited or not known."""
    if limit.unlimited or limit.value is None or limit.unit not in _METRES:
        return None
    return round(limit.value * _METRES[limit.unit], 4)


def basis(limit: Limit) -> Basis:
    """How far ``metres`` can be compared with the pressure altitude of an aircraft."""
    if limit.unlimited:
        return "unlimited"
    if metres(limit) is None:
        return "missing"
    if limit.unit == "FL":
        return "pressure"
    if limit.value == 0 and limit.ref in ("SFC", None):
        return "surface"
    return _BASIS.get(limit.ref, "assumed_msl")


def text(limit: Limit) -> str:
    """ "FL 245", "2500 ft AGL", "GND", "unlimited", "not published"."""
    return f"{_height(limit)}, {limit.note}" if limit.note else _height(limit)


def _height(limit: Limit) -> str:
    if limit.unlimited:
        return "unlimited"
    if limit.value is None:
        return "not published"
    if basis(limit) == "surface":
        return "GND"
    number = f"{limit.value:.10g}"
    if limit.unit == "FL":
        return f"FL {number}"
    if limit.unit not in _METRES:
        return f"{number} {limit.unit or ''}".strip() + " (unit not known)"
    unit = limit.unit.lower()
    if limit.ref is None:
        return f"{number} {unit} (reference not published)"
    return f"{number} {unit} {_REFERENCES.get(limit.ref, limit.ref)}"


def with_rule(lower: str | None, upper: str | None, rule: str | None) -> str | None:
    """The heights of a leg of a procedure in words, from their texts: "at or above 5000 ft MSL". None if there are none."""
    if lower and upper and lower != upper:
        return f"between {lower} and {upper}" if rule == "between" else f"{lower} to {upper}"
    only = lower or upper
    if rule == "between":
        rule = "at" if lower and upper else "at_or_above" if lower else "at_or_below"
    return f"{rule.replace('_', ' ')} {only}" if only and rule else only


def problems(limit: Limit) -> list[tuple[str, str]]:
    """Code and explanation for everything about a limit that is odd. The limit is made safe to calculate with."""
    found = []
    if limit.value is not None:
        try:
            limit.value = float(limit.value)
        except (TypeError, ValueError, OverflowError):
            limit.value = math.nan
        if not math.isfinite(limit.value):
            limit.value = None
            found.append(("unreadable_limit", "a height is not a number and counts as not published"))
    if limit.value is None:
        return found
    if limit.unit not in _METRES and not limit.unlimited:
        found.append(("unknown_unit", f"{text(limit)}: it counts as not published in filters"))
    elif limit.ref is not None and limit.ref not in _REFERENCES:
        found.append(("unknown_reference", f"{text(limit)}: compared as if it were above sea level"))
    elif limit.unit == "FL" and limit.ref not in ("STD", None):
        found.append(
            ("unusual_reference", f"{text(limit)} is given with {limit.ref}; it is taken as a flight level")
        )
    elif limit.ref is None and basis(limit) == "assumed_msl":
        found.append(("reference_not_published", f"{text(limit)}: compared as if it were above sea level"))
    return found
