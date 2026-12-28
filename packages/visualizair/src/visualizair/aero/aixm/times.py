"""When an airspace is active: every field of the timesheets, and the codes and texts beside them."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..model import Activation, Period
from . import codes
from .notes import read_notes
from .xml import Node

_DATE = re.compile(r"(\d{2})-(\d{2})(?:-(\d{4}))?")
_ALWAYS = Period()


def read(activations: Sequence[Node], notes: list[str]) -> list[Activation]:
    """``notes`` are those of the airspace about its activation."""
    found = []
    for node in activations:
        one = Activation(codes.STATUS.get(node.text("status") or ""))
        sheets = [sheet for given in node.all("timeInterval") for sheet in given.all("Timesheet")]
        one.periods = [_period(sheet) for sheet in sheets]
        one.note = "; ".join(read_notes(node).rest()) or None
        found.append(one)
    if notes:
        _add_notes(found, notes)
    for one in found:
        if one.periods and all(period == _ALWAYS for period in one.periods):
            one.periods = []
            one.condition = one.condition or "h24"
    return [one for one in found if one.condition or one.periods or one.note]


def _add_notes(found: list[Activation], notes: list[str]) -> None:
    """Codes such as H24 become a condition. If there are times too, they count, and the code stays as a note."""
    if not found:
        found.append(Activation())
    first = found[0]
    limited = any(period != _ALWAYS for one in found for period in one.periods)
    texts = [first.note] if first.note else []
    for note in dict.fromkeys(notes):
        meaning = codes.ACTIVATION_CODES.get(note)
        if meaning is None:
            texts.append(note)
        elif meaning == "h24" and limited:
            texts.append("the file also says H24")
        elif meaning in ("h24", "notam"):
            if first.condition and first.condition != meaning:
                found.append(Activation(meaning))
            else:
                first.condition = meaning
        elif meaning:
            texts.append(meaning)
        elif not any(one.periods for one in found):
            texts.append("by a timetable that is not in the file")
    first.note = "; ".join(texts) or None


def _period(sheet: Node) -> Period:
    period = Period()
    day, last = sheet.text("day"), sheet.text("dayTil")
    period.day = None if day == "ANY" and last in (None, "ANY") else day
    period.day_til = None if period.day is None or last == day else last
    period.from_date, period.to_date = _date(sheet.text("startDate")), _date(sheet.text("endDate"))
    if (period.from_date, period.to_date) == ("01-01", "12-31"):
        period.from_date = period.to_date = None
    period.start, period.end = sheet.text("startTime"), sheet.text("endTime")
    if period.start == "00:00" and period.end in ("00:00", "24:00"):
        period.start = period.end = None
    notes = [text for name in ("start", "end") if (text := _event(sheet, period, name))]
    period.summer_time = sheet.text("daylightSavingAdjust") == "YES" and bool(period.start or period.end)
    reference = sheet.text("timeReference")
    if period.start or period.end:
        period.zone = reference
    period.excluded = sheet.text("excluded") == "YES"
    period.note = "; ".join([*notes, *read_notes(sheet).rest()]) or None
    return period


def _event(sheet: Node, period: Period, side: str) -> str | None:
    """Sunrise or sunset. Returns what has to be said in words."""
    event, minutes = sheet.text(f"{side}Event"), sheet.one(f"{side}TimeRelativeEvent")
    which = sheet.text(f"{side}EventInterpretation")
    if event is None:
        return None
    if event == "OTHER":
        return f"{side} also depends on an event that the file does not name"
    setattr(period, f"{side}_event", event)
    setattr(period, f"{side}_which", which)
    if minutes is None:
        return None
    unit = minutes.attribute("uom") or "MIN"
    factor = {"MIN": 1, "HR": 60, "H": 60}.get(unit)
    try:
        offset = round(float(minutes.value or "") * factor) if factor else None
    except ValueError:
        offset = None
    if offset is None:
        return f"{side} {minutes.value} {unit} from {event}"
    setattr(period, f"{side}_offset", offset or None)
    return None


def _date(text: str | None) -> str | None:
    """ "27-03" is the 27th of March of every year. SDLST and EDLST stay."""
    found = _DATE.fullmatch(text or "")
    if not found:
        return text
    day, month, year = found.groups()
    return f"{year}-{month}-{day}" if year else f"{month}-{day}"
