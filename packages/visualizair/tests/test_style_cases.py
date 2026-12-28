"""Rules and colours of flights: the same cases as in web/sdk/test/style/cases.test.ts."""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pytest

from visualizair.style.domain import scale_index
from visualizair.style.flights import auto_opacity, flight_looks
from visualizair.style.match import matches, matches_text, plain

HERE = Path(__file__).parent
SHARED = json.loads((HERE / "style_cases.json").read_text("utf-8"))
CASES = SHARED["cases"]
DEFAULT = json.loads((HERE / "style_default.json").read_text("utf-8"))["dark"]


def style_of(case):
    scales = dict(DEFAULT["scales"])
    for name, changes in case.get("scales", {}).items():
        scales[name] = {**scales.get(name, scales["number"]), **changes}
    return {**DEFAULT, "scales": scales, "tracks": {**DEFAULT["tracks"], "opacity": 0.15, **case["tracks"]}}


def color_of(text):
    if text is None or text.startswith("#"):
        return text
    name, number = text.split()
    return DEFAULT["scales"][name]["colors"][int(number)]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_case(case):
    looks = flight_looks(style_of(case), case["flights"])
    assert [tuple(look) for look in looks] == [
        (color_of(color), opacity) for color, opacity in case["expected"]
    ]


@pytest.mark.parametrize(("flights", "opacity"), SHARED["auto_opacity"])
def test_automatic_opacity(flights, opacity):
    assert auto_opacity(flights) == pytest.approx(opacity, abs=1e-4)


@pytest.mark.parametrize("case", SHARED["scale_index"])
def test_colour_of_a_number(case):
    assert scale_index(case["value"], tuple(case["domain"]), case["log"]) == case["index"]


def test_dates_and_times_get_the_scale_for_moments():
    """A date is midnight UTC, and the colours are those of a time, not of any number."""
    days = [dt.date(2026, 4, 1), dt.date(2026, 4, 2), None]
    noons = [day and dt.datetime.combine(day, dt.time(12), dt.UTC) for day in days]
    time, number = DEFAULT["scales"]["time"], DEFAULT["scales"]["number"]
    scales = {**DEFAULT["scales"], "time": {**time, "colors": number["colors"][::-1]}}
    style = {**DEFAULT, "scales": scales, "tracks": {**DEFAULT["tracks"], "color": {"by": "seen"}}}
    for values in (days, noons):
        looks = flight_looks(style, [{"seen": value} for value in values])
        assert [look.color for look in looks] == [
            *(number["colors"][-1], number["colors"][0]),
            time["missing"],
        ]
    assert plain(days[0]) == dt.datetime(2026, 4, 1, tzinfo=dt.UTC).timestamp()


def test_values_from_other_libraries_are_plain_values():
    class NumpyLike:
        def __init__(self, value):
            self.value = value

        def item(self):
            return self.value

    assert plain(NumpyLike(5)) == 5
    assert plain(NumpyLike(float("nan"))) is None
    assert plain(Decimal("2.5")) == 2.5
    assert plain(float("inf")) is None
    assert plain(["a"]) is None
    noon = dt.datetime(2026, 9, 18, 12, tzinfo=dt.UTC)
    assert plain(noon) == plain(noon.replace(tzinfo=None)) == noon.timestamp()


def test_an_arrow_table_with_times_and_missing_values():
    start = dt.datetime(2026, 9, 18, tzinfo=dt.UTC)
    flights = pa.table(
        {
            "start": pa.array([start, None], pa.timestamp("us", "UTC")),
            "points": pa.array([5, None], pa.int64()),
        }
    )
    rule = {"when": {"start": {"min": start.timestamp()}, "points": 5}, "color": "#ff0000"}
    looks = flight_looks({**DEFAULT, "tracks": {**DEFAULT["tracks"], "rules": [rule]}}, flights)
    assert [look.color for look in looks] == ["#ff0000", None]


def test_a_nasty_pattern_ends_quickly():
    assert not matches_text("*a" * 50 + "b", "a" * 50_000)


def test_a_missing_value_matches_nothing():
    assert not any(matches(condition, None) for condition in ("*", 0, False, {"max": 9}, ["*", 0]))
