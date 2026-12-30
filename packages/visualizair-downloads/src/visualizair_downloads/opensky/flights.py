"""Whose positions are whose: the list of flights that OpenSky has, and what is not known in it.

OpenSky does not know the beginning of some flights, or the end, and the times of two flights of an aircraft can overlap.
The positions say more. So they are given to the flights here, and only when all of them are there.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from .queries import FLIGHT_COLUMNS, MAX_AGE_S
from .tables import schema_of

if TYPE_CHECKING:
    import pyarrow as pa

#: What every position gets from its flight.
OF_FLIGHT = ("firstseen", "lastseen", "estdepartureairport", "estarrivalairport")
#: A flight whose beginning or end OpenSky does not know is not taken to be longer than this, in seconds.
LONGEST = 86_400
#: Nobody begins two flights within so many seconds, or ends two. Rows of the list that say so are the same flight.
SAME = 300
#: Seconds without a position that can be a stop at an airport.
STOP = 1200
#: The same where the list says that one flight lands and the next one begins.
SHORT_STOP = 60


@dataclass(frozen=True)
class Listed:
    """A row of the list of flights. OpenSky does not know the beginning of some flights, or the end, but one of them."""

    icao24: str
    callsign: str | None
    firstseen: int | None
    lastseen: int | None
    estdepartureairport: str | None
    estarrivalairport: str | None

    @property
    def middle(self) -> float:
        """Of the times that are known. By this, flights that overlap a little are in the right order."""
        known = [moment for moment in (self.firstseen, self.lastseen) if moment is not None]
        return sum(known) / len(known)

    def is_at(self, airport: str) -> bool:
        return airport in (self.estdepartureairport, self.estarrivalairport)


@dataclass(frozen=True)
class Flight:
    listed: Listed
    #: Both ends, also if one of them is a guess.
    first: int
    last: int
    #: The guess is a pause between the positions, because the flight beside it has none of the two times either.
    by_pause: bool = False
    #: It overlaps with another one, and nothing in the positions says where one ends and the other begins.
    by_rule: bool = False


class Heard(NamedTuple):
    moment: int
    callsign: str
    on_ground: bool


@dataclass
class OfAircraft:
    """What the files have of one aircraft, as far as it is needed to divide its flights."""

    #: All moments with a position, in order. Only if ``is_open``.
    moments: list[int] = field(default_factory=list)
    #: In the times that ``overlaps`` gives, in order.
    twice: list[Heard] = field(default_factory=list)


def flights_in(paths: Sequence[Path], airport: str) -> tuple[list[list[Listed]], int]:
    """For each aircraft of the airport all its flights in order, and the number of rows that say nothing about when or who."""
    import pyarrow.parquet as pq

    unusable = 0
    of_aircraft: dict[str, list[Listed]] = defaultdict(list)
    rows = (row for path in paths for row in pq.read_table(path).to_pylist())
    # A flight over midnight is in the lists of both days.
    for flight in dict.fromkeys(
        Listed(**row | {"icao24": (row["icao24"] or "").strip().lower()}) for row in rows
    ):
        known = [moment for moment in (flight.firstseen, flight.lastseen) if moment is not None]
        if not re.fullmatch("[0-9a-f]{6}", flight.icao24) or not known or known != sorted(known):
            unusable += flight.is_at(airport)
        else:
            of_aircraft[flight.icao24].append(flight)
    aircraft = [_each_once(rows, airport) for rows in of_aircraft.values()]
    return [own for own in aircraft if any(flight.is_at(airport) for flight in own)], unusable


def _each_once(rows: Sequence[Listed], airport: str) -> list[Listed]:
    """The flights of one aircraft in order. The list can have one twice, also once with both times and once with one."""
    found: list[Listed] = []

    def order(flight: Listed) -> tuple[bool, float, float]:
        whole = flight.firstseen is not None and flight.lastseen is not None
        return not whole, flight.firstseen or 0, flight.lastseen or 0

    for flight in sorted(rows, key=order):
        for place, other in enumerate(found):
            if _is_same(other, flight):
                found[place] = _united(other, flight, airport)
                break
        else:
            found.append(flight)
    return sorted(found, key=lambda flight: flight.middle)


def _is_same(one: Listed, other: Listed) -> bool:
    """``one`` may only lack a time if ``other`` does."""
    if other.firstseen is None:
        if one.lastseen is None or other.lastseen is None:
            return False  # one has only a beginning, the other only an end
        if one.firstseen is None:
            return abs(one.lastseen - other.lastseen) <= SAME
        # It ends within the other one. If that is near the beginning, two flights with a short stop overlap.
        return one.middle <= other.lastseen <= one.lastseen + SAME
    if other.lastseen is None:
        if one.firstseen is None:
            return False
        if one.lastseen is None:
            return abs(one.firstseen - other.firstseen) <= SAME
        return one.firstseen - SAME <= other.firstseen <= one.middle
    assert one.firstseen is not None and one.lastseen is not None
    # The days of the table overlap, and two ways of making it meet at 2026-11-09. They differ by seconds, or in the airport.
    # Two flights with a short stop between them overlap only by minutes.
    if one.firstseen == other.firstseen:
        return True
    common = min(one.lastseen, other.lastseen) - max(one.firstseen, other.firstseen)
    lengths = (one.lastseen - one.firstseen, other.lastseen - other.firstseen)
    return common > 0.8 * max(lengths) or (common > 0.5 * min(lengths) and _same_airports(one, other))


def _same_airports(one: Listed, other: Listed) -> bool:
    """One of them at least, and nothing against the other one."""
    pairs = [
        (one.estdepartureairport, other.estdepartureairport),
        (one.estarrivalairport, other.estarrivalairport),
    ]
    return any(a and a == b for a, b in pairs) and all(a == b or not a or not b for a, b in pairs)


def _united(one: Listed, other: Listed, airport: str) -> Listed:
    """All that is known of it: the earliest beginning and the latest end."""
    base, rest = (other, one) if other.is_at(airport) and not one.is_at(airport) else (one, other)
    firsts = [flight.firstseen for flight in (one, other) if flight.firstseen is not None]
    lasts = [flight.lastseen for flight in (one, other) if flight.lastseen is not None]
    return replace(
        base,
        firstseen=min(firsts, default=None),
        lastseen=max(lasts, default=None),
        callsign=base.callsign or rest.callsign,
        estdepartureairport=base.estdepartureairport or rest.estdepartureairport,
        estarrivalairport=base.estarrivalairport or rest.estarrivalairport,
    )


def limits(flights: Sequence[Listed]) -> list[tuple[int, int]]:
    """The longest time that each flight of an aircraft can have taken. ``flights`` are in order.

    Known times win. An unknown one lies behind what is known of the flight before, or in front of what is known of the next.
    """
    found = []
    for before, flight, after in zip((None, *flights[:-1]), flights, (*flights[1:], None), strict=True):
        first, last = flight.firstseen, flight.lastseen
        if first is None:
            assert last is not None
            first = last - LONGEST
            if before and before.lastseen is not None:
                # Its last position is repeated for so long.
                first = max(first, before.lastseen + MAX_AGE_S + 1)
            elif before and before.firstseen is not None:
                first = max(first, before.firstseen + 1)
        elif last is None:
            last = first + LONGEST
            if after and after.firstseen is not None:
                last = min(last, after.firstseen - 1)
            elif after and after.lastseen is not None:
                last = min(last, after.lastseen - 1)
        found.append((first, last))
    return found


def is_open(flights: Sequence[Listed]) -> bool:
    """Whether somewhere neither the end of a flight nor the beginning of the next one is known."""
    return any(one.lastseen is None and other.firstseen is None for one, other in pairwise(flights))


def overlaps(flights: Sequence[Listed]) -> list[tuple[int, int]]:
    """The times that two flights in a row have in common, both ends included."""
    return [
        (other.firstseen, min(one.lastseen, other.lastseen or one.lastseen))  # type: ignore[misc, type-var]
        for one, other in pairwise(flights)
        if _overlap(one, other)
    ]


def _overlap(one: Listed, other: Listed) -> bool:
    return None not in (one.lastseen, other.firstseen) and one.lastseen >= other.firstseen  # type: ignore[operator]


def with_all_times(flights: Sequence[Listed], heard: OfAircraft) -> list[Flight]:
    """The flights of one aircraft, in order, with a beginning and an end for each.

    What ``limits`` says is enough if one of the two times between two flights is known. If neither is, they are divided at
    the longest pause between the positions. Nobody has asked for positions outside of the chosen hours, so that time counts
    as a pause only if there is no other one in which the aircraft can have stood at an airport. If both are known and
    overlap, the positions of this time decide.
    """
    found = [Flight(flight, *times) for flight, times in zip(flights, limits(flights), strict=True)]
    for place, (one, other) in enumerate(pairwise(flights)):
        earlier, later = found[place : place + 2]
        if one.lastseen is None and other.firstseen is None:
            last, first = _longest_pause(one, other, heard.moments)
            found[place] = replace(earlier, last=min(earlier.last, last), by_pause=True)
            found[place + 1] = replace(later, first=max(later.first, first), by_pause=True)
        elif _overlap(one, other):
            begin, end = later.first, earlier.last
            there = [position for position in heard.twice if begin <= position.moment <= end]
            if not there:
                continue  # nothing to divide
            nested = earlier.first >= later.first or earlier.last >= later.last
            border = None if nested else _border(there, one.callsign, other.callsign)
            if border is None:
                found[place], found[place + 1] = replace(earlier, by_rule=True), replace(later, by_rule=True)
            else:
                found[place], found[place + 1] = (
                    replace(earlier, last=border - 1),
                    replace(later, first=border),
                )
    return found


def _longest_pause(one: Listed, other: Listed, moments: Sequence[int]) -> tuple[int, int]:
    """The last moment of ``one`` and the first of ``other``, which have no end and no beginning."""
    begin, end = one.firstseen, other.lastseen
    assert begin is not None and end is not None
    heard = [moment for moment in moments if begin < moment < end]

    def length(pause: tuple[int, int]) -> int:
        return pause[1] - pause[0]

    inside = max(pairwise(heard), key=length, default=(0, 0))
    return inside if length(inside) >= STOP else max(pairwise([begin, *heard, end]), key=length)


def _border(there: Sequence[Heard], before: str | None, after: str | None) -> int | None:
    """The first moment of the later flight, in a time that the list gives to both. None: nothing says where it is."""
    before, after = (before or "").strip(), (after or "").strip()
    named = [position for position in there if position.callsign and position.callsign in (before, after)]
    if before and after and before != after and named:
        # Where the fewest positions have the callsign of the other flight. A single wrong one does not count much.
        wrong = fewest = sum(position.callsign == before for position in named)
        border = named[0].moment
        for position, following in zip(named, [*named[1:], None], strict=True):
            wrong += 1 if position.callsign == after else -1
            if wrong < fewest:
                fewest, border = wrong, following.moment if following else position.moment + 1
        return border
    if ground := [position.moment for position in there if position.on_ground]:
        return ground[len(ground) // 2]  # one has landed, and the other one still has to roll to the runway
    last, first = max(
        pairwise(position.moment for position in there), key=lambda pause: pause[1] - pause[0], default=(0, 0)
    )
    return first if first - last >= SHORT_STOP else None


def joined(
    batches: Iterator[pa.RecordBatch], flights: Sequence[Flight], used: set[int]
) -> Iterator[pa.RecordBatch]:
    """The positions that belong to one of the flights, with what is known of it. ``used`` gets the places of these flights.

    A join in the database would give a position twice where two flights overlap in the list. Here it belongs to one of them.
    ``with_all_times`` has divided most of these flights. For the others the later one has it, which is only a rule.
    """
    import pyarrow as pa

    of_aircraft: dict[str, list[int]] = defaultdict(list)
    for index in sorted(range(len(flights)), key=lambda i: (flights[i].first, flights[i].last)):
        of_aircraft[flights[index].listed.icao24].append(index)
    starts = {address: [flights[i].first for i in own] for address, own in of_aircraft.items()}
    known_of = {
        "firstseen": [flight.first for flight in flights],
        "lastseen": [flight.last for flight in flights],
        "estdepartureairport": [flight.listed.estdepartureairport for flight in flights],
        "estarrivalairport": [flight.listed.estarrivalairport for flight in flights],
    }
    types = schema_of({name: FLIGHT_COLUMNS[name] for name in OF_FLIGHT})
    facts = pa.table(known_of, types)

    def flight_of(address: str | None, moment: int | None) -> int | None:
        if address not in of_aircraft or moment is None:
            return None
        own = of_aircraft[address]
        for place in range(bisect_right(starts[address], moment) - 1, -1, -1):
            if moment <= flights[own[place]].last:
                return own[place]
        return None

    for batch in batches:
        found = [
            flight_of(address, moment)
            for address, moment in zip(
                batch.column("icao24").to_pylist(), batch.column("time").to_pylist(), strict=True
            )
        ]
        rows = [row for row, index in enumerate(found) if index is not None]
        if not rows:
            continue
        used.update(index for index in found if index is not None)
        kept = batch.take(pa.array(rows, pa.int64()))
        known = facts.take(pa.array([found[row] for row in rows], pa.int64())).combine_chunks()
        columns = [*kept.columns, *(known.column(name).combine_chunks() for name in OF_FLIGHT)]
        yield pa.RecordBatch.from_arrays(columns, names=[*batch.schema.names, *OF_FLIGHT])
