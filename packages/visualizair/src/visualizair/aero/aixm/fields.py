"""Single values of AIXM as plain Python: numbers, moments, heights, distances and speeds."""

from __future__ import annotations

import datetime as dt
import math

from ..model import Limit
from . import codes
from .xml import Node


def whole_number(text: str | None) -> int:
    return int(text) if text and text.isdecimal() else 0


def number(text: str | None) -> float:
    """Not a number if there is none."""
    try:
        return float(text or "nan")
    except ValueError:
        return math.nan


def moment(text: str | None) -> dt.datetime | None:
    try:
        found = dt.datetime.fromisoformat(text) if text else None
    except ValueError:
        return None
    return found.replace(tzinfo=dt.UTC) if found and found.tzinfo is None else found


def validity(state: Node) -> tuple[dt.datetime | None, dt.datetime | None]:
    period = state.one("validTime", "TimePeriod")
    if period is None:
        return moment(state.text("validTime", "TimeInstant", "timePosition")), None
    return moment(period.text("beginPosition")), moment(period.text("endPosition"))


def limit(node: Node, side: str, notes: list[str], ending: str = "") -> Limit:
    """A limit as published. ``ending``: legs of procedures have a "lowerLimitAltitude" instead of a "lowerLimit"."""
    text = node.text(f"{side}Limit{ending}")
    unit = node.one(f"{side}Limit{ending}").attribute("uom") if text else None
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


def measure(node: Node | None, units: dict[str, float]) -> float | None:
    """A number with a unit, times what the table says for the unit. None if there is none or the unit is not known."""
    if node is None:
        return None
    value = number(node.value) * units.get(node.attribute("uom") or "", math.nan)
    return value if math.isfinite(value) else None
