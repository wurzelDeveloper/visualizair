"""Votes on units, without files."""

from __future__ import annotations

from collections import Counter

import duckdb
import pytest

from visualizair.model import FT, KT
from visualizair.sources.units import choose_units, measured_unit, ratio_votes, step_votes


@pytest.fixture
def con():
    with duckdb.connect() as connection:
        yield connection


def altitudes(formula: str, rows: int = 100) -> str:
    return f"SELECT 'f' AS file, 'k' AS key, ({formula})::DOUBLE AS altitude FROM range({rows}) t(i)"


@pytest.mark.parametrize(
    ("formula", "unit"),
    [
        ("25 * i", "ft"),
        ("round(7.62 * i, 2)", "m"),
        ("(7.62 * i)::FLOAT", "m"),
        ("-25 * i", "ft"),
        ("100 * i", "ft"),  # old transponders
        ("25 * i + 3 * sin(i)", None),  # smoothed
        ("round(7.62 * i)", None),  # rounded to metres
        ("35000", None),  # constant: could be anything
        ("0", None),
    ],
)
def test_steps(con, formula, unit):
    votes = step_votes(con, altitudes(formula), ["altitude"])["f"]["altitude", "steps"]
    assert +votes == (Counter({unit: 1}) if unit else Counter())


def test_few_values_do_not_vote(con):
    assert not +step_votes(con, altitudes("25 * i", 15), ["altitude"])["f"]["altitude", "steps"]


@pytest.mark.parametrize("cadence", [1, 10, 60])
@pytest.mark.parametrize(
    ("alt", "rate", "speed", "expected"),
    [
        (1 / FT, 60 / FT, 1 / KT, ("ft", "ft/min", "kt")),
        (1, 1, 1, ("m", "m/s", "m/s")),
        (1 / FT, 1, 3.6, ("ft", "m/s", "km/h")),  # pyopensky rebuild() mixes like this
        (1, 60 / FT, 1, ("m", "ft/min", "m/s")),
    ],
)
def test_ratios(con, cadence, alt, rate, speed, expected):
    """An aircraft climbing with 7 m/s at 120 m/s, given in all kinds of units and at several cadences."""
    con.execute(
        f"""CREATE TABLE sample AS SELECT 'f' AS file, 'k' AS key, i * {cadence} * 1000000 AS time_us,
            40 + 120.0 * i * {cadence} / 111195 AS latitude, 5.0 AS longitude,
            (500 + 7 * i * {cadence}) * {alt} AS altitude, (550 + 7 * i * {cadence}) * {alt} AS geoaltitude,
            120e0 * {speed} AS groundspeed, 7e0 * {rate} AS vertical_rate FROM range(1200 // {cadence}) t(i)"""
    )
    votes = ratio_votes(con, "sample")["f"]
    assert +votes["altitude", "ratio"] == {expected[0]: 1}
    assert +votes["vertical_rate", "ratio"] == {expected[1]: 1}
    assert +votes["groundspeed", "ratio"] == {expected[2]: 1}
    assert +votes["geoaltitude", "ratio"] == {"same": 1}
    assert measured_unit("geoaltitude", votes, expected[0]).unit == expected[0]
    assert measured_unit("geoaltitude", votes).unit is None


def test_one_aircraft_in_other_steps_is_a_mixture():
    votes = {("altitude", "steps"): Counter(ft=300, m=1)}
    assert "300 in ft, 1 in m" in measured_unit("altitude", votes).conflict


def test_single_wrong_ratio_is_tolerated():
    assert measured_unit("groundspeed", {("groundspeed", "ratio"): Counter({"kt": 5, "m/s": 1})}).unit == "kt"
    assert measured_unit("groundspeed", {("groundspeed", "ratio"): Counter({"kt": 1, "m/s": 1})}).conflict
    assert measured_unit("groundspeed", {("groundspeed", "ratio"): Counter({"kt": 20, "m/s": 5})}).conflict


def test_tests_that_contradict_each_other_are_a_conflict():
    votes = {("altitude", "steps"): Counter(ft=9), ("altitude", "ratio"): Counter(m=9)}
    assert "steps of the values say ft, the movement says m" in measured_unit("altitude", votes).conflict


def test_choice():
    feet = {("altitude", "steps"): Counter(ft=9)}
    either = ("ft", "m")
    choose = lambda documented, votes, answer=None: choose_units("altitude", documented, votes, answer)  # noqa: E731

    assert choose({"a": ("ft",)}, {"a": feet})["a"].evidence.startswith("documented and measured")
    assert choose({"a": ("m",)}, {})["a"].unit == "m"  # documented, nothing speaks against it
    assert choose({"a": ("m",)}, {"a": feet})["a"].unit is None
    assert choose({"a": either}, {})["a"].unit is None
    assert choose({"a": ()}, {"a": feet})["a"].unit == "ft"
    assert choose({"a": either, "b": either}, {"a": feet})["b"].unit == "ft"
    assert choose({"a": either, "b": ()}, {"a": feet})["b"].unit is None  # another layout is no evidence
    assert choose({"a": ("m",)}, {"a": feet}, "m")["a"].unit == "m"
