"""The flights of an airport on one day, from an invented OpenSky to the finished recording."""

from __future__ import annotations

import datetime as dt
import json

import pyarrow.parquet as pq
import pytest
import visualizair as vz
from invented_opensky import DAY, Flight, day_at_hamburg
from invented_trino import EDDF, EDDH, EKCH, LSZH
from pydantic import ValidationError
from test_opensky_area import names, notes, nothing_private
from visualizair.plugins.parameters import schema_of
from visualizair.sources.profiles import named_profile

from visualizair_downloads.opensky import about, airport
from visualizair_downloads.opensky.airport import OpenskyAirport, Options, flights_in, points_in, rows_of

#: 2025-12-30, 13:20 UTC.
NOW = 1_767_100_807
DATE = dt.date(2025, 12, 28)
MIDNIGHT = NOW - NOW % DAY - 2 * DAY


@pytest.fixture
def clock(opensky, monkeypatch):
    now = [NOW]
    opensky.now = lambda: now[0]
    opensky.flights = day_at_hamburg(MIDNIGHT)
    monkeypatch.setattr(airport, "_now", lambda: dt.datetime.fromtimestamp(now[0], dt.UTC))
    return now


def get(out, **options) -> vz.Dataset:
    return vz.download(
        "opensky-airport", out, accept_terms=True, **{"airport": "EDDH", "date": DATE, **options}
    )


def estimate(**options) -> vz.Estimate:
    return OpenskyAirport().estimate(Options(**{"airport": "EDDH", "date": DATE, **options}), None)


def flights(dataset: vz.Dataset) -> list[tuple]:
    return dataset.sql(
        'SELECT icao24, callsign, origin, destination, epoch(start)::BIGINT, epoch("end")::BIGINT'
        " FROM flights ORDER BY start"
    ).fetchall()


def test_a_day(opensky, clock, tmp_path):
    steps = []
    dataset = get(
        tmp_path / "eddh", airport="eddh ", progress=lambda fraction, text: steps.append((fraction, text))
    )
    expected = [
        (f.icao24, f.callsign, f.origin, f.destination, f.begin, f.end)
        for f in sorted(opensky.flights, key=lambda f: f.begin)
    ]
    assert flights(dataset) == expected
    # One whole day, without the first second of the next one.
    for path in ("/flights/arrival", "/flights/departure"):
        (question,) = opensky.questions(path)
        assert question == {"airport": "EDDH", "begin": str(MIDNIGHT), "end": str(MIDNIGHT + DAY - 1)}
    assert (opensky.spent["flights"], opensky.spent["tracks"]) == (60, 150)
    assert opensky.most_at_once == 1
    # Latitude and longitude, metres and seconds are where they belong.
    invented = {row["time"]: row for row in opensky.flights[3].rows}
    points = dataset.sql(
        "SELECT epoch(timestamp)::BIGINT, latitude, longitude, altitude_m, track, on_ground"
        " FROM points JOIN flights USING (flight_id) WHERE icao24 = '45ac03' ORDER BY 1"
    ).fetchall()
    assert len(points) == len(opensky.flights[3].track()["path"])
    for moment, *values, ground in points:
        true = invented[moment]
        assert values == pytest.approx(
            [true[n] for n in ("lat", "lon", "baroaltitude", "heading")], rel=1e-5, abs=1e-3
        )
        assert ground == true["onground"]
    # Fifteen minutes without a point are usual, so the lines have no holes.
    longest, holes = dataset.sql("SELECT max(dt_s), count(*) FILTER (gap_before) FROM points").fetchall()[0]
    assert (longest, holes) == (900, 0)
    assert dataset.sql("SELECT count(groundspeed_ms), count(vertical_rate_ms) FROM points").fetchall() == [
        (0, 0)
    ]
    (source,) = dataset.manifest["sources"]
    assert (source["name"], source["variant"]) == ("OpenSky Network", "opensky-tracks")
    assert source["licence"]["name"] == about.LICENCE.name
    assert "simplified tracks" in notes(dataset) and "estimates of OpenSky" in notes(dataset)
    assert len(dataset.manifest["download"]["notes"]) == 2
    assert names(tmp_path) == ["eddh"]
    fractions = [fraction for fraction, _ in steps]
    assert fractions == sorted(fractions)
    assert any("Track of INV1 (2 of 5 flights, 3,970 credits left)" in text for _, text in steps)


@pytest.mark.parametrize(
    ("direction", "found"), [("arrivals", {"INV9", "INV1", "INV3"}), ("departures", {"INV2", None})]
)
def test_one_direction(opensky, clock, tmp_path, direction, found):
    dataset = get(tmp_path / "eddh", direction=direction)
    assert {row[1] for row in flights(dataset)} == found
    assert opensky.spent["flights"] == 30


def test_at_most_so_many(opensky, clock, tmp_path):
    dataset = get(tmp_path / "eddh", flights=2)
    assert [row[1] for row in flights(dataset)] == ["INV9", "INV1"]
    assert opensky.spent["tracks"] == 60
    assert (
        "OpenSky lists 5 flights of EDDH on this day. The first 2 were chosen, by the time at the airport until 09:00 UTC."
        " The 3 after them are missing, because 2 flights was the limit."
    ) in notes(dataset)


def test_neither_divided_nor_joined(opensky, clock, tmp_path):
    """Seven hours without a point stay one flight, and two flights a minute apart stay two."""
    long = Flight("a00001", "LONG", "KJFK", "EDDH", (LSZH, EDDH), MIDNIGHT + 3600, MIDNIGHT + 12 * 3600)
    turn = MIDNIGHT + 15 * 3600
    quick = [
        Flight("3c0005", "INV5", "LSZH", "EDDH", (LSZH, EDDH), turn - 4000, turn),
        Flight("3c0005", "INV6", "EDDH", "EKCH", (EDDH, EKCH), turn + 60, turn + 3000),
    ]
    track = long.track
    begin, end = long.begin + 3600, long.begin + 8 * 3600
    long.track = lambda: track() | {"path": [p for p in track()["path"] if not begin < p[0] < end]}
    opensky.flights = [long, *quick]
    dataset = get(tmp_path / "eddh")
    assert [row[1:4] for row in flights(dataset)] == [
        ("LONG", "KJFK", "EDDH"),
        ("INV5", "LSZH", "EDDH"),
        ("INV6", "EDDH", "EKCH"),
    ]
    assert dataset.sql("SELECT count(*) FROM points WHERE gap_before").fetchall() == [
        (1,)
    ]  # but no line there


def test_list_and_tracks_disagree(opensky, clock, tmp_path):
    """The track goes on for both flights of the list, and the list lets them overlap."""
    turn = MIDNIGHT + 15 * 3600
    first = Flight(
        "3c0005", "INV5", "LSZH", "EDDH", (LSZH, EDDH), turn - 4000, turn + 4000, (turn - 4000, turn + 100)
    )
    second = Flight(
        "3c0005", "INV6", "EDDH", "EKCH", (EDDH, EKCH), turn - 4000, turn + 4000, (turn - 50, turn + 4000)
    )
    opensky.flights = [first, second]
    dataset = get(tmp_path / "eddh")
    rows = flights(dataset)
    assert [row[1:4] for row in rows] == [("INV5", "LSZH", "EDDH"), ("INV6", "EDDH", "EKCH")]
    assert rows[0][5] < turn - 50 <= rows[1][4]
    assert "points of the tracks were left out" in notes(dataset)


def test_flights_without_a_track(opensky, clock, tmp_path):
    lost = Flight("3c0009", "GONE", "EDDF", "EDDH", (EDDF, EDDH), MIDNIGHT + 7200, MIDNIGHT + 9000)
    lost.end = lost.begin  # in the list, but not where tracks are looked for
    lost.listed = (MIDNIGHT + 7200, MIDNIGHT + 9000)
    empty = Flight("3c000a", "EMPTY", "EDDF", "EDDH", (EDDF, EDDH), MIDNIGHT + 9200, MIDNIGHT + 11000)
    empty.track = lambda: {"icao24": "3c000a", "path": None}
    opensky.flights += [lost, empty]
    dataset = get(tmp_path / "eddh")
    assert len(flights(dataset)) == 5
    assert "OpenSky has no track of 2 flights: GONE, EMPTY." in notes(dataset)


def test_answers_without_sense(opensky, clock, tmp_path):
    opensky.faults = [None, None, ("answer", b"{"), ("answer", {"icao24": "ffffff", "path": []})]
    dataset = get(tmp_path / "eddh")
    assert len(flights(dataset)) == 3
    assert "gave no usable answer for 2 flights: INV9, INV1, so they are missing." in notes(dataset)


def test_no_flights(opensky, clock, tmp_path):
    for _ in range(2):  # the next try asks again
        with pytest.raises(
            vz.DownloadError, match="no flights of EGLL on 2025-12-28. Check the ICAO code"
        ) as caught:
            get(tmp_path / "egll", airport="EGLL")
        assert "kept for" not in str(caught.value)
    assert len(opensky.asked) == 4
    assert names(tmp_path) == []


def test_no_tracks_at_all(opensky, clock, tmp_path):
    flights = opensky.flights
    for flight in flights:
        flight.track = lambda: None
    with pytest.raises(
        vz.DownloadError, match="lists 5 flights of EDDH on 2025-12-28, but has no track of them"
    ):
        get(tmp_path / "eddh")
    opensky.flights = day_at_hamburg(MIDNIGHT)
    get(tmp_path / "eddh")
    assert len(opensky.questions("/tracks/all")) == 10  # asked again, but not for the lists
    assert len(opensky.questions("/flights/arrival")) == 1


# --- Credits and breaks -------------------------------------------------------------------------------------------------


def test_quota_used_up_and_continued(opensky, clock, tmp_path):
    opensky.credits["tracks"] = 95
    with pytest.raises(vz.DownloadError) as caught:
        get(tmp_path / "eddh")
    text = str(caught.value)
    assert text.startswith(
        "Downloaded: 3 of 5 flights. Your credits at OpenSky for this kind of data are used up."
    )
    assert "There are new ones from" in text and "start the same download again" in text
    assert "kept for 7 days" in text
    clock[0] += 36_000
    opensky.credits["tracks"] = 4000
    opensky.asked.clear()
    dataset = get(tmp_path / "eddh")
    assert [path for path, _ in opensky.asked] == ["/tracks/all"] * 2  # nothing is paid twice
    assert len(flights(dataset)) == 5
    assert opensky.spent == {"states": 0, "flights": 60, "tracks": 150}


def test_quota_for_lists(opensky, clock, tmp_path):
    opensky.credits["flights"] = 30
    with pytest.raises(vz.DownloadError, match="used up"):
        get(tmp_path / "eddh")
    opensky.credits["flights"] = 30
    get(tmp_path / "eddh")
    assert len(opensky.questions("/flights/arrival")) == 1


def test_token_runs_out_and_server_is_busy(opensky, clock, tmp_path):
    opensky.token_good_for = 3
    opensky.faults = [None, ("status", 503), None, ("break", None)]
    assert len(flights(get(tmp_path / "eddh"))) == 5
    assert len(opensky.all_tokens) >= 2


def test_yesterday(opensky, clock, tmp_path):
    opensky.flights = day_at_hamburg(MIDNIGHT + DAY)[1:]
    day = DATE + dt.timedelta(days=1)
    assert "ready only in the course of today" in estimate(date=day).text
    dataset = get(tmp_path / "eddh", date=day)
    assert "on the day after the flights" in dataset.manifest["download"]["notes"][-1]
    opensky.flights = []
    with pytest.raises(vz.DownloadError, match="yesterday may not be ready yet"):
        get(tmp_path / "x", date=day)


def test_nothing_private(opensky, clock, tmp_path):
    said = []
    get(tmp_path / "eddh", keep=True, progress=lambda fraction, text: said.append(text))
    opensky.faults = [None] * 3 + [("echo", 403)]
    with pytest.raises(vz.DownloadError) as caught:
        get(tmp_path / "broken", progress=lambda fraction, text: said.append(text))
    assert list(tmp_path.glob(".broken.download-*/.answers/*.json"))
    nothing_private(opensky, tmp_path, " ".join([*said, str(caught.value)]))


def test_kept_files_can_be_imported_again(opensky, clock, tmp_path):
    get(tmp_path / "eddh", keep=True)
    again = vz.import_tracks(
        tmp_path / "eddh-download", tmp_path / "again", max_gap_s=2 * DAY, line_gap_s=960
    )
    assert again.manifest["sources"][0]["variant"] == "opensky-tracks"  # recognised by its columns
    assert flights(again) == flights(vz.open(tmp_path / "eddh"))
    schema = pq.read_schema(tmp_path / "eddh-download" / "opensky-tracks.parquet")
    assert set(schema.names) == set(airport.COLUMNS)


# --- Answers ------------------------------------------------------------------------------------------------------------


def test_strange_flights():
    good = {"icao24": "3C0001 ", "firstSeen": 1000.0, "lastSeen": 2000, "callsign": "INV1   "}
    bad = [
        *(
            None,
            [],
            "x",
            {},
            good | {"icao24": "' OR 1"},
            good | {"firstSeen": None},
            good | {"firstSeen": "1000"},
        ),
        *(good | {"firstSeen": 3000}, good | {"lastSeen": float("inf")}, good | {"firstSeen": True}),
    ]
    more = {"estDepartureAirport": "EDDF", "estArrivalAirport": "<script>"}
    (flight,) = flights_in([*bad, good | more], "arrivals")
    assert (flight.icao24, flight.first_seen, flight.last_seen, flight.there) == ("3c0001", 1000, 2000, 2000)
    assert (flight.callsign, flight.origin, flight.destination) == ("INV1", "EDDF", None)
    assert flights_in(None, "arrivals") == []
    with pytest.raises(TypeError):
        flights_in({"error": "x"}, "arrivals")


def test_strange_points():
    path = [
        *(
            None,
            [],
            [1000],
            [1000, 53.5, None, 0, 0, True],
            [1000, "53", 9, 0, 0, True],
            [1000, 153.5, 9, 0, 0, True],
        ),
        *([None, 53.5, 9, 0, 0, True], [1002.7, 53.5, 9], [1001, 53.5, 9, "high", 400, "no", "more"]),
    ]
    assert points_in({"icao24": "3C0001", "path": path}, "3c0001") == [
        [1001, 53.5, 9.0, None, None, None],
        [1002, 53.5, 9.0, None, None, None],
    ]


def test_every_point_belongs_to_one_flight():
    def listed(first: int, last: int) -> airport.Flight:
        return airport.Flight("3c0001", first, last, None, None, None, first)

    points = [[time, 53.0, 9.0, 0.0, 0.0, False] for time in range(0, 10_000, 100)]
    rows, outside, empty = rows_of(
        [(listed(4000, 6000), points), (listed(2000, 4200), points), (listed(4000, 4000), points)]
    )
    times = [row["time"] for row in rows]
    assert sorted(set(times)) == sorted(times) == list(range(1100, 6901, 100))
    assert [flight.last_seen for flight in empty] == [4000]
    assert len(rows) + outside == 3 * len(points)
    assert {(row["first_seen"], row["last_seen"]) for row in rows} == {(1100, 3900), (4000, 6900)}


def test_same_licence_as_a_file_of_opensky():
    assert named_profile("opensky-tracks").licence == about.LICENCE


# --- Choices ------------------------------------------------------------------------------------------------------------


def test_estimate(clock):
    usual = estimate()
    assert usual.text == (
        "At most 3,000 credits for the tracks of 100 flights and 60 for the list of flights. A normal account has 4,000 per"
        " day for each of the two."
    )
    assert usual.name == "opensky-EDDH-2025-12-28"
    assert estimate(direction="arrivals").name == "opensky-EDDH-2025-12-28-arrivals"
    assert "goes on when there are new ones" in estimate(flights=200).text


@pytest.mark.parametrize(
    ("options", "field", "text"),
    [
        ({"airport": ""}, "airport", "Enter the ICAO code"),
        ({"date": "2025-12-30"}, "date", "after the day"),
        ({"date": "2999-01-01"}, "date", "after the day"),
        ({"date": "2025-11-30"}, "date", "Choose a day from 2025-12-01 on"),
    ],
)
def test_impossible_choices(clock, options, field, text):
    with pytest.raises(vz.DownloadError, match=text) as caught:
        estimate(**options)
    assert caught.value.field == field


def test_the_oldest_day(clock):
    assert estimate(date="2025-12-01")


def test_usual_day_does_not_grow_old(clock):
    assert Options().date == DATE
    assert schema_of(Options)["properties"]["date"]["default"] == "2025-12-28"
    clock[0] += 40 * DAY
    assert schema_of(Options)["properties"]["date"]["default"] == "2026-02-06"
    json.dumps(schema_of(Options))


@pytest.mark.parametrize(
    "given",
    [
        {"airport": "HAM"},
        {"airport": "EDD&"},
        {"airport": 5},
        {"flights": 0},
        {"flights": 1001},
        {"direction": "x"},
    ],
)
def test_wrong_choices(given):
    with pytest.raises(ValidationError):
        Options(**given)


def test_takes_no_area(opensky, clock, tmp_path):
    with pytest.raises(vz.DownloadError, match="takes no area"):
        get(tmp_path / "eddh", area=(9, 53, 11, 54))
