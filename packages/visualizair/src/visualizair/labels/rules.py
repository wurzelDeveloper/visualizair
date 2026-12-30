"""From the labels that touch a flight to the one value that counts for it, and how sure it is.

All times are whole milliseconds. A stretch ends 1 ms after its last position, so that one with a single position has a
length. A label never names a flight by its number, because another import counts the flights differently. So one label
can lie exactly on a flight, on a part of it, or on several flights.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field
from operator import attrgetter
from typing import Any

from .model import Label

# Shares are compared in whole numbers, so that every computer comes to the same result.
#: A label fits a flight if both have nine tenths in common of the time that they cover together ...
_FIT, _OF = 9, 10
#: ... or half of it, if both ends are so close, in milliseconds.
_NEAR_MS, _HALVES = 30_000, 2
#: Other values make a label unclear if they cover a tenth of the flight.
_TENTHS = 10

_newest_first = attrgetter("order")


@dataclass(slots=True)
class Verdict:
    """What counts for one flight and column. ``value`` is None if people differ or it is unclear."""

    value: Any
    #: one, agreed, decided, differ, unclear or rule
    agreement: str
    #: How many people have judged, and for how many of them nothing was on the screen that could influence them.
    people: int
    blind: int
    #: Whether the value comes only from labels that were made for a longer or shorter flight.
    carried: bool
    #: The labels of which the result was made, without those that take something back.
    counting: list[Label] = field(repr=False)

    @property
    def newest(self) -> Label:
        if len(self.counting) == 1:
            return self.counting[0]
        return max(self.counting, key=_newest_first)


#: How one voice stands to a flight: nothing, exactly this value, taken over from a longer or shorter flight, or unclear.
_NOTHING, _EXACT, _CARRIED, _UNCLEAR = range(4)


@dataclass(slots=True)
class _Voice:
    state: int
    same: Hashable
    #: The newest label that gives the value.
    label: Label | None
    counting: Sequence[Label]


_SILENT = _Voice(_NOTHING, None, None, ())


def fits(start: int, end: int, label_start: int, label_end: int) -> bool:
    """Whether the label was made for this flight, perhaps from another import with slightly other ends."""
    common = min(end, label_end) - max(start, label_start) + 1
    if common <= 0:
        return False
    together = max(end, label_end) - min(start, label_start) + 1
    if _OF * common >= _FIT * together:
        return True
    is_near = abs(start - label_start) <= _NEAR_MS and abs(end - label_end) <= _NEAR_MS
    return is_near and _HALVES * common >= together


def judge(start: int, end: int, labels: Sequence[Label], inherits: bool) -> Verdict | None:
    """``labels``: those that share time with the flight and are about the same aircraft, in any order. ``inherits``:
    whether a value also holds for a part of a flight. None if nobody has said anything that counts."""
    if len(labels) == 1 and labels[0].how not in ("rule", "decision"):  # most flights, so without the rest
        label = labels[0]
        if fits(start, end, label.start, label.end):
            return label.value is not None and _alone(label) or None
    labels = sorted(labels, key=_newest_first, reverse=True)
    voices: dict[str, list[Label]] = {}
    decisions, rules = [], []
    for label in labels:
        if label.how == "decision":
            decisions.append(label)
        elif label.how == "rule":
            rules.append(label)
        else:
            voices.setdefault(label.by, []).append(label)
    said = {by: _voice(start, end, own, inherits) for by, own in voices.items()}
    said = {by: voice for by, voice in said.items() if voice.state != _NOTHING}
    decision = _voice(start, end, decisions, inherits) if decisions else _SILENT
    if said or decision.state != _NOTHING:
        return _of_people(said, decision)
    rule = _voice(start, end, rules, inherits) if rules else _SILENT
    if rule.state == _NOTHING:
        return None
    if rule.state == _UNCLEAR:
        return Verdict(None, "unclear", 0, 0, False, list(rule.counting))
    return Verdict(rule.label.value, "rule", 0, 0, rule.state == _CARRIED, list(rule.counting))


def _alone(label: Label) -> Verdict:
    return Verdict(label.value, "one", 1, int(label.blind), False, [label])


def _of_people(said: dict[str, _Voice], decision: _Voice) -> Verdict:
    counting: dict[str, list[Label]] = {by: list(voice.counting) for by, voice in said.items()}
    for label in decision.counting:
        counting.setdefault(label.by, []).append(label)
    everything = [label for labels in counting.values() for label in labels]

    def verdict(agreement: str, given: _Voice | None = None, carried: bool = False) -> Verdict:
        blind = sum(all(label.blind for label in labels) for labels in counting.values())
        value = given.label.value if given else None
        return Verdict(value, agreement, len(counting), blind, carried, everything)

    def is_exact(same: Hashable) -> int:
        return sum(voice.state == _EXACT and voice.same == same for voice in said.values())

    if decision.state == _UNCLEAR:
        return verdict("unclear")
    if decision.state != _NOTHING:
        over = {id for label in decision.counting for id in label.over}
        for voice in said.values():
            if any(label.same != decision.same and label.id not in over for label in voice.counting):
                return verdict("differ")
        carried = decision.state == _CARRIED and not is_exact(decision.same)
        return verdict("decided", decision, carried)
    if any(voice.state == _UNCLEAR for voice in said.values()):
        return verdict("unclear")
    # The newest one gives the value, because values that mean the same can be written in different ways.
    given = max(said.values(), key=lambda voice: voice.label.order)
    if any(voice.same != given.same for voice in said.values()):
        return verdict("differ")
    exact = is_exact(given.same)
    return verdict("agreed" if exact > 1 else "one", given, exact == 0)


def _voice(start: int, end: int, labels: Sequence[Label], inherits: bool) -> _Voice:
    """What one person says about the flight. ``labels``: newest first. At every moment the newest one counts."""
    first = labels[0]
    if fits(start, end, first.start, first.end):
        return _SILENT if first.value is None else _Voice(_EXACT, first.same, first, (first,))
    length = end + 1 - start
    free = [(start, end + 1)]
    share: dict[Hashable, int] = {}
    counting: list[Label] = []
    fitting = None
    for label in labels:
        got, left = 0, []
        for begin, until in free:
            low, high = max(begin, label.start), min(until, label.end + 1)
            if low >= high:
                left.append((begin, until))
                continue
            got += high - low
            if begin < low:
                left.append((begin, low))
            if high < until:
                left.append((high, until))
        if fits(start, end, label.start, label.end):
            fitting = label  # what is older lies below it, or is too short to matter
            break
        free = left
        if got:
            share[label.same] = share.get(label.same, 0) + got
            counting.append(label)
        if not free:
            break
    with_value = [label for label in counting if label.value is not None]
    if fitting is not None:
        others = sum(time for same, time in share.items() if same != fitting.same)
        if fitting.value is not None:
            with_value.append(fitting)
        if _TENTHS * others >= length:
            return _Voice(_UNCLEAR, None, None, with_value or (fitting,))
        if fitting.value is None:
            return _SILENT
        return _Voice(_EXACT, fitting.same, fitting, with_value)
    share.pop(None, None)
    total = sum(share.values())
    if _HALVES * total < length:
        return _SILENT
    most = max(share, key=share.__getitem__)
    if inherits and _HALVES * share[most] >= length and _TENTHS * (total - share[most]) < length:
        label = next(label for label in with_value if label.same == most)
        return _Voice(_CARRIED, most, label, with_value)
    return _Voice(_UNCLEAR, None, None, with_value)
