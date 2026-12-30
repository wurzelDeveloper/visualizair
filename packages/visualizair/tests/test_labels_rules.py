"""What counts for a flight: the examples that were agreed on, and random cases against a second, slow way to say the same."""

import random

import pytest
from label_lines import RULES, T0_MS, label, label_line, ms

from visualizair.labels.rules import fits, judge

S = 1 / 60


def said(flight, *labels, inherits=True, **values):
    """``labels``: value, start, end, and more as in ``label_line``. A later one is newer."""
    made = []
    for number, given in enumerate(labels, 1):
        value, start, end, *more = given
        fields = {"id": f"l{number}", "at": number} | (more[0] if more else {})
        made.append(label(label_line(value, start, end, **fields)))
    random.Random(1).shuffle(made)
    found = judge(ms(flight[0]), ms(flight[1]), made, inherits)
    return found and (found.value, found.agreement, found.people, found.carried)


A, B, C, D = ({"by": by} for by in "abcd")
RULE = {"by": "x", "how": "rule"}
VFR_AB = [("vfr", 0, 60, A), ("ifr", 0, 60, B)]
DECIDED = [*VFR_AB, ("vfr", 0, 60, C | {"how": "decision", "over": ["l1", "l2"]})]


@pytest.mark.parametrize(
    ("flight", "labels", "expected"),
    [
        *(((*f,), [("vfr", 0, 120), (None, 0.4, 120.3)], None) for f in ((0, 120), (0, 60), (60, 120))),
        ((0, 120), [("vfr", 0, 120), ("ifr", 0.4, 120.3)], ("ifr", "one", 1, False)),
        ((0, 60), [("vfr", 0, 120), ("ifr", 0.4, 120.3)], ("ifr", "one", 1, True)),
        ((60, 120), [("vfr", 0, 120), ("ifr", 0.4, 120.3)], ("ifr", "one", 1, True)),
        ((0, 120), [("vfr", 0, 120), ("ifr", 0, 60)], (None, "unclear", 1, False)),
        ((0, 60), [("vfr", 0, 120), ("ifr", 0, 60)], ("ifr", "one", 1, False)),
        ((0, 100), [("vfr", 0, 45), ("ifr", 50, 95)], (None, "unclear", 1, False)),
        ((0, 480), [("vfr", 0, 20)], None),
        ((0, 20), [("vfr", 0, 480)], ("vfr", "one", 1, True)),
        ((5, 5), [("vfr", 5, 5)], ("vfr", "one", 1, False)),
        ((0, 20 * S), [("vfr", 0, 25 * S)], ("vfr", "one", 1, False)),
        ((21 * S, 41 * S), [("vfr", 0, 25 * S)], None),
        ((0, 60), VFR_AB, (None, "differ", 2, False)),
        ((0, 60), DECIDED, ("vfr", "decided", 3, False)),
        ((0, 60), [*DECIDED, ("vfr", 0, 60, A)], ("vfr", "decided", 3, False)),
        ((0, 60), [*DECIDED, ("ifr", 0, 60, D | {"at": 0})], (None, "differ", 4, False)),
        ((0, 60), [*DECIDED, (None, 0, 60, C | {"how": "decision", "over": []})], (None, "differ", 2, False)),
        ((0, 60), [("vfr", 0, 60, A), ("vfr", 0, 60, B)], ("vfr", "agreed", 2, False)),
        ((0, 60), [("vfr", 0, 120, A), ("vfr", 0, 60, B)], ("vfr", "one", 2, False)),
        ((0, 60), [("vfr", 0, 60, RULE), ("vfr", 0, 60, A)], ("vfr", "one", 1, False)),
        ((0, 60), [("ifr", 0, 60, RULE), ("vfr", 0, 60, A)], ("vfr", "one", 1, False)),
        ((0, 60), [("vfr", 0, 60, RULE)], ("vfr", "rule", 0, False)),
        ((0, 60), [("vfr", 0, 60, RULE), (None, 0, 60, A)], ("vfr", "rule", 0, False)),
        ((0, 60), [("vfr", 0, 60, A), (None, 0, 60, A)], None),
    ],
)
def test_the_examples_that_were_agreed_on(flight, labels, expected):
    assert said(flight, *labels) == expected


def test_what_does_not_hold_for_a_piece_is_unclear_there():
    assert said((0, 60), ("vfr", 0, 120), inherits=False) == (None, "unclear", 1, False)
    assert said((0, 60), ("vfr", 0, 60), inherits=False) == ("vfr", "one", 1, False)


def test_an_exact_label_makes_a_decision_more_than_carried():
    decision = ("vfr", 0, 120, C | {"how": "decision", "over": []})
    assert said((0, 60), decision) == ("vfr", "decided", 1, True)
    assert said((0, 60), decision, ("vfr", 0, 60, A)) == ("vfr", "decided", 2, False)


def test_blind_are_those_whose_labels_were_all_given_without_seeing_others():
    seen = {"seen": ["others"], "how": "check"}
    labels = [label_line("vfr", id="1", by="a"), label_line("vfr", id="2", by="b", **seen)]
    labels.append(label_line("vfr", id="3", by="c", seen=None, how="import"))
    found = judge(ms(0), ms(60), [label(line) for line in labels], True)
    assert (found.people, found.blind, found.agreement) == (3, 1, "agreed")


def test_what_fits():
    minute = 60_000
    assert fits(0, 100 * minute, 5 * minute, 95 * minute)
    assert not fits(0, 100 * minute, 5 * minute + 1, 95 * minute - 1)
    assert fits(0, minute, 30_000, minute) and not fits(0, minute + 2, 30_001, minute + 2)
    assert not fits(0, minute, minute + 1, 2 * minute)
    assert not fits(0, 20 * minute, 0, 40 * minute)


# --- Against a second way ----------------------------------------------------------------------------------------


def slow(start, end, labels, inherits):
    """The rules as they are written down, moment by moment."""

    def voice(own):
        own = sorted(own, key=lambda x: x.order, reverse=True)
        edges = sorted({start, end + 1, *(e for x in own for e in (x.start, x.end + 1) if start < e <= end)})
        time, counted = {}, set()
        fitting = next((x for x in own if fits(start, end, x.start, x.end)), None)
        if fitting and all(
            any(x.start <= a and x.end + 1 >= b and x.order > fitting.order for x in own)
            for a, b in zip(edges, edges[1:], strict=False)
        ):
            fitting = None  # newer ones lie over all of it, so it counts at no moment
        for a, b in zip(edges, edges[1:], strict=False):
            if top := next((x for x in own if x.start <= a and x.end + 1 >= b), None):
                time[top.same] = time.get(top.same, 0) + b - a
                counted.add(top.id)
        length = end + 1 - start
        if fitting:
            newer = [x for x in own if x.order > fitting.order]
            others = 0
            for a, b in zip(edges, edges[1:], strict=False):
                top = next((x for x in newer if x.start <= a and x.end + 1 >= b), None)
                others += (b - a) * (top is not None and top.same != fitting.same)
            if others * 10 >= length:
                return "unclear", None
            return ("exact", fitting.same) if fitting.same is not None else ("nothing", None)
        time.pop(None, None)
        if 2 * sum(time.values()) < length:
            return "nothing", None
        best = max(time, key=time.get)
        if inherits and 2 * time[best] >= length and 10 * (sum(time.values()) - time[best]) < length:
            return "carried", best
        return "unclear", None

    labels = [x for x in labels if x.start <= end and x.end >= start]
    people = {x.by for x in labels if x.how in ("hand", "check", "import")}
    said = {
        by: voice([x for x in labels if x.by == by and x.how in ("hand", "check", "import")]) for by in people
    }
    said = {by: found for by, found in said.items() if found[0] != "nothing"}
    values = {value for _, value in said.values()}
    if any(state == "unclear" for state, _ in said.values()):
        return None, "unclear"
    if len(values) > 1:
        return None, "differ"
    if values:
        return values.pop(), "agreed" if sum(state == "exact" for state, _ in said.values()) > 1 else "one"
    rules = [x for x in labels if x.how == "rule"]
    state, value = voice(rules) if rules else ("nothing", None)
    return {"nothing": None, "unclear": (None, "unclear")}.get(state, (value, "rule"))


@pytest.mark.parametrize("inherits", [True, False])
def test_random_labels_mean_the_same_in_a_second_way(inherits):
    r = random.Random(7)
    results = {}
    for _ in range(6000):
        scale = r.choice([1, 0.1, 20])
        flight = sorted(r.choice([0, 1, 2, 5, 9, 10, 11]) * scale for _ in range(2))
        labels = []
        for number in range(r.randrange(1, 7)):
            start, end = sorted(r.choice([0, 0.9, 1, 2, 5, 9, 10, 11, 12]) * scale for _ in range(2))
            fields = {"by": r.choice("ab"), "how": r.choice(["hand", "import", "rule"]), "at": r.randrange(4)}
            labels.append(
                label(label_line(r.choice(["vfr", "ifr", None]), start, end, id=f"l{number}", **fields))
            )
        start, end = map(ms, flight)
        near = [x for x in labels if x.start <= end and x.end >= start]
        found = judge(start, end, near, inherits) if near else None
        expected = slow(start, end, labels, inherits)
        assert (found and (found.value, found.agreement)) == expected, (
            flight,
            [x.subject[3:] for x in labels],
        )
        assert not found or found.carried <= (found.value is not None)
        results[expected and expected[1]] = results.get(expected and expected[1], 0) + 1
    assert (
        results.keys() == {None, "unclear", "differ", "one", "agreed", "rule"} and min(results.values()) > 10
    )


def test_times_are_compared_in_whole_milliseconds():
    line = label_line("vfr", 0, 1, id="x")
    line["start"], line["end"] = "2026-05-28T20:26:40.1239999Z", "2026-05-28T22:26:41.5+02:00"
    found = label(line, RULES)
    assert (found.start - T0_MS, found.end - T0_MS) == (123, 1500)
