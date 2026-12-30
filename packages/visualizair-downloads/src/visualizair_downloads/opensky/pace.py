"""How much of a day one query asks for. Nothing in here knows a server or reads a clock.

OpenSky ends a query after some minutes. Many small ones are no better, because each of them reads an hour of the table at
least: the table is divided into hours, and nobody says whether a shorter time inside one of them reads less. So a small area
begins with a whole day and a large one with minutes, and what the queries really take decides about the next ones.

    pace = Pace(first_seconds(square_degrees))
    piece = pace.next(moment, end)
    pace.took(piece, seconds=40, read=2_000_000_000)      # or, if it was ended: pace.ended(piece, rows, seconds, by_limit)
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

MINUTE, HOUR, QUARTER, DAY = 60, 3600, 21_600, 86_400
#: No query asks for more. A day of a small area is known to work.
LARGEST = DAY
#: What a query should take.
AIM_S = 60.0
#: Up to here a piece stays as it is. Fewer queries are better than faster ones, and OpenSky's limit is far away.
SLOW_S = 120.0
#: The same for pieces of more than an hour, of which there can be many, and for those that read no less if they are shorter.
#: There are as few of them as possible. The limit is still far enough away for a day with half as much traffic again.
LONG_S = 150.0
#: If shorter pieces read no less, there are none shorter than this, or the same hour would be read more than twelve times.
LEAST_S = 300
#: What one query may read is 100 GB. The next hours can have more traffic than those before.
MOST_BYTES = 70e9
#: The server's guess of what it reads is made without knowing how well the table is packed. Only a guess far above the limit
#: says something.
MOST_GUESSED = 500e9
#: So often in a row a query may be ended before the download stops, and a smaller one is tried each time.
MOST_ENDED = 3
#: After so many queries in a row that say that a larger one would have worked, it is tried once more.
QUICK_ENOUGH = 3
#: The first query, by the square degrees that it asks for. A day of 25 nautical miles around an airport, which is 1.2 square
#: degrees, is known to work. A day of Germany, which has 80, is not.
FIRST = ((4.0, DAY), (12.0, QUARTER), (30.0, HOUR), (60.0, 1800), (400.0, 600), (math.inf, 300))


def first_seconds(square_degrees: float) -> int:
    return next(seconds for most, seconds in FIRST if square_degrees <= most)


@dataclass(frozen=True)
class Piece:
    """What one query asks for, in seconds since 1970, without the end. It is never in two UTC days."""

    begin: int
    end: int

    @property
    def seconds(self) -> int:
        return self.end - self.begin


@dataclass(frozen=True)
class _Taken:
    piece: Piece
    seconds: float
    read: int


class Pace:
    def __init__(self, first: float):
        #: Seconds of the next piece, if nothing cuts it.
        self.size = float(min(first, LARGEST))
        #: No piece is longer. It goes down when a query was too much, and up again if that seems to be over.
        self.most = float(LARGEST)
        #: The shortest length that was too much once, and the shortest that was after that one. As long as the second one no
        #: query is ever tried again.
        self._once = self._twice = math.inf
        #: Queries in a row after which a larger one seems possible.
        self._quick = 0
        #: That was ended for a reason that has nothing to do with it, as it seems. It is asked for in halves, and after that all
        #: goes on as before. The next time at this length it counts.
        self._halved: Piece | None = None
        self._by_chance = math.inf
        #: Whether a shorter time inside an hour makes OpenSky read less. None: not known yet.
        self.reads_less: bool | None = None
        #: The time that a query takes whatever its length, if ``reads_less`` is False.
        self.fixed = 0.0
        #: Queries that were ended since the last one that was not.
        self.ended_in_a_row = 0
        #: Those of them that were too much.
        self.too_much_in_a_row = 0
        self._last: _Taken | None = None

    # --- Between two starts of a download ---------------------------------------------------------------------------

    def to_keep(self) -> dict[str, Any]:
        return {"size": self.size, "most": self.most, "reads_less": self.reads_less, "fixed": self.fixed}

    def go_on_with(self, kept: Any) -> None:
        """What an earlier try has learned, so that it does not send a query again that was ended. Nonsense is passed over.

        If only useless pieces were left in the end, there is a try all the same. The user has started the download again,
        and OpenSky can be less busy now."""
        if not isinstance(kept, Mapping):
            return
        numbers = [kept.get(name) for name in ("size", "most", "fixed")]
        if not all(type(number) in (int, float) and math.isfinite(number) for number in numbers):
            return
        size, most, fixed = numbers
        if (
            MINUTE <= size <= most <= LARGEST
            and 0 <= fixed <= HOUR
            and kept.get("reads_less") in (None, True, False)
        ):
            self.size, self.most, self.fixed, self.reads_less = size, most, fixed, kept.get("reads_less")
            if not self.is_worth_it:
                self.size = self.most = float(LEAST_S)

    # --- The next piece ---------------------------------------------------------------------------------------------

    def next(self, moment: int, end: int) -> Piece:
        """From ``moment`` on. Pieces of more than an hour meet at full hours, shorter ones stay inside of one. What is left of
        a day or an hour is divided evenly, so that no sliver remains."""
        hour, day = moment - moment % HOUR, moment - moment % DAY
        end, size = min(end, day + DAY), self.size
        if self._halved and self._halved.begin <= moment < self._halved.end:
            half = self._halved.seconds / 2
            size = min(size, math.ceil(half / HOUR) * HOUR if self._halved.seconds > HOUR else half)
        if size >= HOUR:
            hours = math.ceil((end - hour) / HOUR)
            pieces = math.ceil(hours / int(size // HOUR))
            return Piece(moment, min(hour + math.ceil(hours / pieces) * HOUR, end))
        end = min(end, hour + HOUR)
        left = end - moment
        pieces = math.ceil(left / size)
        if pieces == 1:
            return Piece(moment, end)
        return Piece(moment, moment + max(int(left / pieces // MINUTE) * MINUTE, MINUTE))

    def guessed(self, piece: Piece, read: float) -> None:
        """What the server expects to read for this piece. It only ever makes the first one smaller."""
        if read > MOST_GUESSED:
            self.size = min(self.size, max(piece.seconds * MOST_GUESSED / read, HOUR))

    # --- What it took -----------------------------------------------------------------------------------------------

    def took(self, piece: Piece, seconds: float, read: int) -> None:
        """The query for ``piece`` has worked. ``seconds`` without the wait for its turn. ``read`` in bytes, 0: not known."""
        self.ended_in_a_row = self.too_much_in_a_row = 0
        length, seconds = piece.seconds, max(seconds, 0.1)
        if length >= self._by_chance:
            self._by_chance = math.inf
        self._learn(_Taken(piece, seconds, read))
        is_larger = self._allows_more(length, seconds, read)
        if length < HOUR < self.size:
            # What is left before midnight, or a half of what was ended. Unless it was slow it says nothing about long ones.
            size = self.size if seconds <= AIM_S / 4 else self._fitting(length, seconds, read)
        elif length < HOUR and self.reads_less is False:
            # Each piece reads the whole hour, so there should be few.
            size = max(self._longest(length, seconds), LEAST_S)
        elif length < HOUR and self.reads_less is None and read:
            # Twice as much or half of it says which of the two it is.
            size = length * 2 if seconds * 2 <= LONG_S else length / 2
        else:
            size = self._fitting(length, seconds, read)
        self.size = self.most if is_larger else min(max(size, MINUTE), self.most)

    def _allows_more(self, length: int, seconds: float, read: int) -> bool:
        """Raises ``most`` if the size was not the reason for which a query was ended, or if OpenSky is less busy now. True: the
        next piece shall be as long as that, although it will take longer than the aim, because fewer queries are better."""
        limit = min(self._twice / 2, LARGEST)
        if self.most >= limit or length < self.most / 2:
            return False
        larger = min(self.most * 2, limit)
        if length < HOUR and self.reads_less is False:
            # Each of them reads the whole hour, so there is no time to lose.
            if self._longest(length, seconds) >= max(self.most, LEAST_S):
                self.most = max(larger, float(LEAST_S))
            return False
        if seconds <= AIM_S / 4:
            self.most = larger
            return False
        fits = seconds * larger / length <= LONG_S and (
            larger <= HOUR or read * larger / length <= MOST_BYTES
        )
        self._quick = self._quick + 1 if fits else 0
        if self._quick < QUICK_ENOUGH:
            return False
        self.most = larger
        return True

    def _longest(self, length: int, seconds: float) -> float:
        """How long a piece inside of an hour can be, if all of the hour is read for it in any case, and only the sending takes
        longer for a longer one."""
        sending = max(seconds - self.fixed, 0.1) / length
        return min((LONG_S - self.fixed) / sending, HOUR)

    def _fitting(self, length: int, seconds: float, read: int) -> float:
        fits = length * AIM_S / seconds
        if fits > self.size:
            size = max(self.size, min(fits, length * 2))  # a piece that was cut says little about longer ones
        elif seconds * self.size / length <= (LONG_S if self.size > HOUR else SLOW_S):
            size = self.size
        elif length >= HOUR and (self.reads_less is False or seconds * HOUR / length <= LONG_S):
            size = max(fits, HOUR)  # less than an hour may read as much
        else:
            size = fits
        return min(size, length * MOST_BYTES / read) if read and length > HOUR else size

    def _learn(self, new: _Taken) -> None:
        """Compares two queries inside of an hour, one of them much shorter."""
        old, self._last = self._last, new
        if old is None or not old.read or not new.read or abs(new.piece.begin - old.piece.begin) > 2 * HOUR:
            return
        short, long = sorted((old, new), key=lambda taken: taken.piece.seconds)
        longer = long.piece.seconds / short.piece.seconds
        if long.piece.seconds > HOUR or longer < 1.5:
            return
        self.reads_less = (long.read / short.read - 1) / (longer - 1) > 0.5
        self.fixed = 0.0
        if not self.reads_less:
            sending = max(long.seconds - short.seconds, 0) / (long.piece.seconds - short.piece.seconds)
            self.fixed = min(max(short.seconds - sending * short.piece.seconds, 0.0), LONG_S / 2)

    @property
    def is_worth_it(self) -> bool:
        """False: only pieces come to an end that are so short that OpenSky would read the same hours again and again."""
        return self.reads_less is not False or self.most >= LEAST_S

    def ended(self, piece: Piece, rows: int, seconds: float, by_limit: bool) -> bool:
        """The query for ``piece`` was ended after so many rows and seconds, ``by_limit`` because it was too much. False: a
        smaller one is of no use."""
        self.ended_in_a_row += 1
        self._quick = 0
        length = piece.seconds
        was_too_much = is_too_much(seconds, by_limit)
        self.too_much_in_a_row += was_too_much
        if not was_too_much and self._seems_by_chance(length, seconds):
            self._by_chance = length
            # A minute has no halves, so that one is asked for once more.
            self._halved = piece if length >= 2 * MINUTE else None
            return True
        self._halved = None
        if self._once <= length:
            self._twice = min(self._twice, length)
        self._once = min(self._once, length)
        smaller = QUARTER if length > QUARTER else HOUR if length > HOUR else length / 2
        self.size = self.most = float(max(smaller, MINUTE))
        if smaller < MINUTE or self.ended_in_a_row > MOST_ENDED:
            return False
        if self.ended_in_a_row == 1:
            return True  # once can be bad luck
        # Without a row it was still reading, and it would read the same for half of the hour.
        is_vain = length <= HOUR and self.reads_less is False and not rows and self.too_much_in_a_row > 1
        return self.is_worth_it and not is_vain

    def never(self, length: int) -> None:
        """What the query for so long was ended for does not depend on how busy OpenSky is, so it is not tried once more."""
        self._twice = min(self._twice, length)

    def _seems_by_chance(self, length: int, seconds: float) -> bool:
        """Whether the query was ended long before the time that it would have needed, and for the first time."""
        if self.ended_in_a_row > 1 or length >= self._by_chance:
            return False
        last = self._last
        usual = last.seconds * max(length / last.piece.seconds, 1) if last else AIM_S
        return seconds < usual / 2

    # --- Before the download ----------------------------------------------------------------------------------------

    def queries(self, begin: int, end: int) -> tuple[int, int]:
        """The fewest if every query is quick, and as many as there are if none becomes larger than the first."""
        return self._count(begin, end, True), self._count(begin, end, False)

    def _count(self, begin: int, end: int, grows: bool) -> int:
        pace, moment, number = Pace(self.size), begin, 0
        while moment < end:
            piece = pace.next(moment, end)
            moment, number = piece.end, number + 1
            if grows:
                longer = max(pace.size, piece.seconds * 2)
                # The second one can show that whole hours read no more.
                pace.size = min(max(longer, HOUR) if number > 1 else longer, LARGEST)
        return number


def is_too_much(seconds: float, by_limit: bool) -> bool:
    """Whether a query was ended because it was too heavy. If somebody ends one that runs for long, that is why, too."""
    return by_limit or seconds >= SLOW_S
