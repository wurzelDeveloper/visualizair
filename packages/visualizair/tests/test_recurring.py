"""Weekdays and hours: the cases that the page has too, the SQL condition, and the filters that use them."""

import datetime as dt
import json
from pathlib import Path

import duckdb
import pytest
from conftest import T0, track

import visualizair as vz
from visualizair.plugins import Context, ParameterError, Scope
from visualizair.plugins.recurring import Recurring

CASES = json.loads((Path(__file__).parent / "recurring_cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_periods(case):
    recurring = Recurring.from_page(case["recurring"])
    assert [list(period) for period in recurring.periods(case["start"], case["end"])] == case["periods"]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_condition_in_sql_says_the_same(case):
    """At every minute of the recording, and a microsecond around the limits."""
    start, end = case["start"], case["end"]
    condition = Recurring.from_page(case["recurring"]).condition("make_timestamptz(t)", start, end)
    limits = [
        moment * 1_000_000 + near for period in case["periods"] for moment in period for near in (-1, 0)
    ]
    moments = [*range(start * 1_000_000, end * 1_000_000 + 1, 60_000_000), *limits]
    moments = sorted({moment for moment in moments if start * 1_000_000 <= moment <= end * 1_000_000})
    found = duckdb.execute(
        f"SELECT t, {condition} FROM (SELECT unnest($1::BIGINT[]) AS t) ORDER BY t", [moments]
    ).fetchall()
    expected = [any(a * 1_000_000 <= t < b * 1_000_000 for a, b in case["periods"]) for t in moments]
    assert found == list(zip(moments, expected, strict=True))


def test_the_cases_are_what_they_say():
    """The file is made by a program; these few are checked by hand against the calendar."""
    cases = {case["name"]: case for case in CASES}

    def texts(name):
        return [
            tuple(dt.datetime.fromtimestamp(moment, dt.UTC).strftime("%d %H:%M") for moment in period)
            for period in cases[name]["periods"]
        ]

    assert texts("weekday mornings in Hamburg, a summer week")[:3] == [
        ("10 04:00", "10 07:00"),  # a Thursday
        ("11 04:00", "11 07:00"),
        ("14 04:00", "14 07:00"),
    ]
    assert texts("summer time begins: from a time that does not exist, so from 03:00")[1] == (
        "30 01:00",
        "30 03:00",
    )
    assert texts("summer time ends: the hour that occurs twice")[1] == ("26 00:00", "26 02:00")
    assert texts("half an hour: India")[0] == ("10 00:30", "10 03:30")


def test_hours_that_follow_each_other_share_out_the_day():
    """Also in the nights in which the clock is changed: no moment is in two of them or in none."""
    for day in ("2025-03-30", "2025-10-26"):
        first = dt.datetime.fromisoformat(f"{day}T00:00+00:00").timestamp()
        total = 0
        for hour in range(24):
            recurring = Recurring(start=hour * 3600, end=(hour + 1) * 3600, zone="Europe/Berlin")
            total += sum(
                min(end, first + 86_400) - max(start, first)
                for start, end in recurring.periods(first, first + 86_400)
                if start < first + 86_400
            )
        assert total == 86_400


@pytest.mark.parametrize(
    ("given", "text"),
    [
        ({"days": "Mon-Fri", "start": "06:00", "end": "09:00", "zone": "Europe/Berlin"}, "Mon to Fri, 06:00 to 09:00 Europe/Berlin"),
        ({"days": ["Sat", "Sunday"]}, "Sat, Sun, all day UTC"),
        ({"days": "fri-mon", "start": "22:00", "end": "6:00"}, "Fri to Mon, 22:00 to 06:00 UTC"),
        ({"days": [0, 2, 3, 4], "start": dt.time(6), "end": 86_400}, "Mon, Wed to Fri, 06:00 to 24:00 UTC"),
        ({"days": range(7), "start": 30}, "Every day, 00:00:30 to 24:00 UTC"),
        ({"days": 3}, "Thu, all day UTC"),
    ],
)  # fmt: skip
def test_in_words(given, text):
    recurring = Recurring(**given)
    assert str(recurring) == text
    assert Recurring.from_page(json.loads(json.dumps(recurring.answer()))) == recurring


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"days": "Mon-Fry"}, "'Fry' is not a day"),
        ({"days": [7]}, "7 is not a day"),
        ({"days": [True]}, "True is not a day"),
        ({"days": []}, "at least one day"),
        ({"start": "6"}, "start needs a time of the day"),
        ({"start": "24:00"}, "start needs a time of the day from 00:00 to 23:59:59"),
        ({"end": "24:01"}, "end needs a time"),
        ({"end": 1.5}, "end needs a time"),
        ({"end": "06:60"}, "end needs a time"),
        ({"zone": "Berlin"}, '"Berlin" is not a time zone'),
        ({"zone": "europe/berlin"}, 'did you mean "Europe/Berlin"'),
        *[
            ({"zone": zone}, "is not a time zone")
            for zone in ("right/Europe/Berlin", "posix/UTC", "localtime", "Europe", "../UTC", "", None)
        ],
    ],
)
def test_mistakes_are_explained(given, message):
    with pytest.raises(ParameterError, match=message):
        Recurring(**given)


# --- As a filter --------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    """Three days, Friday to Sunday: one flight each from 09:55 to 10:05 UTC, and one from 23:55 to 00:05."""
    from conftest import write_points

    rows = []
    for day in range(3):
        morning = T0 + dt.timedelta(days=day, minutes=-5)
        rows += track(f"aa{day}", morning, 600, lat=50 + day, altitude=1000 + 100 * day)
        rows += track(f"bb{day}", morning + dt.timedelta(hours=14), 600, lat=40 + day)
    folder = tmp_path_factory.mktemp("recurring")
    return vz.import_tracks(write_points(folder / "day.synthetic", rows), folder / "dataset")


def test_only_the_rows_inside_count(ds):
    scope = Scope(recurring=Recurring("Fri,Sun", "10:00", "11:00"))
    with Context(ds, scope) as ctx:
        assert ctx.flights == 2
        assert [row[0] for row in ctx.sql("SELECT track_key FROM scoped_flights ORDER BY 1").fetchall()] == [
            "aa0",
            "aa2",
        ]
        for view in ("scoped_points", "scoped_points_5s", "scoped_points_30s"):
            first, last, rows = ctx.sql(
                f"SELECT min(strftime(timestamp, '%H:%M:%S')), max(strftime(timestamp, '%H:%M:%S')), count(*) FROM {view}"
            ).fetchall()[0]
            assert (first, last) == ("10:00:00", "10:05:00") and rows > 2
        assert ctx.sql("SELECT count(*) FROM scoped_points").fetchall() == [(2 * 301,)]
        times = ctx.sql('SELECT start, "end" FROM scoped_times ORDER BY start').fetchall()
    # Cut at the recording, which goes from Friday 09:55 to Monday 00:05.
    hour = dt.timedelta(hours=1)
    assert times == [(T0, T0 + hour), (T0 + 48 * hour, T0 + 49 * hour)]


def test_the_end_does_not_belong_to_it(ds):
    with Context(ds, Scope(recurring=Recurring(start="09:00", end="10:00"))) as ctx:
        last = ctx.sql("SELECT max(strftime(timestamp, '%H:%M:%S')) FROM scoped_points").fetchall()
        assert last == [("09:59:59",)]
    with Context(ds, Scope(recurring=Recurring(start="10:05", end="10:06"))) as ctx:
        assert ctx.flights == 3  # their very last row


def test_with_a_time_window_and_over_midnight(ds):
    scope = Scope(start="2026-05-02", recurring=Recurring("Fri", "22:00", "02:00"))
    with Context(ds, scope) as ctx:
        found = ctx.sql("SELECT min(timestamp), max(timestamp) FROM scoped_points").fetchall()
        times = ctx.sql("FROM scoped_times").fetchall()
    midnight = dt.datetime(2026, 5, 2, tzinfo=dt.UTC)
    assert found == [(midnight, midnight + dt.timedelta(minutes=5))]
    assert times == [(midnight, midnight + dt.timedelta(hours=2))]


@pytest.mark.parametrize(
    "window", [{}, {"start": T0, "end": T0 + dt.timedelta(days=1)}, {"altitude_min_m": 1050}]
)
def test_scoped_times_hold_the_same_rows_as_the_views(ds, window):
    for recurring in (None, Recurring(start="09:58", end="10:02"), Recurring("Sat")):
        with Context(ds, Scope(recurring=recurring, **window)) as ctx:
            low = window.get("altitude_min_m", 0)
            joined = ctx.sql(
                """SELECT count(*) FROM points JOIN scoped_times ON timestamp >= start AND timestamp < "end"
                WHERE altitude_m >= $low""",
                low=low,
            ).fetchall()
            assert joined == ctx.sql("SELECT count(*) FROM scoped_points").fetchall() != [(0,)]


def test_nothing_inside(ds):
    with Context(ds, Scope(recurring=Recurring("Wed"))) as ctx:
        assert ctx.flights == 0
        assert ctx.sql("SELECT count(*) FROM scoped_points_5s").fetchall() == [(0,)]
        assert ctx.sql("SELECT count(*) FROM scoped_times").fetchall() == [(0,)]


def test_from_the_page_and_back(ds):
    page = {"days": [4], "from": 36_000, "to": None, "zone": "UTC"}
    scope = Scope.from_page(ds, {"start": None, "recurring": page})
    assert scope == Scope(recurring=Recurring("Fri", "10:00"))
    assert scope.answer(1)["recurring"] == page
    assert Scope.from_page(ds, {"recurring": None}) == Scope() == Scope.from_page(ds, {})
    with pytest.raises(ParameterError, match="vz.Recurring"):
        Scope(recurring="Mon-Fri")
