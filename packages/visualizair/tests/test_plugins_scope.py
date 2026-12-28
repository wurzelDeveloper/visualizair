"""The views ``scoped_*`` against a plain calculation in Python over the stored files."""

import base64
import datetime as dt
import itertools
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import T0, track

import visualizair as vz
from visualizair.plugins import Context, ParameterError, Scope

FT = 0.3048
MIDNIGHT = T0.replace(hour=0) + dt.timedelta(days=1)


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    """Flights in the morning, over midnight and on the next day, with holes, wrong rows and missing altitudes."""
    from conftest import write_points

    rows = track("aa", callsign="AAA1", altitude=37_000 * FT)
    for row in rows[100:200]:
        row["altitude_m"] = None
    rows[300]["latitude"] += 2  # impossible: this row is no place on the map
    rows[400]["altitude_m"] = 40_000.0  # the place is right, the altitude is not
    climb = track("bb", MIDNIGHT - dt.timedelta(seconds=300), lat=50.0)
    for second, row in enumerate(climb):
        row["altitude_m"] = 1000 + 10.0 * second
    rows += climb
    rows += track("cc", MIDNIGHT + dt.timedelta(hours=8), lat=47.0, altitude=None)
    hole = track("dd", 3600, lat=45.0, altitude=2000.0)
    rows += hole[:60] + hole[360:]
    folder = tmp_path_factory.mktemp("scope")
    types = {"aa": "A320", "bb": "B738", "cc": "A320", "dd": "C172"}
    aircraft = [{"track_key": key, "typecode": typecode} for key, typecode in types.items()]
    file = write_points(folder / "day.synthetic", rows, aircraft=aircraft)
    return vz.import_tracks(file, folder / "dataset")


SCOPES = {
    "everything": {},
    "time": {"start": T0 + dt.timedelta(seconds=30), "end": T0 + dt.timedelta(seconds=500)},
    "from a stored moment to another": {
        "start": T0 + dt.timedelta(seconds=30),
        "end": T0 + dt.timedelta(seconds=90),
    },
    "over midnight": {"start": MIDNIGHT - dt.timedelta(seconds=5), "end": MIDNIGHT + dt.timedelta(seconds=5)},
    "one moment": {"start": MIDNIGHT, "end": MIDNIGHT},
    "in the hole of a flight": {
        "start": T0 + dt.timedelta(seconds=3700),
        "end": T0 + dt.timedelta(seconds=3900),
    },
    "exactly 37,000 ft": {"altitude_min_m": 37_000 * FT, "altitude_max_m": 37_000 * FT},
    "band": {"altitude_min_m": 1500, "altitude_max_m": 4000},
    "only above": {"altitude_min_m": 0},
    "only below": {"altitude_max_m": 100_000},
    "nothing": {"altitude_min_m": 90_000},
    "no flights": {"flights": []},
    "some flights": {"flights": [1, 3]},
    "all at once": {
        "start": MIDNIGHT - dt.timedelta(seconds=100),
        "altitude_max_m": 5000.0,
        "flights": [0, 1, 2],
    },
    # T0 is a Friday.
    "recurring": {"recurring": vz.Recurring("Fri", "10:01", "10:03")},
    "recurring in another zone": {"recurring": vz.Recurring("Fri", "12:01", "12:03", "Europe/Berlin")},
    "recurring over midnight": {"recurring": vz.Recurring("Fri", "23:58", "00:02")},
    "a whole day that recurs": {"recurring": vz.Recurring("Sat")},
    "recurring on days without data": {"recurring": vz.Recurring("Mon-Wed")},
    "recurring with other limits": {
        "recurring": vz.Recurring(None, "00:01", "10:05"),
        "start": MIDNIGHT + dt.timedelta(seconds=30),
        "altitude_max_m": 5000.0,
    },
}


@pytest.mark.parametrize("level", ["raw", "5s", "30s"])
@pytest.mark.parametrize("name", SCOPES)
def test_points_and_flights_as_calculated_by_hand(ds, name, level):
    given = dict(SCOPES[name])
    ids = sorted(pq.read_table(ds.path / "flights.parquet")["flight_id"].to_pylist())
    if "flights" in given:
        given["flights"] = [ids[index] for index in given["flights"]]
    expected = by_hand(ds, level, **given)
    in_raw = {row["flight_id"] for row in by_hand(ds, "raw", **given)}
    view = "scoped_points" if level == "raw" else f"scoped_points_{level}"
    with Context(ds, Scope(**given)) as ctx:
        found = ctx.sql(f"FROM {view} ORDER BY flight_id, timestamp").to_arrow_table().to_pylist()
        flights = ctx.sql("SELECT flight_id FROM scoped_flights ORDER BY 1").fetchall()
        assert ctx.flights == len(flights)
    keys = ("flight_id", "timestamp", "latitude", "altitude_m", "dt_s")
    assert [tuple(row[key] for key in keys) for row in found] == [
        tuple(row[key] for key in keys) for row in expected
    ]
    assert [flight for (flight,) in flights] == sorted(in_raw)
    for row in found:
        assert (row["altitude_ft"] is None) == (row["altitude_m"] is None)


def recurs(moment, recurring):
    """What the clock on the wall says."""
    wall = moment.astimezone(ZoneInfo(recurring.zone))
    seconds, day = wall.hour * 3600 + wall.minute * 60 + wall.second, wall.weekday()
    start, end = recurring.start or 0, 86400 if recurring.end is None else recurring.end
    days = range(7) if recurring.days is None else recurring.days
    if start < end:
        return start <= seconds < end and day in days
    return seconds >= start and day in days or seconds < end and (day - 1) % 7 in days


def by_hand(
    ds, level, start=None, end=None, altitude_min_m=None, altitude_max_m=None, flights=None, recurring=None
):
    rows = []
    for file in sorted((ds.path / "points").glob(f"day=*/{level}.parquet")):
        for row in pq.read_table(file).to_pylist():
            if not row.get("plausible", True) or (flights is not None and row["flight_id"] not in flights):
                continue
            if not row.get("altitude_plausible", True):
                row["altitude_m"] = None
            if (start and row["timestamp"] < start) or (end and row["timestamp"] > end):
                continue
            if recurring and not recurs(row["timestamp"], recurring):
                continue
            height = row["altitude_m"]
            limits = (altitude_min_m, altitude_max_m)
            if limits != (None, None):
                low, high = (
                    limit if limit is not None else other
                    for limit, other in zip(limits, (-1e9, 1e9), strict=True)
                )
                # The stored altitude has 32 bits.
                if height is None or not low - 0.02 <= height <= high + 0.02:
                    continue
            rows.append(row)
    return sorted(rows, key=lambda row: (row["flight_id"], row["timestamp"]))


def test_the_cases_differ(ds):
    """Otherwise the comparison above would prove little."""
    counts = {
        name: len(by_hand(ds, "raw", **given)) for name, given in SCOPES.items() if "flights" not in given
    }
    assert counts["everything"] == 600 + 601 + 601 + 60 + 241
    assert counts["one moment"] == 1
    assert counts["from a stored moment to another"] == 61
    assert counts["in the hole of a flight"] == counts["nothing"] == 0
    assert counts["recurring"] == counts["recurring in another zone"] == 120
    assert counts["recurring over midnight"] == 240
    assert counts["recurring on days without data"] == 0 < counts["recurring with other limits"]
    assert counts["exactly 37,000 ft"] == 600 - 100 - 1
    assert 0 < counts["band"] < counts["only above"] == counts["only below"] < counts["everything"] - 601


def test_every_combination_of_flights_as_bits_of_the_page(ds):
    ids = sorted(pq.read_table(ds.path / "flights.parquet")["flight_id"].to_pylist())
    for wanted in itertools.product([0, 1], repeat=len(ids)):
        number = sum(bit << index for index, bit in enumerate(wanted))
        scope = Scope.from_page(
            ds,
            {
                "start": None,
                "end": None,
                "altitudeMin": None,
                "altitudeMax": None,
                "flightBits": base64.b64encode(bytes([number])).decode(),
            },
        )
        assert scope.flights == tuple(id for id, bit in zip(ids, wanted, strict=True) if bit)


def test_bits_of_many_flights(load):
    rows = [row for number in range(19) for row in track(f"{number:06x}", 60 * number, 60, lat=40 + number)]
    ds = load(rows)
    ids = [row["flight_id"] for row in ds.flights.order("flight_id").to_arrow_table().to_pylist()]
    bits = bytearray(3)
    for index in (0, 7, 8, 17, 18):
        bits[index >> 3] |= 1 << (index & 7)
    page = {
        "start": (T0 + dt.timedelta(seconds=450)).timestamp(),
        "end": None,
        "altitudeMin": None,
        "altitudeMax": 5e3,
    }
    scope = Scope.from_page(ds, {**page, "flightBits": base64.b64encode(bits).decode()})
    assert scope.flights == tuple(ids[index] for index in (0, 7, 8, 17, 18))
    with Context(ds, scope) as ctx:
        found = ctx.sql("SELECT DISTINCT flight_id FROM scoped_points ORDER BY 1").fetchall()
    # The first flight was over before the window began.
    assert [flight for (flight,) in found] == [ids[index] for index in (7, 8, 17, 18)]
    for wrong in (base64.b64encode(bytes(2)).decode(), "no base64!"):
        with pytest.raises(ParameterError):
            Scope.from_page(ds, {**page, "flightBits": wrong})


def test_a_condition_on_flights(ds):
    with Context(ds, Scope(where="typecode = 'A320' OR callsign LIKE 'X%' -- mine")) as ctx:
        assert ctx.flights == 2
        assert ctx.sql("SELECT count(DISTINCT flight_id) FROM scoped_points_5s").fetchall() == [(2,)]
    # "or" inside the condition must not weaken the other limits.
    with Context(ds, Scope(where="true OR true", end=T0 + dt.timedelta(minutes=5))) as ctx:
        assert ctx.flights == 1
    with pytest.raises(ParameterError, match="typcode"):
        Context(ds, Scope(where="typcode = 'A320'"))


def test_times_in_every_form(ds):
    midnight = MIDNIGHT
    for value in (
        "2026-05-02",
        "2026-05-02T02:00+02:00",
        dt.date(2026, 5, 2),
        midnight,
        midnight.timestamp(),
    ):
        assert Scope(start=value).start == midnight
    # As a number of the page: microseconds survive.
    moment = dt.datetime(2026, 5, 1, 10, 0, 0, 123457, dt.UTC)
    assert Scope(end=moment.timestamp()).end == moment


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"start": "yesterday"}, "start needs a time"),
        ({"start": 20250710}, "seconds since 1970"),
        ({"end": True}, "end needs a time"),
        ({"end": float("nan")}, "seconds since 1970"),
        ({"start": "2026-05-02", "end": "2026-05-01"}, "after end"),
        ({"altitude_min_m": "high"}, "altitude_min_m must be a number"),
        ({"altitude_max_m": float("inf")}, "must be a number"),
        ({"altitude_min_m": 2, "altitude_max_m": 1}, "must not be above"),
        ({"flights": "12"}, "list of flight ids"),
        ({"flights": ["x"]}, "whole numbers"),
        ({"flights": 5}, "list of flight ids"),
        ({"where": " "}, "condition in SQL"),
    ],
)
def test_wrong_filters_are_explained(given, message):
    with pytest.raises(ParameterError, match=message):
        Scope(**given)


def test_equal_filters_are_equal():
    column = pa.chunked_array([[3, 1], [2]])
    assert Scope(flights=column) == Scope(flights=[1, 2, 3, 3]) == Scope(flights={3, 2, 1})


def test_two_analyses_do_not_see_each_others_filters(ds):
    with Context(ds, Scope(end=T0 + dt.timedelta(minutes=5))) as one, Context(ds) as two:
        assert (one.flights, two.flights) == (1, 4)
        assert one.sql("SELECT count(*) FROM scoped_flights").fetchall() == [(1,)]
        assert two.sql("SELECT count(*) FROM scoped_flights").fetchall() == [(4,)]


def test_a_result_tells_the_number_of_flights_that_the_page_shows(ds):
    """The page compares it with its own number, which comes from the flight table alone (web/sdk/src/filter.ts)."""
    analysis = vz.Plugin(id="test", api=1).analysis(id="it")(lambda ctx: vz.Result(facts={"n": ctx.flights}))

    def flights(**limits):
        result = vz.run(analysis, ds, scope=Scope(**limits))
        return result.facts["n"], result.origin["scope"]["flights"]

    hole = SCOPES["in the hole of a flight"]
    assert flights() == (4, 4)
    assert flights(**hole) == (0, 4)
    assert flights(**hole, where="typecode = 'C172'") == (0, 1)
    # Between two rows of the climb, 10 m apart.
    assert flights(altitude_min_m=1503, altitude_max_m=1507) == (0, 1)


# --- Times and words --------------------------------------------------------------------------------------------


def times(ds, **scope):
    with Context(ds, Scope(**scope)) as ctx:
        return ctx.sql('SELECT start, "end" FROM scoped_times ORDER BY start').fetchall()


def test_scoped_times_are_what_the_filters_let_through(ds):
    first, last = (dt.datetime.fromisoformat(text) for text in ds.manifest["time_range"])
    beyond = dt.timedelta(microseconds=1)  # the last moment belongs to it
    assert times(ds) == [(first, last + beyond)]
    window = {"start": T0 + dt.timedelta(hours=1), "end": MIDNIGHT}
    assert times(ds, **window) == [(window["start"], MIDNIGHT + beyond)]
    night = vz.Recurring(None, "22:00", "02:00")
    assert times(ds, recurring=night) == [
        (MIDNIGHT - dt.timedelta(hours=2), MIDNIGHT + dt.timedelta(hours=2)),
    ]
    assert times(ds, recurring=night, **window) == [(MIDNIGHT - dt.timedelta(hours=2), MIDNIGHT + beyond)]
    morning = vz.Recurring(None, "07:00", "10:05")
    assert times(ds, recurring=morning) == [
        (first, T0 + dt.timedelta(minutes=5)),
        (MIDNIGHT + dt.timedelta(hours=7), last + beyond),
    ]
    assert times(ds, recurring=vz.Recurring("Tue")) == []
    assert times(ds, start=MIDNIGHT + dt.timedelta(days=30)) == []


def test_a_result_says_in_words_what_was_filtered(ds):
    plugin = vz.Plugin(id="test", api=1)

    @plugin.analysis(id="it")
    def it(ctx):
        return vz.Result(facts={"Flights": ctx.flights})

    scope = vz.Scope(
        start="2026-05-01T10:00",
        end="2026-05-01T10:30:15",
        altitude_max_m=10_000 * FT,
        recurring=vz.Recurring("Mon-Fri", "06:00", "09:00", "Europe/Berlin"),
        where="typecode < 'B'",
    )
    words = (
        "Only: from 2026-05-01 10:00 UTC; until 2026-05-01 10:30:15 UTC;"
        " Mon to Fri, 06:00 to 09:00 Europe/Berlin; below 10,000 ft; typecode < 'B'"
    )
    result = vz.run(it, ds, scope=scope)
    assert words in str(result)
    assert words.replace("<", "&lt;").replace("'", "&#x27;") in result._repr_html_()
    assert "Only" not in str(vz.run(it, ds)) + vz.run(it, ds)._repr_html_()
