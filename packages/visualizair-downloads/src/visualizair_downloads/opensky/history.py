"""Past days from OpenSky's historical database: the surroundings of an airport, an area, or the flights of an airport.

One query after the other asks for a piece of the time. How long the pieces are is the work of ``pace``: a day for a small area,
minutes for a large one, and what the queries take decides about the next ones. Each finished piece is a file. A download that
broke goes on behind the last one, whatever the size of the pieces is then.

For the flights of an airport the list of flights comes first, then the positions of their aircraft. When all of them are
there, ``flights`` gives each position to its flight.

What the user can choose is in ``choices``, the text of the queries in ``queries``, the protocol of the database in ``trino``.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import visualizair as vz
from visualizair import patient

from .about import ACCESS, LICENCE, NAME, TERMS, URL
from .choices import Box, Options, check, counted
from .pace import DAY, HOUR, MOST_ENDED, QUARTER, Pace, Piece, first_seconds, is_too_much

# The other sources of OpenSky write the same tables, and they take these names from here.
from .tables import COLUMNS
from .tables import rows_in as _rows_in
from .tables import schema_of as _schema
from .tables import write as _write

if TYPE_CHECKING:
    from .flights import Flight, Listed, OfAircraft
    from .trino import Ended, Stats, Trino

#: More hours than this are possible. Unless the area is small, the user is told what it means.
MANY_HOURS = 24
#: Square degrees, with the margin. Germany has 93, Europe with its seas some 2,000 to 3,000.
LARGE_AREA = 400
#: After so many queries without any position from the beginning, for so many hours at least, the choices are probably wrong.
#: Each more would be a heavy query for nothing. A certain aircraft or a rare code is another matter, because days without it are
#: usual.
IN_VAIN, IN_VAIN_S = 3, 3 * HOUR
#: The lists of flights are made after the day, and nobody says how late the last positions arrive.
SETTLED = dt.timedelta(days=2)
#: Between two queries, so that others get their turn: a tenth of what the last one took, but at least and at most so long.
PAUSE_S = (1.0, 10.0)
#: After a query that somebody has ended, as many of the longest pauses. Whatever was the reason may need a while.
_AFTER_AN_END = 3
#: Of aircraft for which the first query asks for a quarter of a day instead of an hour.
_FEW = 5
#: What the queries have taken so far, for a later start. The dot keeps it out of an import of the whole folder.
_PACE = ".pace.json"


class OpenskyHistory:
    id = "opensky-history"
    title = "OpenSky, past days"
    note = (
        "Up to one position per second from 2016 on: everything around an airport or in an area, the flights of an airport,"
        " or single aircraft. It needs access to OpenSky's historical database (Trino), which researchers of universities,"
        f" public bodies and aviation authorities can apply for at {ACCESS}. You sign in with your browser during the"
        " download. The area and the hours together are limited: the surroundings of an airport for a month, a country such"
        " as Germany for two days, or Europe for two hours."
    )
    licence = LICENCE
    url = URL
    #: There is no key. The page shows this as the place where one applies for access.
    keys_url = ACCESS
    hosts = ("trino.opensky-network.org", "auth.opensky-network.org")
    terms = TERMS
    area = "optional"  # but see choices.check
    Options = Options

    def estimate(self, options: Options, area: vz.Area | None) -> vz.Estimate:
        boxes = check(options, area, _now)
        begin, end = options.period()
        hours, first = (end - begin) // HOUR, _first_seconds(options, boxes)
        texts = [f"{_capital(_span(begin, end))}."] if options.days else []
        texts.append(_queries_text(options, Pace(first).queries(begin, end), first))
        if hours > MANY_HOURS and first < DAY:
            texts.append(
                f"This is a lot: {hours} hours can take very long, and OpenSky suspends accounts that ask for too much. Take"
                " fewer hours if they are enough for your question."
            )
        if area and not options.is_flights and not options.aircraft and _size(boxes) > LARGE_AREA:
            texts.append("The area is large, so expect some gigabytes a day. A longer step makes it less.")
        if _is_fresh(end):
            texts.append(
                f"These {'days' if options.days else 'hours'} are less than two days old. Positions and flights can still be"
                " missing at OpenSky, so download them later if you need all of them."
            )
        texts.append("When the download starts, you sign in to OpenSky in your browser.")
        return vz.Estimate(" ".join(texts), name=_proposed_name(options))

    def fetch(self, ctx: vz.DownloadContext, options: Options) -> vz.Download:
        return _Fetching(ctx, options).all()


def _size(boxes: Sequence[Box]) -> float:
    return min((box.size for box in boxes), default=math.inf)


def _first_seconds(options: Options, boxes: Sequence[Box]) -> int:
    first = first_seconds(_size(boxes))
    if options.is_flights:
        return max(first, HOUR)
    if options.aircraft:
        return max(first, QUARTER if len(options.addresses) <= _FEW else HOUR)
    return first


def _proposed_name(options: Options) -> str:
    """Of the recording, with all that makes it another one than the usual one of this day. It gets into the name of a folder."""
    parts = ["opensky", options.airport]
    if options.is_flights:
        parts.append("flights")
    elif options.is_around and options.radius != Options.model_fields["radius"].default:
        parts.append(f"{options.radius}NM")
    if options.min_altitude or options.max_altitude:
        limits = [str(limit) for limit in (options.min_altitude, options.max_altitude) if limit]
        side = "" if len(limits) == 2 else "above-" if options.min_altitude else "below-"
        parts.append(f"{side}{'-'.join(limits)}ft")
    parts.append(_some(options.codes, "codes"))
    parts.append(_some(options.addresses, "aircraft"))
    parts.append(f"every-{options.every}s" if options.every > 1 else "")
    when = f"{options.days}d" if options.days else f"{options.start.replace(':', '')}-{options.hours}h"
    return "-".join(filter(None, (*parts, str(options.date), when)))


def _some(values: Sequence[str], what: str) -> str:
    return "-".join(values) if len(values) <= 2 else f"{len(values)}-{what}"


def _queries_text(options: Options, number: tuple[int, int], first: int) -> str:
    fewest, most = number
    text = "one query"
    if most > 1:
        text = f"about {most:,} queries, more if {NAME} is slow, one after the other with short pauses"
    if fewest < most:
        text = (
            f"between {fewest} and {most:,} queries, one after the other with short pauses. The first one asks for"
            f" {_length(first)}, and the next ones ask for more if {NAME} is quick"
        )
    if options.is_flights:
        text = f"one query for the list of flights, and for their positions {text}"
    how_long = "it takes" if text == "one query" else "they take"
    return (
        f"{_capital(text)}. How long {how_long} depends on how busy {NAME} is. A query that takes too long is ended, and the"
        " download goes on with smaller ones."
    )


def _capital(text: str) -> str:
    return text[0].upper() + text[1:]


class _Stopped(Exception):
    """No further query makes sense. The message says why, and what to choose instead. ``is_for_good``: the same query will
    never work."""

    def __init__(self, text: str, is_for_good: bool = False):
        super().__init__(text)
        self.is_for_good = is_for_good


class _Fetching:
    """One download. Progress and texts are the same wherever the time passes."""

    def __init__(self, ctx: vz.DownloadContext, options: Options):
        from .trino import Trino

        self._ctx, self._options = ctx, options
        self._boxes = check(options, ctx.area, _now)
        self._begin, self._end = options.period()
        self._trino: Trino = Trino(ctx, self._say)
        self._pace = Pace(_first_seconds(options, self._boxes))
        #: How many days one query for the list of flights asks for.
        self._list_days = max((self._end - self._begin) // DAY + 1, 1)
        self._remember()
        #: For the flights of an airport: those of each aircraft one after the other, also those between other airports.
        self._aircraft: list[list[Listed]] = []
        #: Of our flights: address, and the longest time that each can have taken.
        self._ours: list[tuple[str, int, int]] = []
        #: The hours in which one of them can have been in the air, by their beginning.
        self._busy: set[int] = set()
        self._has_guessed = False
        self._done = 0.0
        #: Of all queries that are over.
        self._read = 0
        #: That the last query took. None: there was none.
        self._took: float | None = None
        #: Whether there is a position. None: nothing was asked for yet.
        self._any_rows: bool | None = None
        #: Rows of the list of flights that say nothing about when or who.
        self._unusable = 0

    def _say(self, text: str) -> None:
        self._ctx.progress(self._done, text)

    def all(self) -> vz.Download:
        flights: list[Flight] = []
        rows_of: dict[Piece, int] = {}
        stopped = None
        try:
            if self._options.is_flights:
                self._list_flights()
            for piece, rows in self._pieces():
                rows_of[piece] = rows
        except _Stopped as error:
            stopped = error
        until = max((piece.end for piece in rows_of), default=self._begin)
        if self._options.is_flights:
            rows_of, flights = self._give_to_flights(rows_of)
        files = [self._ctx.folder / _file_of(piece) for piece, rows in rows_of.items() if rows]
        empty = [piece for piece, rows in rows_of.items() if not rows]
        if not files:
            if not stopped:
                raise vz.DownloadError(self._nothing_text(empty), continues=False)
            # How large a query may be stays known, or the same one would be sent again.
            self._forget(_fresh(empty))
            text = f"{stopped}" if stopped.is_for_good else f"{stopped} {_LATER}"
            raise vz.DownloadError(text, continues=False)
        notes = []
        if stopped:
            rest = "" if stopped.is_for_good else f" {self._rest_text(until)}"
            notes.append(
                f"The recording ends at {_moment(until):%H:%M on %Y-%m-%d} UTC instead of"
                f" {_moment(self._end):%H:%M on %Y-%m-%d}. {stopped}{rest}"
            )
        self._done = 1.0
        self._say(f"All positions are there{self._read_text(0)}")
        return vz.Download(
            files,
            {"profile": "opensky-state-vectors", "source_name": "OpenSky Network"},
            [*notes, *self._notes(empty, flights)],
        )

    # --- The pieces -------------------------------------------------------------------------------------------------

    def _pieces(self) -> Iterator[tuple[Piece, int]]:
        """Each with the number of its positions, one behind the other."""
        there = self._finished()
        moment, in_vain = self._begin, []
        while moment < self._end:
            self._done = max(self._done, self._share(moment))
            if piece := next((piece for piece in there if piece.begin == moment), None):
                rows = there[piece]
            else:
                limit = min((piece.begin for piece in there if piece.begin > moment), default=self._end)
                piece, rows = self._next_piece(moment, limit)
                in_vain.append(piece.seconds)
            self._any_rows, moment = self._any_rows or rows > 0, piece.end
            yield piece, rows
            enough = len(in_vain) >= IN_VAIN and sum(in_vain) >= IN_VAIN_S
            if self._must_find_soon and not self._any_rows and enough and moment < self._end:
                empty = [Piece(self._begin, moment)]
                raise vz.DownloadError(self._nothing_text(empty, self._end - moment), continues=False)

    @property
    def _must_find_soon(self) -> bool:
        """Whether hours without a position mean that something is wrong."""
        options = self._options
        return not (options.is_flights or options.aircraft or options.squawk or options.min_altitude)

    def _next_piece(self, moment: int, limit: int) -> tuple[Piece, int]:
        """The next one with the number of its positions. Asks for less until OpenSky answers, but not without end."""
        from .trino import Ended, ScanLimit

        tried: list[int] = []
        if self._options.is_flights:
            is_busy, limit = self._busy_or_not(moment, limit)
            if not is_busy:
                return Piece(moment, limit), 0  # nothing to ask for
        if not self._pace.is_worth_it:
            raise _Stopped(
                f"{NAME} answers only queries for very few minutes of this in time.{self._advice()}"
            )
        while True:
            piece = self._pace.next(moment, limit)
            if self._options.is_flights and not self._in_the_air(piece):
                return piece, 0
            if not self._has_guessed:
                self._has_guessed = True
                self._say(f"Asking {NAME} how much the first query would read")
                self._pace.guessed(piece, self._trino.guess(self._sql(piece)))
                continue
            try:
                rows, stats = self._ask_for(piece)
            except Ended as error:
                tried.append(piece.seconds)
                goes_on = self._pace.ended(piece, error.rows, error.seconds, error.by_limit)
                if isinstance(error, ScanLimit):
                    self._pace.never(piece.seconds)
                self._keep_pace()
                if (is_final := self._is_final(error, piece)) or not goes_on:
                    raise _Stopped(self._stopped_text(error, piece, tried), is_final) from None
                self._pause_after(
                    error, f"Going on with {_length(self._pace.next(moment, limit).seconds)} after a pause"
                )
                continue
            self._pace.took(piece, stats.seconds, stats.bytes)
            self._keep_pace()
            return piece, rows

    @staticmethod
    def _is_final(error: Ended, piece: Piece) -> bool:
        """An hour is the least that OpenSky reads, as far as anybody knows."""
        from .trino import ScanLimit

        return isinstance(error, ScanLimit) and piece.seconds <= HOUR

    def _left(self) -> list[Piece]:
        """Those that have a file, in order."""
        pieces = [(path, piece) for path in self._ctx.folder.iterdir() if (piece := _piece_of(path))]
        return sorted(
            (piece for path, piece in pieces if path == self._heard(piece)), key=lambda piece: piece.begin
        )

    def _finished(self) -> dict[Piece, int]:
        """What an earlier try has left, in order, with the number of rows."""
        found: dict[Piece, int] = {}
        end = self._begin
        for piece in self._left():
            if piece.begin < end or piece.end > self._end:
                continue
            if (rows := _rows_in(self._heard(piece))) is not None:
                found[piece], end = rows, piece.end
        return found

    def _heard(self, piece: Piece) -> Path:
        """What OpenSky has sent. For the flights of an airport this is not what is imported, and the dot hides it from an
        import of the whole folder."""
        return self._ctx.folder / (f"{'.' if self._options.is_flights else ''}{_file_of(piece)}")

    def _sql(self, piece: Piece) -> str:
        from .queries import states_sql

        addresses = self._options.addresses or None
        if self._options.is_flights:
            addresses = self._in_the_air(piece)
        return states_sql(piece, self._boxes, self._options, addresses)

    def _ask_for(self, piece: Piece) -> tuple[int, Stats]:
        """The number of rows. They are in the file of the piece, which is there only if it is complete."""
        when = _span(piece.begin, piece.end)
        before = len(self._left())
        if (most := before + self._pace.queries(piece.begin, self._end)[1]) > 1:
            so_far = ", none has positions so far" if self._any_rows is False else ""
            when += f" (piece {before + 1} of about {most}{so_far})"
        rows, stats = self._ask(
            _capital(when),
            self._sql(piece),
            COLUMNS,
            self._heard(piece),
            "positions",
            lambda fraction: self._share(piece.begin + fraction * piece.seconds),
        )
        self._check_room(piece.end)
        return rows, stats

    def _ask(
        self,
        what: str,
        sql: str,
        columns: Mapping[str, str],
        path: Path,
        rows_text: str,
        share: Callable[[float], float],
    ) -> tuple[int, Stats]:
        """One query, after a pause if there was one before it."""
        from .trino import Stats

        if self._took is not None:
            self._pause(f"{what}: a short pause, so that others get their turn at {NAME}")
        schema, last = _schema(columns), Stats(0.0, 0, 0, True, 0.0)

        def tell(stats: Stats) -> None:
            nonlocal last
            last = stats
            # Backwards never: the server sometimes changes its mind.
            self._done = max(self._done, share(min(stats.fraction, 0.99)))
            if stats.waiting:
                self._say(f"{what}: waits its turn at {NAME}")
            else:
                self._say(
                    f"{what}: {stats.rows:,} {rows_text}, running for {stats.seconds:.0f} s{self._read_text(stats.bytes)}"
                )

        self._say(f"{what}: asking {NAME}")
        try:
            rows = self._trino.run(sql, schema, lambda batches: _write(path, schema, batches), tell)
        finally:
            self._took = last.seconds
            self._read += last.bytes
        return rows, last

    def _pause(self, text: str) -> None:
        if self._took is not None:
            least, most = PAUSE_S
            self._trino.wait(min(max(self._took / 10, least), most), text)
            self._took = None

    def _pause_after(self, error: Ended, text: str) -> None:
        """The longest pause, and more of it if the query was not too much, because then something else was going on."""
        by_somebody = not is_too_much(error.seconds, error.by_limit)
        self._took = None
        self._trino.wait(PAUSE_S[1] * (_AFTER_AN_END if by_somebody else 1), f"{error} {text}")

    def _share(self, moment: float) -> float:
        return (moment - self._begin) / (self._end - self._begin)

    def _check_room(self, until: int) -> None:
        """Whether the rest finds a place on the disk, if it is like what is there."""
        pieces = self._left()
        seconds = sum(piece.seconds for piece in pieces)
        size = sum(self._heard(piece).stat().st_size for piece in pieces)
        if seconds:
            # The flights of an airport are written once more in the end.
            left = self._end - until + (self._end - self._begin if self._options.is_flights else 0)
            self._ctx.need(int(size / seconds * left))

    def _read_text(self, now: int) -> str:
        read = self._read + now
        return f", {read / 1e9:,.1f} GB read at {NAME}" if read >= 5e7 else ""

    def _forget(self, pieces: Sequence[Piece]) -> None:
        """The same download asks for them again, and for the flights, which can be late as well."""
        if not pieces:
            return
        for path in (*self._ctx.folder.glob("flights-*.parquet"), *map(self._heard, pieces)):
            patient.unlink(path)

    def _remember(self) -> None:
        try:
            kept: Any = json.loads((self._ctx.folder / _PACE).read_text("utf-8"))
            self._pace.go_on_with(kept["pace"])
            if type(days := kept["list_days"]) is int and days >= 1:
                self._list_days = min(self._list_days, days)
        except (OSError, ValueError, LookupError, TypeError):
            pass  # there is none, or it is damaged

    def _keep_pace(self) -> None:
        path = self._ctx.folder / _PACE
        new = path.with_name(f"{_PACE}.part")
        new.write_text(json.dumps({"pace": self._pace.to_keep(), "list_days": self._list_days}), "utf-8")
        patient.replace(new, path)

    # --- The flights ------------------------------------------------------------------------------------------------

    def _list_flights(self) -> None:
        """Those of the airport that were in the air at the time, from an earlier try as far as it came."""
        from .flights import flights_in, limits
        from .queries import FLIGHT_COLUMNS, flights_sql
        from .trino import Ended

        airport = self._options.airport
        moment, ended, files = self._begin, 0, []
        once_more = True
        while moment < self._end:
            until = min(moment - moment % DAY + self._list_days * DAY, self._end)
            path = self._ctx.folder / f"flights-{_name(moment)}-{_name(until)}.parquet"
            if _rows_in(path) is None:
                what = f"Flights of {airport}"
                if (moment, until) != (self._begin, self._end):
                    what += f" {_span(moment, until)}"
                try:
                    self._ask(
                        what,
                        flights_sql(airport, moment, until),
                        FLIGHT_COLUMNS,
                        path,
                        "rows",
                        lambda fraction: 0.0,
                    )
                except Ended as error:
                    ended += 1
                    days = math.ceil((until - moment) / DAY)
                    self._list_days = max(days // 2, 1)
                    self._keep_pace()
                    # A day cannot be divided. If the query was not too much, the same one is worth a second try.
                    if days == 1 and once_more and not is_too_much(error.seconds, error.by_limit):
                        once_more = False
                    elif days == 1 or ended > MOST_ENDED:
                        fewer = ", or fewer days" if self._end - self._begin > DAY else ""
                        raise _Stopped(
                            f"{error} It was the one for the list of flights, so there is nothing to begin with. Choose traffic"
                            f" around {airport} instead of its flights{fewer}."
                        ) from None
                    self._pause_after(error, "Going on with the list of flights after a pause")
                    continue
                ended, once_more = 0, True
            files.append(path)
            moment = until
        self._aircraft, self._unusable = flights_in(files, airport)
        if wanted := self._options.addresses:
            self._aircraft = [own for own in self._aircraft if own[0].icao24 in wanted]
        if not self._aircraft:
            for path in files:  # a list can still be made
                patient.unlink(path)
            raise vz.DownloadError(self._nothing_text([]), continues=False)
        self._ours = [
            (flight.icao24, first, last)
            for own in self._aircraft
            for flight, (first, last) in zip(own, limits(own), strict=True)
            if flight.is_at(airport)
        ]
        for _, first, last in self._ours:
            first, last = max(first, self._begin), min(last, self._end - 1)
            self._busy.update(range(first - first % HOUR, last + 1, HOUR))

    def _in_the_air(self, piece: Piece) -> list[str]:
        """The addresses of all aircraft that can have positions of our flights in this time."""
        return sorted({who for who, first, last in self._ours if first < piece.end and last >= piece.begin})

    def _busy_or_not(self, moment: int, limit: int) -> tuple[bool, int]:
        """Whether one of our flights can be in the air in this hour, and until when that stays the same."""
        hour = moment - moment % HOUR
        is_busy = hour in self._busy
        while hour < limit and (hour in self._busy) == is_busy:
            hour += HOUR
        return is_busy, min(hour, limit)

    def _give_to_flights(self, rows_of: Mapping[Piece, int]) -> tuple[dict[Piece, int], list[Flight]]:
        """Writes the files for the import. How many positions of our flights each piece has, and the flights with
        positions."""
        import pyarrow.parquet as pq

        from .flights import OF_FLIGHT, OfAircraft, joined, with_all_times
        from .queries import FLIGHT_COLUMNS

        self._say("Giving the positions to the flights")
        pieces = [piece for piece, rows in rows_of.items() if rows]
        heard = self._needed_to_divide(pieces)
        flights = [
            flight
            for own in self._aircraft
            for flight in with_all_times(own, heard.get(own[0].icao24) or OfAircraft())
            if flight.listed.is_at(self._options.airport)
            and flight.first < self._end
            and flight.last >= self._begin
        ]
        schema = _schema(COLUMNS | {name: FLIGHT_COLUMNS[name] for name in OF_FLIGHT})
        found = dict.fromkeys(rows_of, 0)
        used: set[int] = set()
        for piece in pieces:
            self._say(f"Giving the positions to the flights: {_span(piece.begin, piece.end)}")
            path = self._ctx.folder / _file_of(piece)
            with pq.ParquetFile(self._heard(piece)) as file:
                found[piece] = _write(path, schema, joined(file.iter_batches(), flights, used))
            if not found[piece]:
                patient.unlink(path)
        return found, [flights[index] for index in sorted(used)]

    def _needed_to_divide(self, pieces: Sequence[Piece]) -> dict[str, OfAircraft]:
        """When there were positions of the aircraft whose flights the list does not divide clearly."""
        import pyarrow.compute as pc
        import pyarrow.parquet as pq

        from .flights import Heard, OfAircraft, is_open, overlaps

        times = {own[0].icao24: overlaps(own) for own in self._aircraft}
        are_open = {own[0].icao24 for own in self._aircraft if is_open(own)}
        found = {address: OfAircraft() for address, twice in times.items() if twice or address in are_open}
        for piece in pieces if found else ():
            table = pq.read_table(
                self._heard(piece),
                columns=["icao24", "time", "callsign", "onground"],
                filters=[("icao24", "in", list(found))],
            )
            for address in pc.unique(table["icao24"]).to_pylist():
                own = table.filter(pc.equal(table["icao24"], address))
                if address in are_open:
                    found[address].moments += own["time"].drop_null().to_pylist()
                for begin, end in times[address]:
                    inside = own.filter(
                        pc.and_(pc.greater_equal(own["time"], begin), pc.less_equal(own["time"], end))
                    )
                    found[address].twice += [
                        Heard(row["time"], (row["callsign"] or "").strip(), row["onground"] is True)
                        for row in inside.to_pylist()
                    ]
        return {who: OfAircraft(sorted(own.moments), sorted(own.twice)) for who, own in found.items()}

    # --- Texts ------------------------------------------------------------------------------------------------------

    def _stopped_text(self, error: Ended, piece: Piece, tried: Sequence[int]) -> str:
        when = _span(piece.begin, piece.end)
        text = f"{NAME} has not answered a query for the time {when}, because {error.why}."
        if len(tried) > 1:
            lengths = [_length(seconds) for seconds in tried]
            text += f" It was tried with {', '.join(lengths[:-1])} and {lengths[-1]}."
        if self._is_final(error, piece):
            return (
                f"{text} A smaller area does not change that much, so do not repeat this download, because your account can be"
                f" suspended for it. Choose another time, or ask {NAME} for advice: contact@opensky-network.org"
            )
        return text + self._advice()

    def _advice(self) -> str:
        """How to ask for less."""
        text = ""
        if self._pace.ended_in_a_row and not self._pace.too_much_in_a_row:
            return (
                f" Nothing says that the queries were too large. If this happens again, ask {NAME} for the reason"
                " (contact@opensky-network.org)."
            )
        if self._pace.reads_less is False:
            text += (
                f" {NAME} reads as much for some minutes as for the whole hour, so shorter pieces help little. Only its answer"
                " gets shorter with a smaller area or a longer step."
            )
        options, ways = self._options, []
        if options.is_around:
            ways.append("a smaller radius")
        elif self._ctx.area:
            ways.append("a smaller area")
        if options.is_flights:
            ways.append(f"the traffic around {options.airport} instead of its flights")
        elif not options.airport:
            ways.append("the surroundings of an airport")
        if self._end - self._begin > HOUR:
            ways.append("fewer hours")
        if options.every < 10:
            ways.append("one position every 10 seconds")
        listed = f"{', '.join(ways[:-1])} or {ways[-1]}" if len(ways) > 1 else "".join(ways)
        return f"{text}{f' Choose {listed}.' if listed else ''}"

    def _rest_text(self, until: int) -> str:
        """How to get what is missing. The files are gone after the import, so the same download would ask for all of it again."""
        left = self._end - until
        hours = math.ceil(left / HOUR)
        if not until % DAY and not left % DAY:
            what = f"date={_moment(until):%Y-%m-%d} days={left // DAY}"
        else:
            # The rest ends as before or some minutes later, unless these are not over yet.
            begin = until if until + hours * HOUR <= _now().timestamp() else self._end - hours * HOUR
            days = " days=0" if self._options.days else ""
            what = f"date={_moment(begin):%Y-%m-%d} start={_moment(begin):%H:%M} hours={hours}{days}"
        return (
            f"If {NAME} was only busy, the rest can work at another time of day. Download it as a recording of its own, with the"
            f" same choices except for {what}. Do not start the same download again, because it would ask for everything from the"
            " beginning."
        )

    def _nothing_text(self, empty: Sequence[Piece], left: int = 0) -> str:
        """``empty`` are the times without anything, and after them ``left`` seconds were not asked for."""
        options = self._options
        when = _span(self._begin, empty[-1].end if left else self._end)
        text = f"{NAME} has no positions for these choices {when}."
        if options.is_flights:
            text = f"{NAME} has no positions of flights to or from {options.airport} {when}."
        if left:
            text += (
                f" The download has stopped there, so that it does not ask for {_length(left)} more in vain."
            )
        checks = ["day and time (UTC)"]
        if options.airport:
            checks.append("the ICAO code")
        if options.is_around:
            checks.append("the radius")
        if self._ctx.area:
            checks.append("the area (west, south, east, north)")
        if options.min_altitude or options.max_altitude:
            checks.append("the altitudes")
        if options.squawk:
            checks.append("the transponder codes")
        if options.aircraft:
            checks.append("the addresses of the aircraft")
        text += f" Check {', '.join(checks[:-1])}{' and ' if checks[1:] else ''}{checks[-1]}."
        # An old hour stays empty. A new one may only not be there yet.
        fresh = _fresh(self._finished() if left else empty)
        self._forget(fresh)
        if not self._left():
            patient.unlink(self._ctx.folder / _PACE)
        if _is_fresh(self._end):
            text += " Hours that are less than two days old may also not be ready at OpenSky yet."
        if left and fresh:
            text += " If all of this is right, choose a later beginning."
        elif left:
            text += (
                " If all of this is right, start the same download again, and it goes on with the next hours."
            )
        elif empty and not fresh:
            text += " The same download does not ask for these hours again."
        return f"{text} {NAME} also has some gaps, and not every region has receivers."

    def _notes(self, empty: Sequence[Piece], flights: Sequence[Flight]) -> list[str]:
        options, notes = self._options, []
        if options.is_flights:
            notes.append(
                f"Only flights to or from {options.airport}, by the list of flights of {NAME}. Origin and destination are its"
                " estimates, and a flight that it could not give this airport is missing. What a flight did before or after"
                " the chosen hours is missing as well."
            )
            notes += self._notes_on_guesses(flights)
        elif options.is_around:
            notes.append(
                f"The traffic around {options.airport}: a square that reaches {options.radius} NM from the airport to each"
                " side. What a flight did outside of it is missing."
            )
        notes += _notes_on_conditions(options)
        if options.every > 1:
            notes.append(f"One position every {options.every} seconds was downloaded.")
        if empty:
            spans = ", ".join(_span(begin, end) for begin, end in _together(empty))
            whose = f"flights of {options.airport}" if options.is_flights else "aircraft"
            if not options.is_flights and _notes_on_conditions(options):
                whose = "such positions"
            notes.append(f"{NAME} has no {whose} {spans}.")
        if _is_fresh(self._end):
            notes.append(
                "The recording was downloaded less than two days after it was made. Positions and flights may have been missing"
                f" at {NAME} then."
            )
        return notes

    def _notes_on_guesses(self, flights: Sequence[Flight]) -> list[str]:
        """``flights`` are those of the recording."""
        airport = self._options.airport
        without_begin = sum(flight.listed.firstseen is None for flight in flights)
        without_end = sum(flight.listed.lastseen is None for flight in flights)
        by_pause = sum(flight.by_pause for flight in flights)
        by_rule = sum(flight.by_rule for flight in flights)
        notes = []
        if without_begin:
            notes.append(
                f"{NAME} does not know when {counted(without_begin, 'flight')} of {airport} began. Each has all positions of its"
                " aircraft here from the end of the flight before it on, but at most 24 hours. Its first positions may not"
                " belong to it."
            )
        if without_end:
            notes.append(
                f"{NAME} does not know when {counted(without_end, 'flight')} of {airport} ended. Each has all positions of its"
                " aircraft here up to the beginning of the next flight, but at most 24 hours. Its last positions may not belong"
                " to it."
            )
        if by_pause:
            notes.append(
                f"For {by_pause} of these flights the time is missing on both sides: {NAME} knows neither when one flight ended"
                " nor when the next one of the same aircraft began. The two are divided at the longest time without a position,"
                " if that is 20 minutes or more. That can be wrong, because an aircraft can be out of reach in the air for"
                " longer than it is silent on the ground. Without such a pause the time before and after the chosen hours counts"
                " as one, and then the other of the two flights can be missing here."
            )
        if by_rule:
            notes.append(
                f"The time of {counted(by_rule, 'flight')} of {airport} overlaps with another flight of the same aircraft in the"
                f" list of {NAME}, and neither the callsign nor the positions say where one ends and the other begins. The later"
                " flight has all positions of this time, so the landing of the earlier one can be missing."
            )
        if self._unusable:
            notes.append(
                f"In the lists of these days {counted(self._unusable, 'flight')} of {airport} had no usable address or time."
                " Nobody can say whether they fall into the chosen hours, and they are not in the recording."
            )
        return notes


_LATER = f"If {NAME} was only busy, the same download can work at another time of day."


def _notes_on_conditions(options: Options) -> list[str]:
    conditions = []
    if options.min_altitude and options.max_altitude:
        conditions.append(
            f"between {options.min_altitude:,} and {options.max_altitude:,} ft of barometric altitude"
        )
    elif options.min_altitude:
        conditions.append(f"at or above {options.min_altitude:,} ft of barometric altitude")
    elif options.max_altitude:
        conditions.append(
            f"at or below {options.max_altitude:,} ft of barometric altitude, on the ground, or without an altitude"
        )
    if options.squawk:
        conditions.append(f"with the transponder code {' or '.join(options.codes)}")
    notes = []
    if conditions:
        notes.append(
            f"Only positions {', and '.join(conditions)}. A flight is only there while this is so. If it climbs or descends out of"
            " these limits or changes its code, it has a gap here, or it ends."
        )
    if options.aircraft:
        notes.append(f"Only {len(options.addresses)} aircraft: {options.aircraft}.")
    return notes


# --- Time -------------------------------------------------------------------------------------------------------------


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _moment(seconds: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(seconds, dt.UTC)


def _is_fresh(end: int) -> bool:
    return _moment(end) > _now() - SETTLED


def _fresh(pieces: Iterable[Piece]) -> list[Piece]:
    """Those for which OpenSky may still get positions."""
    return [piece for piece in pieces if _is_fresh(piece.end)]


def _together(pieces: Sequence[Piece]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for piece in pieces:
        if spans and spans[-1][1] == piece.begin:
            spans[-1] = spans[-1][0], piece.end
        else:
            spans.append((piece.begin, piece.end))
    return spans


def _span(first: int, last: int) -> str:
    begin, end = _moment(first), _moment(last)
    until = f"{end:%H:%M}" if begin.date() == end.date() else f"{end:%Y-%m-%d %H:%M}"
    return f"between {begin:%Y-%m-%d %H:%M} and {until} UTC"


def _length(seconds: int) -> str:
    """Such as "1 hour and 30 minutes"."""
    hours, minutes = seconds // HOUR, round(seconds % HOUR / 60)
    parts = [counted(hours, "hour")] if hours else []
    if minutes or not hours:
        parts.append(counted(minutes, "minute"))
    return " and ".join(parts)


_FILE = re.compile(r"\.?states-(\d{8}T\d{4})-(\d{8}T\d{4})\.parquet", re.ASCII)
_CLOCK = "%Y%m%dT%H%M"


def _name(moment: int) -> str:
    return f"{_moment(moment):{_CLOCK}}"


def _file_of(piece: Piece) -> str:
    """Pieces begin and end at full minutes."""
    return f"states-{_name(piece.begin)}-{_name(piece.end)}.parquet"


def _piece_of(path: Path) -> Piece | None:
    if not (match := _FILE.fullmatch(path.name)):
        return None
    try:
        begin, end = (
            int(dt.datetime.strptime(text, _CLOCK).replace(tzinfo=dt.UTC).timestamp())
            for text in match.groups()
        )
    except ValueError:
        return None
    return Piece(begin, end) if begin < end else None
