"""Times of activation as one text for people. The parts themselves are stored too, see ``store.PERIOD``."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import replace

from .model import CONDITIONS, DAYS, SPECIAL_DAYS, Activation, Period

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_SEASONS = {"SDLST": "start of summer time", "EDLST": "end of summer time"}
_EVENTS = {"SR": "sunrise", "SS": "sunset"}
_WHICH = {"EARLIEST": "earlier", "LATEST": "later"}
_DATE = re.compile(r"(?:(\d{4})-)?(\d{2})-(\d{2})")
_TIME = re.compile(r"([01]\d|2[0-4]):[0-5]\d")


def describe(activations: Iterable[Activation]) -> str | None:
    """ "Mon to Sat, 04:45 to 23:00 UTC, 27 Mar to 29 Oct; by NOTAM". None if there is nothing to say."""
    parts = [part for activation in activations for part in _parts(activation)]
    first: dict[str, str] = {}
    for part in parts:  # free text often repeats a condition: "on request" and "On request"
        first.setdefault(part.casefold(), part)
    return "; ".join(first.values()) or None


def _parts(activation: Activation) -> list[str]:
    parts = []
    if activation.condition:
        parts.append(CONDITIONS.get(activation.condition, activation.condition))
    periods = list(_joined(activation.periods))
    parts += [_period(period) for period in periods if not period.excluded]
    parts += [f"not {_period(period)}" for period in periods if period.excluded]
    if activation.note:
        parts.append(" ".join(activation.note.split()))
    return parts


def _joined(periods: Iterable[Period]) -> Iterator[Period]:
    """ "Mon to Thu" for four days one after the other that are the same otherwise."""
    last: Period | None = None
    for period in periods:
        if last and _follows(period, last):
            last = replace(last, day_til=period.day)
            continue
        if last:
            yield last
        last = period
    if last:
        yield last


def _follows(period: Period, last: Period) -> bool:
    if period.day not in DAYS or last.day not in DAYS or period.day_til not in (None, period.day):
        return False
    before = last.day_til or last.day
    next_day = before in DAYS[:-1] and DAYS[DAYS.index(before) + 1] == period.day
    return next_day and replace(period, day=last.day, day_til=last.day_til) == last


def _period(period: Period) -> str:
    dates, hours = _dates(period), _hours(period)
    days = _days(period)
    if days == "every day" and (dates or hours != "all day"):
        days = ""
    if hours == "all day" and (days or dates):
        hours = "" if days != "every day" else hours
    return ", ".join(part for part in (days, hours, dates, period.note) if part)


def _days(period: Period) -> str:
    if period.day_til and period.day_til != period.day:
        return f"{_day(period.day or 'MON')} to {_day(period.day_til)}"
    return _day(period.day or "ANY")


def _day(code: str) -> str:
    return code.capitalize() if code in DAYS else SPECIAL_DAYS.get(code, code)


def _dates(period: Period) -> str:
    if period.from_date and period.to_date:
        return (
            _date(period.from_date)
            if period.from_date == period.to_date
            else f"{_date(period.from_date)} to {_date(period.to_date)}"
        )
    if period.from_date:
        return f"from {_date(period.from_date)}"
    return f"until {_date(period.to_date)}" if period.to_date else ""


def _date(value: str) -> str:
    found = _DATE.fullmatch(value)
    if not found or not 1 <= int(found[2]) <= 12:
        return _SEASONS.get(value, value)
    text = f"{int(found[3])} {_MONTHS[int(found[2]) - 1]}"
    return f"{text} {found[1]}" if found[1] else text


def _hours(period: Period) -> str:
    begin = _moment(period.start, period.start_event, period.start_offset, period.start_which)
    end = _moment(period.end, period.end_event, period.end_offset, period.end_which)
    if not begin and not end:
        return "all day"
    if begin == "00:00" and end in ("00:00", "24:00", "23:59"):
        return "all day"
    if begin and end:
        text = f"{begin} to {end}"
    else:
        text = f"from {begin}" if begin else f"until {end}"
    if period.start or period.end:
        text += f" {_zone(period)}"
    return text


def _zone(period: Period) -> str:
    if period.zone is None:
        return "(time zone not stated)"
    zone = "local time" if period.zone == "local" else period.zone
    return f"{zone} (one hour earlier in summer)" if period.summer_time else zone


def _moment(time: str | None, event: str | None, offset: int | None, which: str | None) -> str:
    """ "06:00", "30 min before sunrise", or "06:00 or sunrise, whichever is later"."""
    if not event:
        return time or ""
    name = _EVENTS.get(event, event)
    if offset:
        name = f"{abs(offset)} min {'before' if offset < 0 else 'after'} {name}"
    if not time:
        return name
    chosen = _WHICH.get(which or "")
    return f"{time} or {name}" + (f", whichever is {chosen}," if chosen else "")


def problems(activations: Iterable[Activation]) -> list[tuple[str, str]]:
    """Code and explanation for what the text can only repeat as it stands."""
    found = []
    for activation in activations:
        if activation.condition and activation.condition not in CONDITIONS:
            found.append(("unknown_activation", f'condition "{activation.condition}"'))
        for period in activation.periods:
            odd = [
                *(day for day in (period.day, period.day_til) if day and day not in (*DAYS, *SPECIAL_DAYS)),
                *(time for time in (period.start, period.end) if time and not _TIME.fullmatch(time)),
                *(
                    event
                    for event in (period.start_event, period.end_event)
                    if event and event not in _EVENTS
                ),
                *(
                    date
                    for date in (period.from_date, period.to_date)
                    if date and not _DATE.fullmatch(date) and date not in _SEASONS
                ),
            ]
            if odd:
                found.append(("unknown_time", f"{', '.join(odd)} in the times is repeated as it stands"))
    return found
