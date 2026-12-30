"""Labels and the flights of one recording: which labels touch which flight, and the table that filters, analyses and exports
use."""

from __future__ import annotations

import threading
from bisect import bisect_right
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from ..dataset import Dataset, version_of
from ..plugins.tables import Column, Table
from .content import Index, OtherKey, other_key
from .model import INHERITED, Label, LabelColumn, LabelError, moment_of, without_pauses
from .rules import Verdict, fits, judge

#: So many recordings are remembered. A notebook may compare a few.
_RECORDINGS = 4
_VALUE_TYPES = {"yesno": pa.bool_(), "number": pa.float64()}


class _Spans:
    """Flights of one aircraft, for finding those that share time with a label."""

    __slots__ = ("flights", "starts", "reach")

    def __init__(self, flights: list[int], start: list[int], end: list[int]):
        self.flights = flights
        self.starts = [start[flight] for flight in flights]
        #: The latest end of this one and all before it. They can overlap if the recording has no addresses.
        self.reach: list[int] = []
        latest = 0
        for flight in flights:
            latest = max(latest, end[flight])
            self.reach.append(latest)

    def touching(self, start: int, end: int, ends: list[int]) -> list[int]:
        found = []
        at = bisect_right(self.starts, end) - 1
        while at >= 0 and self.reach[at] >= start:
            if ends[self.flights[at]] >= start:
                found.append(self.flights[at])
            at -= 1
        return found


class Flights:
    """Who flew when, as plain lists. A flight is its place in them, from 0 on, in order of time."""

    def __init__(self, dataset: Dataset):
        rows = dataset.sql(
            'SELECT flight_id, icao24, track_key, callsign, epoch_ms(start) AS s, epoch_ms("end") AS e FROM flights ORDER BY s, e'
        ).to_arrow_table()
        columns = [column.to_pylist() for column in rows.columns]
        self.id: list[int] = columns[0]
        self.aircraft: list[str | None] = [address and address.lower() for address in columns[1]]
        self.track: list[str | None] = columns[2]
        self.callsign: list[str | None] = [callsign or None for callsign in columns[3]]
        self.start: list[int] = columns[4]
        self.end: list[int] = columns[5]
        self._place = {id: place for place, id in enumerate(self.id)}
        self._by_aircraft: dict[str, list[int]] = {}
        self._others: dict[OtherKey, list[int]] = {}
        for place, address in enumerate(self.aircraft):
            if address is not None:
                self._by_aircraft.setdefault(address, []).append(place)
            elif key := other_key(self.callsign[place], self.track[place]):
                self._others.setdefault(key, []).append(place)
        self._addressed: dict[OtherKey, list[int]] | None = None
        self._spans: dict[tuple[str, Any], _Spans] = {}

    def __len__(self) -> int:
        return len(self.id)

    def place(self, id: int) -> int:
        try:
            return self._place[id]
        except (KeyError, TypeError):
            raise LabelError(f"There is no flight {id!r} in this recording") from None

    def subject(self, flight: int) -> tuple[str | None, str | None, str | None, int, int]:
        return (
            *(self.aircraft[flight], self.track[flight], self.callsign[flight]),
            *(self.start[flight], self.end[flight]),
        )

    def touched(self, label: Label) -> Iterator[tuple[int, bool]]:
        """The flights that share time with the label and can be the one it was made for, and whether the address says so.

        Without an address on one side the callsign has to be the same, and without any callsign the track key."""
        if label.aircraft is not None:
            for flight in self.of_aircraft(label.aircraft, (label,)):
                yield flight[0], True
        yield from ((flight, False) for flight in self._unsure(label))

    def of_aircraft(self, address: str, labels: Iterable[Label]) -> Iterator[tuple[int, Label]]:
        """All flights and labels of one aircraft that share time."""
        if spans := self._spans_of("aircraft", address, self._by_aircraft):
            for label in labels:
                for flight in spans.touching(label.start, label.end, self.end):
                    yield flight, label

    def _unsure(self, label: Label) -> Iterator[int]:
        if not self._others and label.aircraft is not None:
            return
        if (key := other_key(label.callsign, label.track)) is None:
            return
        if spans := self._spans_of("other", key, self._others):
            yield from spans.touching(label.start, label.end, self.end)
        if label.aircraft is None and (spans := self._spans_of("addressed", key, self._with_address())):
            yield from spans.touching(label.start, label.end, self.end)

    def unsure(self, index: Index) -> Iterator[tuple[int, Label]]:
        """Flights and the labels that were made for them, where one of the two has no address."""
        for label in index if self._others else index.without_address():
            for flight in self._unsure(label):
                if self.fits(flight, label):
                    yield flight, label

    def _spans_of(self, what: str, key: Any, known: dict[Any, list[int]]) -> _Spans | None:
        if (spans := self._spans.get((what, key))) is None and key in known:
            spans = self._spans[what, key] = _Spans(known[key], self.start, self.end)
        return spans

    def _with_address(self) -> dict[OtherKey, list[int]]:
        if self._addressed is None:
            found: dict[OtherKey, list[int]] = {}
            for flight, address in enumerate(self.aircraft):
                key = other_key(self.callsign[flight], self.track[flight])
                if address is not None and key:
                    found.setdefault(key, []).append(flight)
            self._addressed = found
        return self._addressed

    def fits(self, flight: int, label: Label) -> bool:
        return fits(self.start[flight], self.end[flight], label.start, label.end)

    def labels_at(self, flight: int, index: Index) -> list[Label]:
        """The other way round: those that count for one flight. Without an address only those that were made for it."""
        start, end, address = self.start[flight], self.end[flight], self.aircraft[flight]
        found = []
        if address is not None:
            found = [
                label
                for label in index.by_aircraft.get(address, ())
                if label.start <= end and label.end >= start
            ]
        if key := other_key(self.callsign[flight], self.track[flight]):
            unsure = [*index.others.get(key, ()), *(index.addressed(key) if address is None else ())]
            found += [label for label in unsure if self.fits(flight, label)]
        return found


_flights: OrderedDict[tuple[str, str], Flights] = OrderedDict()
_lock = threading.Lock()


def flights_of(dataset: Dataset) -> Flights:
    """Remembered, because reading them takes a moment."""
    if dataset.version is None:
        return Flights(dataset)
    key = (str(dataset.path), dataset.version)
    with _lock:
        if (found := _flights.get(key)) is None:
            found = Flights(dataset)
            if version_of(dataset.path) != dataset.version:
                # The numbers of other flights, and a label stays for ever.
                raise LabelError(f"The recording {dataset.path} was replaced. Open it again")
            _flights[key] = found
        _flights.move_to_end(key)
        while len(_flights) > _RECORDINGS:
            _flights.popitem(last=False)
    return found


# --- The table --------------------------------------------------------------------------------------------------


@without_pauses()
def verdicts(column: LabelColumn, index: Index, flights: Flights) -> dict[int, Verdict]:
    """For all flights about which somebody has said something that counts."""
    near: dict[int, list[Label]] = {}
    for address, labels in index.by_aircraft.items():
        for flight, label in flights.of_aircraft(address, labels):
            near.setdefault(flight, []).append(label)
    for flight, label in flights.unsure(index):
        near.setdefault(flight, []).append(label)
    inherits = column.kind in INHERITED
    start, end = flights.start, flights.end
    found = {}
    for flight, labels in near.items():
        if verdict := judge(start[flight], end[flight], labels, inherits):
            found[flight] = verdict
    return found


def verdict_of(column: LabelColumn, index: Index, flights: Flights, flight: int) -> Verdict | None:
    labels = flights.labels_at(flight, index)
    if not labels:
        return None
    return judge(flights.start[flight], flights.end[flight], labels, column.kind in INHERITED)


def schema_of(column: LabelColumn | None = None) -> pa.Schema:
    return pa.schema(
        [
            ("flight_id", pa.int64()),
            ("value", _VALUE_TYPES.get(column.kind if column else "", pa.string())),
            ("place", pa.int32()),
            ("agreement", pa.string()),
            ("people", pa.int32()),
            ("blind", pa.int32()),
            ("carried", pa.bool_()),
            ("how", pa.string()),
            ("labelled_at", pa.timestamp("us", "UTC")),
        ]
    )


def rows_of(column: LabelColumn, flight_id: int, verdict: Verdict) -> list[dict[str, Any]]:
    """Of ``choices`` one row for each value, of all others one."""
    newest = verdict.newest
    values: Sequence[Any] = [verdict.value]
    if column.kind == "choices" and verdict.value is not None:
        values = values_in_order(column, verdict.value)
    elif column.kind == "number" and verdict.value is not None:
        values = [float(verdict.value)]
    elif column.kind == "text" and verdict.value is not None:
        values = [verdict.value.strip()]
    return [
        {
            "flight_id": flight_id,
            "value": value,
            "place": place if column.kind == "choices" and value is not None else None,
            "agreement": verdict.agreement,
            "people": verdict.people,
            "blind": verdict.blind,
            "carried": verdict.carried,
            "how": newest.how,
            "labelled_at": moment_of(newest.at),
        }
        for place, value in enumerate(values, 1)
    ]


def values_in_order(column: LabelColumn, values: Iterable[str]) -> list[str]:
    """As given if the order counts, else in that of the column, so that the same values look the same."""
    return (
        list(values) if column.ordered else [value.id for value in column.values if value.id in set(values)]
    )


@without_pauses()
def arrow_of(column: LabelColumn, found: dict[int, Verdict], flights: Flights) -> pa.Table:
    """Sorted by ``flight_id``. Column after column, because for a hundred thousand flights a dictionary for each row would
    take a second."""
    schema = schema_of(column)
    ordered = sorted(found.items(), key=lambda item: flights.id[item[0]])
    if column.kind == "choices":
        rows = [row for flight, verdict in ordered for row in rows_of(column, flights.id[flight], verdict)]
        return pa.Table.from_pylist(rows, schema=schema)
    all, newest = [verdict for _, verdict in ordered], [verdict.newest for _, verdict in ordered]
    values = [verdict.value for verdict in all]
    if column.kind == "text":
        values = [value and value.strip() for value in values]
    elif column.kind == "number":  # Arrow refuses whole numbers that a decimal one cannot say exactly
        values = [None if value is None else float(value) for value in values]
    columns = [
        [flights.id[flight] for flight, _ in ordered],
        values,
        [None] * len(all),
        [verdict.agreement for verdict in all],
        [verdict.people for verdict in all],
        [verdict.blind for verdict in all],
        [verdict.carried for verdict in all],
        [label.how for label in newest],
        [label.at for label in newest],
    ]
    return pa.table(
        [pa.array(values, type) for values, type in zip(columns, schema.types, strict=True)], schema=schema
    )


def patched(arrow: pa.Table, ids: Sequence[int], rows: list[dict[str, Any]]) -> pa.Table:
    """The table with new rows for these flights. The old one stays as it is for whoever reads it."""
    others = arrow.filter(pc.invert(pc.is_in(arrow["flight_id"], pa.array(ids, pa.int64()))))
    if not rows:
        return others
    new = pa.concat_tables([others, pa.Table.from_pylist(rows, schema=arrow.schema)]).combine_chunks()
    return new.take(pc.sort_indices(new, [("flight_id", "ascending"), ("place", "ascending")]))


def table_of(name: str, column: LabelColumn | None, arrow: pa.Table) -> Table:
    """With titles for people. The name is only for messages."""
    title = column.title if column else name
    return Table("labels", arrow).describe(
        title,
        flight_id=Column("Flight"),
        value=Column(title, column.unit if column else ""),
        place=Column("Place", decimals=0),
        agreement=Column("Agreement"),
        people=Column("People", decimals=0),
        blind=Column("Without influence", decimals=0),
        carried=Column("From a longer or shorter flight"),
        how=Column("Given by"),
        labelled_at=Column("Labelled"),
    )
