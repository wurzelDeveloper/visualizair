"""Hours and weekdays that count again and again: ``vz.Recurring(days="Mon-Fri", start="06:00", end="09:00")``.

Whether a moment belongs to it is decided by what the clock of the zone shows then. So in the night of October in which an
hour occurs twice, both of them are "02:00 to 03:00", and in the night of March there is none. The page has the same rules
(``RecurringTime`` in web/sdk/src/types.ts); both are tested with ``tests/recurring_cases.json``.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any
from zoneinfo import ZoneInfo, available_timezones

from ..style.colors import suggest
from .errors import ParameterError

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_S = 86_400
#: 1 January 1970 was a Thursday.
_FIRST_WEEKDAY = 3
_FULL_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
#: Files of the zone database that are no zones: seconds are counted differently, or the name says nothing elsewhere.
_NO_ZONES = ("right/", "posix/", "localtime", "Factory")


@dataclass(frozen=True)
class Recurring:
    """Weekdays and hours of the day.

    ``days``: "Mon-Fri", "Sat,Sun", a list of such names or of numbers from 0 (Monday) to 6; None is every day. It is the
    day on which the span begins: "Fri", 22:00 to 06:00 goes into Saturday morning.
    ``start``, ``end``: such as "06:00", or seconds since midnight. ``start`` belongs to the span, ``end`` does not. With
    ``start`` after ``end`` it goes over midnight; the same time for both means 24 hours. Without them it is the whole day.
    ``zone``: whose clock and calendar count, "UTC" or a name such as "Europe/Berlin", with its summer time.
    """

    days: tuple[int, ...] | None = None
    start: int | None = None
    end: int | None = None
    zone: str = "UTC"

    def __post_init__(self) -> None:
        set_ = object.__setattr__
        set_(self, "days", _days(self.days))
        set_(self, "start", _clock(self.start, "start", DAY_S - 1))
        set_(self, "end", _clock(self.end, "end", DAY_S))
        _check_zone(self.zone)

    @classmethod
    def from_page(cls, given: Mapping[str, Any]) -> Recurring:
        """From ``RecurringTime`` in web/sdk/src/types.ts."""
        return cls(given.get("days"), given.get("from"), given.get("to"), given.get("zone", "UTC"))

    def answer(self) -> dict[str, Any]:
        """``RecurringTime`` in web/sdk/src/types.ts."""
        days = None if self.days is None else list(self.days)
        return {"days": days, "from": self.start, "to": self.end, "zone": self.zone}

    def __str__(self) -> str:
        """``Mon to Fri, 06:00 to 09:00 Europe/Berlin``"""
        days = "Every day" if self.days is None else _day_names(self.days)
        if self.start is None and self.end is None:
            return f"{days}, all day {self.zone}"
        return f"{days}, {_clock_text(self.start or 0)} to {_clock_text(self._end)} {self.zone}"

    @property
    def _end(self) -> int:
        return DAY_S if self.end is None else self.end

    @property
    def _length(self) -> int:
        """In seconds of the clock."""
        return (self._end - (self.start or 0)) % DAY_S or DAY_S

    def periods(self, first: float, last: float) -> list[tuple[int, int]]:
        """The spans that touch the time from ``first`` to ``last``, as (start, end) in seconds since 1970, in order.

        The end does not belong to a span. Spans that follow each other without a break are one. They are not cut at
        ``first`` and ``last``, which both belong to the time.
        """
        parts: list[tuple[int, int, int]] = []
        # An hour that is skipped or repeated moves a span by at most a day, and a span is not longer than one.
        for begin, until, offset in _offsets(self.zone, first - 3 * DAY_S, last + 3 * DAY_S):
            shift = offset - (self.start or 0)
            for day in range((begin + shift) // DAY_S, (until + shift) // DAY_S + 1):
                if self.days is not None and (day + _FIRST_WEEKDAY) % 7 not in self.days:
                    continue
                midnight = day * DAY_S - shift
                start, end = max(begin, midnight), min(until, midnight + self._length)
                if start < end:
                    parts.append((start, end, day))
        spans = _joined(parts, lambda one, other: one == other)  # cut only where the clock was changed
        touching = [span for span in spans if span[0] <= last and span[1] > first]
        return [(start, end) for start, end, _ in _joined(touching, lambda one, other: True)]

    def condition(self, moment: str, first: float, last: float) -> str:
        """The same as an SQL condition for a TIMESTAMPTZ, which is right from ``first`` to ``last``.

        It calculates what the clock shows, so it costs the same for a day and for a year.
        """
        micros = f"epoch_us({moment})"
        *before, (_, _, offset) = _offsets(self.zone, first - DAY_S, last + DAY_S)
        shift = str((offset - (self.start or 0)) * 1_000_000)
        if before:
            cases = " ".join(
                f"WHEN {micros} < {until * 1_000_000} THEN {(o - (self.start or 0)) * 1_000_000}"
                for _, until, o in before
            )
            shift = f"CASE {cases} ELSE {shift} END"
        clock, day = f"({micros} + {shift})", DAY_S * 1_000_000
        conditions = []
        if self._length < DAY_S:
            conditions.append(f"{clock} % {day} < {self._length * 1_000_000}")
        if self.days is not None:
            days = ", ".join(map(str, self.days))
            conditions.append(f"({clock} // {day} + {_FIRST_WEEKDAY}) % 7 IN ({days})")
        return f"({' AND '.join(conditions) or 'true'})"


def clock_at(seconds: float, zone: dt.tzinfo = dt.UTC) -> dt.datetime:
    """Seconds since 1970 as a date. ``fromtimestamp`` refuses those before 1970 on Windows."""
    return (dt.datetime(1970, 1, 1, tzinfo=dt.UTC) + dt.timedelta(seconds=seconds)).astimezone(zone)


def _joined(spans: list[tuple[int, int, int]], may: Callable[[int, int], bool]) -> list[tuple[int, int, int]]:
    """Spans of which one ends where the next begins as one, if ``may`` says so for their days."""
    joined: list[tuple[int, int, int]] = []
    for start, end, day in spans:
        if joined and joined[-1][1] == start and may(joined[-1][2], day):
            start = joined.pop()[0]
        joined.append((start, end, day))
    return joined


def _offsets(zone: str, first: float, last: float) -> list[tuple[int, int, int]]:
    """How far the clock is ahead of UTC, as (from, until, seconds) without a break from ``first`` to ``last``."""
    clock = ZoneInfo(zone)

    def offset(moment: int) -> int:
        return round(clock_at(moment, clock).utcoffset().total_seconds())

    begin, last = int(first), int(last) + 1
    found, now, current = [], begin, offset(begin)
    while now < last:
        ahead = min(now + DAY_S, last)
        if offset(ahead) != current:
            before, after = now, ahead  # the change is after the one and not after the other
            while after - before > 1:
                middle = (before + after) // 2
                before, after = (middle, after) if offset(middle) == current else (before, middle)
            found.append((begin, after, current))
            begin, ahead, current = after, after, offset(after)
        now = ahead
    if begin < last:
        found.append((begin, last, current))
    return found


def _days(given: Any) -> tuple[int, ...] | None:
    if given is None:
        return None
    parts = re.split(r"[,\s]+", given.strip()) if isinstance(given, str) else given
    if not isinstance(parts, Iterable):
        parts = [parts]
    days: set[int] = set()
    for part in parts:
        if isinstance(part, str):
            first, _, last = part.partition("-")
            begin, end = _day(first), _day(last or first)
            days.update((begin + i) % 7 for i in range((end - begin) % 7 + 1))
        else:
            days.add(_day(part))
    if not days:
        raise ParameterError("days needs at least one day, such as Mon-Fri. Leave it out for every day")
    return tuple(sorted(days)) if len(days) < 7 else None


def _day(given: Any) -> int:
    if isinstance(given, str):
        name = given.strip().capitalize()
        if name[:3] in DAYS and _FULL_NAMES[DAYS.index(name[:3])].startswith(name):
            return DAYS.index(name[:3])
    elif isinstance(given, int) and not isinstance(given, bool) and 0 <= given <= 6:
        return given
    raise ParameterError(
        f"{given!r} is not a day of the week. Use {', '.join(DAYS)}, such as Mon-Fri or Sat,Sun, or 0 (Monday) to 6"
    )


def _day_names(days: tuple[int, ...]) -> str:
    """``Mon to Fri``, ``Sat, Sun``, ``Fri to Mon``"""
    # Begin after a day that is left out, so that Friday to Monday is one stretch.
    start = next(day for day in days if (day - 1) % 7 not in days)
    stretches: list[list[int]] = []
    for day in sorted(days, key=lambda day: (day - start) % 7):
        if stretches and (stretches[-1][-1] + 1) % 7 == day:
            stretches[-1].append(day)
        else:
            stretches.append([day])
    return ", ".join(
        f"{DAYS[s[0]]} to {DAYS[s[-1]]}" if len(s) > 2 else ", ".join(DAYS[day] for day in s)
        for s in stretches
    )


def _clock(given: Any, name: str, largest: int) -> int | None:
    """Seconds since midnight."""
    if given is None:
        return None
    seconds = None
    if isinstance(given, dt.time) and given.tzinfo is None:
        seconds = given.hour * 3600 + given.minute * 60 + given.second
    elif isinstance(given, str) and (found := _CLOCK.fullmatch(given.strip())):
        hours, minutes, rest = (int(part or 0) for part in found.groups())
        seconds = hours * 3600 + minutes * 60 + rest if minutes < 60 and rest < 60 else None
    elif isinstance(given, (int, float)) and not isinstance(given, bool) and given == given // 1:
        seconds = int(given)
    if seconds is None or not 0 <= seconds <= largest:
        raise ParameterError(
            f"{name} needs a time of the day from 00:00 to {_clock_text(largest)}, such as 06:00, not {given!r}"
        )
    return seconds


def _clock_text(seconds: int) -> str:
    text = f"{seconds // 3600:02}:{seconds // 60 % 60:02}"
    return text if seconds % 60 == 0 else f"{text}:{seconds % 60:02}"


def _check_zone(zone: Any) -> None:
    if isinstance(zone, str) and not zone.startswith(_NO_ZONES) and zone in _zones():
        return
    if not _zones():
        raise ParameterError("This computer has no list of time zones. Install it with: pip install tzdata")
    near = suggest(str(zone), sorted(_zones()))
    raise ParameterError(f'"{zone}" is not a time zone. Use UTC or a name such as Europe/Berlin{near}')


@cache
def _zones() -> set[str]:
    return available_timezones()
