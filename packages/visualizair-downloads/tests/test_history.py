"""Past days of OpenSky, from an invented database to the finished recording."""

from __future__ import annotations

import datetime as dt
import os
import random
import signal
import subprocess
import sys
import urllib.request

import pyarrow.parquet as pq
import pytest
import visualizair as vz
from invented_trino import DAY, EDDF, EDDH, EKCH, HOST, LSZH, at, flight, in_list, usual_traffic
from pydantic import ValidationError
from visualizair.cli import main
from visualizair.sources.profiles import named_profile

from visualizair_downloads.opensky import about, history, pace, queries
from visualizair_downloads.opensky import flights as of_flights
from visualizair_downloads.opensky import trino as client
from visualizair_downloads.opensky.choices import Box
from visualizair_downloads.opensky.flights import Heard, Listed, OfAircraft
from visualizair_downloads.opensky.history import OpenskyHistory, Options

DATE = "2025-07-10"
#: Around Hamburg.
AREA = (9.0, 53.0, 11.0, 54.2)
HAMBURG = vz.Area(west=9, south=53, east=11, north=54)
#: All of the invented traffic.
EVERYWHERE = (5.0, 45.0, 15.0, 58.0)


@pytest.fixture(autouse=True)
def whole_hours(monkeypatch):
    """One query for each hour. How long they are otherwise is in test_history_pieces.py."""
    monkeypatch.setattr(pace, "FIRST", ((float("inf"), 3600),))
    monkeypatch.setattr(pace, "LARGEST", 3600)


def get(out, area=EVERYWHERE, **options) -> vz.Dataset:
    """With an airport: its flights."""
    return vz.download(
        "opensky-history",
        out,
        area=area,
        accept_terms=True,
        **{"date": DATE, "every": 5, "traffic": "flights" if "airport" in options else "around", **options},
    )


def estimate(area=HAMBURG, **options) -> vz.Estimate:
    return OpenskyHistory().estimate(Options(**{"date": DATE, **options}), area)


def flights(dataset: vz.Dataset) -> list[tuple]:
    return dataset.sql(
        "SELECT icao24, callsign, origin, destination, strftime(start, '%H:%M'), strftime(\"end\", '%H:%M')"
        " FROM flights ORDER BY start, icao24"
    ).fetchall()


def names(folder) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def working(tmp_path):
    (folder,) = [path for path in tmp_path.iterdir() if ".download-" in path.name]
    return folder


# --- An area --------------------------------------------------------------------------------------------------------


def test_an_area(trino, tmp_path):
    steps = []
    dataset = vz.download(
        "opensky-history",
        tmp_path / "day",
        area=EVERYWHERE,
        accept_terms=True,
        date=DATE,
        start="08:00",
        hours=3,
        progress=lambda fraction, text: steps.append((fraction, text)),
    )
    # INV5 turns into INV6 within a minute. Without a list of flights that is no reason to divide it. A position is a little
    # older than its row, hence 08:19.
    assert [(row[0], row[4]) for row in flights(dataset)] == [
        ("3c0001", "08:19"),
        ("3c0003", "08:29"),
        ("4b0002", "08:59"),
        ("3c0001", "09:49"),
    ]
    assert trino.hours_asked() == [8, 9, 10]  # one query for each, one after the other
    assert trino.at_once == 1
    assert trino.ended == []
    # Units and times: 6,000 m, 10 m/s, and the time at which the position was received.
    height, climb, speed = dataset.sql(
        "SELECT max(altitude_m), max(vertical_rate_ms), max(groundspeed_ms) FROM points WHERE callsign = 'INV3'"
    ).fetchall()[0]
    assert height == pytest.approx(6000, abs=4)
    assert climb == pytest.approx(10, abs=0.2)
    assert speed == pytest.approx(176.04, abs=0.01)
    latitude, moment = dataset.sql(
        "SELECT latitude, epoch(timestamp) FROM points WHERE callsign = 'INV3' ORDER BY timestamp LIMIT 1 OFFSET 1800"
    ).fetchall()[0]
    share = (moment - at("09:00")) / 5400
    assert latitude == pytest.approx(LSZH[0] + (EKCH[0] - LSZH[0]) * share, abs=1e-4)
    # Where it is from.
    (source,) = dataset.manifest["sources"]
    assert source["licence"]["name"] == about.LICENCE.name
    assert source["licence"]["redistributable"] is False
    assert names(tmp_path) == ["day"]
    # What the user sees meanwhile.
    fractions = [fraction for fraction, _ in steps]
    assert fractions == sorted(fractions)
    texts = [text for _, text in steps]
    assert any(
        "Between 2025-07-10 09:00 and 10:00 UTC (piece 2 of about 3): " in text
        and "positions, running for" in text
        and "GB read at OpenSky" in text
        for text in texts
    )
    assert "All positions are there, 6.0 GB read at OpenSky" in texts


def test_smaller_area_and_step(trino, tmp_path):
    dataset = get(tmp_path / "day", AREA, every=10)
    (sql,) = trino.queries
    assert "time % 10 = 0" in sql
    assert "lat BETWEEN 52.850000 AND 54.350000" in sql  # a little more, see MARGIN
    west, south, east, north = dataset.sql(
        "SELECT min(longitude), min(latitude), max(longitude), max(latitude) FROM points"
    ).fetchall()[0]
    assert (west >= 9.0, south >= 53.0, east <= 11.0, north <= 54.2) == (True,) * 4
    seconds = dataset.sql("SELECT DISTINCT round(epoch(timestamp) + 0.3)::BIGINT % 10 FROM points").fetchall()
    assert seconds == [(0,)]


def test_repeated_vectors_are_left_out(trino, tmp_path):
    get(tmp_path / "day", every=1)
    assert "time - lastcontact <= 15" in trino.queries[0]
    last = (
        vz.open(tmp_path / "day")
        .sql("SELECT max(epoch(timestamp)) FROM points WHERE callsign = 'INV1'")
        .fetchall()[0][0]
    )
    assert last == at("09:20") - 0.3


def test_half_hours(trino, tmp_path):
    dataset = get(tmp_path / "day", start="08:30", hours=1)
    assert trino.hours_asked() == [8, 9]
    assert f"time >= {at('08:30')} AND time < {at('09:00')}" in trino.queries[0]
    assert f"time >= {at('09:00')} AND time < {at('09:30')}" in trino.queries[1]
    first, last = dataset.sql("SELECT min(epoch(timestamp)), max(epoch(timestamp)) FROM points").fetchall()[0]
    assert at("08:30") - 1 < first < at("08:30") + 6
    assert at("09:30") - 11 < last < at("09:30")


def test_hours_without_aircraft_are_a_note(trino, tmp_path):
    dataset = get(tmp_path / "day", start="06:00", hours=6)
    (note,) = [note for note in dataset.manifest["download"]["notes"] if "has no aircraft" in note]
    assert note == (
        "OpenSky has no aircraft between 2025-07-10 06:00 and 08:00 UTC, between 2025-07-10 11:00 and 12:00 UTC."
    )


def test_nothing_at_all(trino, tmp_path):
    for _ in range(2):  # an old hour stays empty, so the next try asks nobody
        with pytest.raises(vz.DownloadError) as caught:
            get(tmp_path / "day", (100, 0, 101, 1), start="09:00")
        text = str(caught.value)
        assert "has no positions for these choices between 2025-07-10 09:00 and 10:00 UTC" in text
        assert "Check day and time (UTC) and the area (west, south, east, north)." in text
        assert "The same download does not ask for these hours again." in text
    assert len(trino.queries) == 1


def test_nothing_at_all_in_fresh_hours(trino, tmp_path, monkeypatch):
    monkeypatch.setattr(history, "_now", lambda: dt.datetime.fromtimestamp(at("12:00"), dt.UTC))
    for _ in range(2):  # perhaps OpenSky was not ready
        with pytest.raises(vz.DownloadError, match="may also not be ready at OpenSky yet") as caught:
            get(tmp_path / "day", (100, 0, 101, 1), start="09:00")
        assert "kept for" not in str(caught.value)
        assert "does not ask" not in str(caught.value)
    assert len(trino.queries) == 2
    assert names(tmp_path) == []


def test_stops_after_three_empty_hours(trino, tmp_path):
    """A wrong box must not cost a day of queries, and nothing is asked for twice."""
    said = []
    for _ in range(4):
        with pytest.raises(vz.DownloadError) as caught:
            get(tmp_path / "sea", (-40, -60, -30, -50), start="00:00", hours=8)
        said.append(str(caught.value))
    assert "between 2025-07-10 00:00 and 03:00 UTC. The download has stopped there" in said[0]
    assert "does not ask for 5 hours more in vain" in said[0]
    assert "start the same download again, and it goes on with the next hours" in said[0]
    assert "between 2025-07-10 00:00 and 06:00 UTC" in said[1]
    assert "between 2025-07-10 00:00 and 08:00 UTC. Check" in said[2]
    assert "The same download does not ask for these hours again." in said[3]
    assert trino.hours_asked() == list(range(8))


def test_goes_on_after_empty_hours_if_the_user_wants(trino, tmp_path):
    with pytest.raises(vz.DownloadError, match="has stopped there"):
        get(tmp_path / "day", start="05:00", hours=6)
    dataset = get(tmp_path / "day", start="05:00", hours=6)
    assert trino.hours_asked() == [5, 6, 7, 8, 9, 10]
    assert len(flights(dataset)) == 4


def test_stops_after_three_empty_fresh_hours(trino, tmp_path, monkeypatch):
    monkeypatch.setattr(history, "_now", lambda: dt.datetime.fromtimestamp(at("12:00"), dt.UTC))
    with pytest.raises(vz.DownloadError, match="choose a later beginning") as caught:
        get(tmp_path / "day", start="04:00", hours=7)
    assert "goes on with the next hours" not in str(caught.value)
    assert trino.hours_asked() == [4, 5, 6]


def test_empty_hours_after_the_first_aircraft_do_not_stop_it(trino, tmp_path):
    get(tmp_path / "day", start="10:00", hours=6)
    assert trino.hours_asked() == [10, 11, 12, 13, 14, 15]


def test_known_flights_without_positions_do_not_stop_it(trino, tmp_path):
    """Their hours are known, so nothing is asked for in vain."""
    begin, end = at("03:00"), at("09:00")
    states, _ = usual_traffic()
    trino.fill(states, [in_list("3c0001", "INV1", "EDDF", "EDDH", begin, end + 1200)])
    dataset = get(tmp_path / "eddh", None, airport="EDDH", start="03:00", hours=7)
    assert trino.hours_asked() == [3, 4, 5, 6, 7, 8, 9]
    assert len(flights(dataset)) == 1


# --- An airport -------------------------------------------------------------------------------------------------------


def test_flights_of_an_airport(trino, tmp_path):
    dataset = get(tmp_path / "eddh", None, airport="eddh ", start="08:00", hours=3, every=1)
    assert flights(dataset) == [
        ("3c0001", "INV1", "EDDF", "EDDH", "08:19", "09:19"),
        ("3c0003", "INV5", "LSZH", "EDDH", "08:29", "09:39"),
        ("3c0003", "INV6", "EDDH", "EKCH", "09:40", "10:19"),
        ("3c0001", "INV2", "EDDH", "EDDF", "09:49", "10:49"),
    ]
    first, *positions = trino.queries
    assert "FROM flights_data4 WHERE day >= 1752105600 AND day <= 1752192000" in first
    assert trino.hours_asked() == [8, 9, 10]
    assert all("icao24 IN ('3c0001', '3c0003')" in sql for sql in positions)
    # Two flights overlap in the list for three minutes, and still every position is there once.
    counted, different = dataset.sql(
        "SELECT count(*), count(DISTINCT (icao24, timestamp)) FROM points JOIN flights USING (flight_id)"
    ).fetchall()[0]
    assert counted == different
    assert "Only flights to or from EDDH" in dataset.manifest["download"]["notes"][0]


def test_no_position_is_downloaded_twice(trino, tmp_path):
    """Already in the files, because the import would hide it."""
    vz.download(
        "opensky-history",
        tmp_path / "eddh",
        keep=True,
        accept_terms=True,
        **{"date": DATE, "airport": "EDDH", "traffic": "flights", "start": "09:00"},
    )
    (file,) = (tmp_path / "eddh-download").glob("states-*.parquet")
    rows = pq.read_table(file).to_pylist()
    assert len({(row["icao24"], row["time"]) for row in rows}) == len(rows)
    turning = [row for row in rows if row["icao24"] == "3c0003" and at("09:39") <= row["time"] <= at("09:42")]
    assert {(row["callsign"], row["firstseen"]) for row in turning} == {
        ("INV5", at("08:30")),
        ("INV6", at("09:41")),
    }
    assert {row["icao24"] for row in rows} == {"3c0001", "3c0003"}
    assert not any(at("09:20") < row["time"] < at("09:50") for row in rows if row["icao24"] == "3c0001")
    # What was kept can be imported again like any other files.
    again = vz.import_tracks(tmp_path / "eddh-download", tmp_path / "again")
    assert flights(again) == flights(vz.open(tmp_path / "eddh"))


def test_airport_and_area(trino, tmp_path):
    dataset = get(tmp_path / "eddh", AREA, airport="EDDH", start="08:00", hours=3)
    assert {row[2:4] for row in flights(dataset)} >= {("EDDF", "EDDH"), ("EDDH", "EKCH")}
    assert dataset.sql("SELECT min(latitude) FROM points").fetchall()[0][0] >= 53.0


def test_hours_without_flights_are_not_asked_for(trino, tmp_path):
    dataset = get(tmp_path / "eddh", None, airport="EDDH", start="06:00", hours=8)
    assert trino.hours_asked() == [8, 9, 10]
    assert "no flights of EDDH between 2025-07-10 06:00 and 08:00 UTC" in " ".join(
        dataset.manifest["download"]["notes"]
    )


def test_flight_over_midnight(trino, tmp_path):
    """It is filed under the day on which it ends."""
    begin, end = at("23:30"), at("00:40", DAY + 86_400)
    trino.fill(
        flight("3c0007", "INV7", EDDH, LSZH, begin, end),
        [in_list("3c0007", "INV7", "EDDH", "LSZH", begin, end)],
    )
    dataset = get(tmp_path / "night", None, airport="EDDH", start="23:00", hours=1)
    assert [row[:4] for row in flights(dataset)] == [("3c0007", "INV7", "EDDH", "LSZH")]


def test_airport_without_flights(trino, tmp_path):
    with pytest.raises(
        vz.DownloadError, match=r"flights to or from EGLL .* Check day and time \(UTC\) and the ICAO code"
    ) as caught:
        get(tmp_path / "egll", None, airport="EGLL")
    assert "kept for" not in str(caught.value)
    assert len(trino.queries) == 1
    assert names(tmp_path) == []


def test_strange_rows_in_the_list_of_flights(trino, tmp_path):
    """What comes from the server goes into the next query, so it is checked as well."""
    states, known = usual_traffic()
    bad = [
        in_list("x' OR '1'='1", "BAD", "EDDH", None, at("09:00"), at("10:00")),
        in_list("3C0001 ", "BAD", "EDDH", None, at("09:30"), at("09:10")),
    ]
    double = [{**known[0], "day": known[0]["day"] + 86_400}]
    trino.fill(states, [*known, *bad, *double])
    get(tmp_path / "eddh", None, airport="EDDH")
    assert "icao24 IN ('3c0001', '3c0003')" in trino.queries[1]


def of_airport(trino, folder, listed: list[dict], states=None, **options) -> vz.Dataset:
    """A download for EDDH from the usual positions, with another list of flights."""
    trino.fill(usual_traffic()[0] if states is None else states, listed)
    return get(folder, None, **{"airport": "EDDH", "start": "08:00", "hours": 3, **options})


def test_flight_without_a_known_beginning(trino, tmp_path):
    """OpenSky says that it can be missing. That happens to arrivals above all."""
    _, known = usual_traffic()
    listed = [
        known[0] | {"firstseen": None, "estdepartureairport": None},  # nothing before it: the chosen time
        known[1],
        known[2] | {"firstseen": None},
        *known[3:],
    ]
    dataset = of_airport(trino, tmp_path / "eddh", listed)
    assert flights(dataset) == [
        ("3c0001", "INV1", None, "EDDH", "08:19", "09:19"),
        ("3c0003", "INV5", "LSZH", "EDDH", "08:29", "09:39"),
        ("3c0003", "INV6", "EDDH", "EKCH", "09:40", "10:19"),
        ("3c0001", "INV2", "EDDH", "EDDF", "09:49", "10:49"),
    ]
    (note,) = [note for note in dataset.manifest["download"]["notes"] if "does not know when" in note]
    assert note.startswith("OpenSky does not know when 2 flights of EDDH began.")


def test_unknown_beginning_follows_the_flight_before(trino, tmp_path):
    """Also if that one was between two other airports, and so is not one of those that are downloaded."""
    arrival = in_list("3c0001", "INV2", None, "EDDH", 0, at("10:50")) | {"firstseen": None}
    listed = [in_list("3c0001", "INV1", "EDDF", "LSZH", at("08:20"), at("09:20")), arrival]
    dataset = of_airport(trino, tmp_path / "eddh", listed)
    assert [(row[0], row[3], row[4]) for row in flights(dataset)] == [("3c0001", "EDDH", "09:49")]


def test_only_a_flight_with_unknown_beginning(trino, tmp_path):
    listed = [usual_traffic()[1][0] | {"firstseen": None}]
    assert len(flights(of_airport(trino, tmp_path / "eddh", listed))) == 1


def test_flight_without_a_known_end(trino, tmp_path):
    _, known = usual_traffic()
    listed = [
        known[0],
        known[2] | {"lastseen": None, "estarrivalairport": "EDDH"},
        known[3],
        known[1] | {"lastseen": None, "estarrivalairport": None},
    ]
    dataset = of_airport(trino, tmp_path / "eddh", listed)
    assert flights(dataset) == [
        ("3c0001", "INV1", "EDDF", "EDDH", "08:19", "09:19"),
        ("3c0003", "INV5", "LSZH", "EDDH", "08:29", "09:38"),
        ("3c0003", "INV6", "EDDH", "EKCH", "09:39", "10:19"),
        ("3c0001", "INV2", "EDDH", None, "09:49", "10:49"),
    ]
    notes = " ".join(dataset.manifest["download"]["notes"])
    assert "OpenSky does not know when 2 flights of EDDH ended." in notes


def listed_in(tmp_path, *rows: dict) -> list[tuple]:
    """What becomes of rows of the list, without a download and before any time is guessed."""
    import pyarrow as pa

    path = tmp_path / "flights.parquet"
    columns = history._schema(queries.FLIGHT_COLUMNS)
    pq.write_table(
        pa.Table.from_pylist([{name: row[name] for name in columns.names} for row in rows], columns), path
    )
    aircraft, unusable = of_flights.flights_in([path], "EDDH")
    assert unusable == 0
    return [
        (flight.firstseen, flight.lastseen, flight.estdepartureairport, flight.estarrivalairport)
        for own in aircraft
        for flight in own
    ]


def arrival(origin: str | None, begin: int | None, end: int | None) -> dict:
    return in_list("3c0001", "INV1", origin, "EDDH", 0, at("12:00")) | {"firstseen": begin, "lastseen": end}


def test_flight_with_a_guess_is_never_longer_than_a_day(trino, tmp_path):
    day = 86_400
    assert times([(None, 200_000)]) == [(200_000 - day, 200_000)]
    assert times([(1000, None)]) == [(1000, 1000 + day)]
    # It ends long after the chosen hours, so it was not in the air then, and nobody is asked for its positions.
    late = arrival("EDDF", None, at("12:00") + day)
    with pytest.raises(vz.DownloadError, match="no positions of flights to or from EDDH"):
        of_airport(trino, tmp_path / "eddh", [late | {"day": DAY + day}])
    assert trino.hours_asked() == []


def test_guess_after_the_chosen_hours(trino, tmp_path):
    """The flight before it ended later, so the positions are not those of the arrival."""
    before = in_list("3c0001", "X", "LSZH", "EDDF", at("11:30"), at("13:00"))
    with pytest.raises(vz.DownloadError, match="no positions of flights to or from EDDH"):
        of_airport(trino, tmp_path / "eddh", [before, arrival("EDDF", None, at("15:00"))])
    assert trino.hours_asked() == []


def test_the_same_flight_twice_in_the_list(tmp_path):
    begin, end = at("08:20"), at("09:20")
    whole = arrival("EDDF", begin, end)
    for other in (
        arrival("EDDF", begin + 4, end - 3),
        arrival(None, begin + 4, end - 3),  # airports are given by another rule since 2026-11-10
        arrival("EDDB", begin + 4, end - 3),
        arrival("EDDF", begin + 1200, end),
        arrival("EDDF", None, end - 3),
        arrival("EDDB", None, end - 3),
        arrival(None, None, end),
        arrival(None, None, end - 900),
        arrival("EDDF", begin + 4, None),
        arrival("EDDF", begin + 900, None),
    ):
        assert listed_in(tmp_path, whole, other) == [(begin, end, "EDDF", "EDDH")], other
        assert [row[:2] for row in listed_in(tmp_path, other, whole)] == [(begin, end)], other


@pytest.mark.parametrize(
    ("one", "other", "both"),
    [
        ((600, 2750), (540, 2700), (540, 2750)),
        ((600, 2750), (None, 2999), (600, 2999)),
        ((850, 2999), (600, None), (600, 2999)),
        ((None, 2750), (None, 2999), (None, 2999)),
        ((850, None), (600, None), (600, None)),
    ],
)
def test_all_that_is_known_of_a_doubled_flight_counts(tmp_path, one, other, both):
    """The earliest beginning and the latest end, also from the row that lacks the other time."""
    rows = [arrival("EDDF", *times) for times in (one, other)]
    for order in (rows, rows[::-1]):
        assert listed_in(tmp_path, *order) == [(*both, "EDDF", "EDDH")]


def test_two_flights_that_overlap_stay_two(tmp_path):
    first = in_list("3c0001", "A", "EDDF", "EDDH", at("08:20"), at("09:20"))
    second = in_list("3c0001", "B", "EDDH", "EDDF", at("09:17"), at("10:20"))
    training = in_list("3c0001", "C", "EDDH", "EDDH", at("10:18"), at("10:30"))
    assert len(listed_in(tmp_path, training, first, second)) == 3
    assert [row[:2] for row in listed_in(tmp_path, second, first | {"firstseen": None})] == [
        (None, at("09:20")),
        (at("09:17"), at("10:20")),
    ]
    assert [row[:2] for row in listed_in(tmp_path, training | {"lastseen": None}, second)] == [
        (at("09:17"), at("10:20")),
        (at("10:18"), None),
    ]


# What is not known of a flight. The numbers are seconds, and "heard" is when there were positions.


def times(known: list[tuple], heard=()) -> list[tuple[int, int]]:
    """The beginning and the end of each flight of one aircraft."""
    flights = [Listed("3c0001", None, first, last, None, None) for first, last in known]
    found = of_flights.with_all_times(flights, OfAircraft(sorted(heard)))
    return [(flight.first, flight.last) for flight in found]


OUT, BACK = range(600, 3000), range(9000, 12_000)


@pytest.mark.parametrize(
    ("known", "expected"),
    [
        # What is known stays, also if two flights overlap.
        ([(600, 3000), (9000, 12_000)], [(600, 3000), (9000, 12_000)]),
        # One time is known between two flights, and it settles the other one.
        ([(600, None), (9000, 12_000)], [(600, 8999), (9000, 12_000)]),
        ([(600, 3000), (None, 12_000)], [(600, 3000), (3016, 12_000)]),
        # None is known: the longest pause.
        ([(600, None), (None, 12_000)], [(600, 2999), (9000, 12_000)]),
        (
            [(600, None), (None, 2999), (9000, None), (None, 12_000)],
            [(600, 600), (601, 2999), (9000, 9000), (9001, 12_000)],
        ),
    ],
)
def test_time_between_two_flights(known, expected):
    assert times(known, [*OUT, *BACK]) == expected


def test_time_without_positions_can_be_a_pause():
    """Of hours that were not chosen. But a pause that was seen says more."""
    known = [(600, None), (None, 12_000)]
    assert times(known, OUT) == [(600, 2999), (12_000, 12_000)]
    assert times(known, BACK) == [(600, 600), (9000, 12_000)]
    assert times(known) == [(600, 600), (12_000, 12_000)]
    # Both flights are there, and one of them was in the air at the edge of the chosen hours for longer than it stood.
    long = [(600 - 20_000, None), (None, 12_000 + 40_000)]
    assert times(long, [*OUT, *BACK]) == [(600 - 20_000, 2999), (9000, 12_000 + 40_000)]
    # A pause of some minutes is no stop.
    short = [*range(600, 3000), *range(3000 + 900, 6000)]
    assert times(long, short) == [(600 - 20_000, 5999), (52_000, 52_000)]


def test_unknown_times_of_many_invented_days():
    """If an aircraft stands longer than it is ever out of reach in the air, all its flights are found again."""
    dice = random.Random(1)
    for _ in range(200):
        flights, heard, moment = [], [], 0
        for _ in range(dice.randint(1, 6)):
            moment += dice.randint(1200, 20_000)
            begin = moment
            while moment < begin + 600 or dice.random() < 0.98:
                heard.append(moment)
                moment += dice.choice([1, 1, 5, 60, 900])
            flights.append((begin, heard[-1]))
        listed = [dice.choice([(a, b), (a, b), (None, b), (a, None)]) for a, b in flights]
        found = times(listed, heard)
        for (first, last), (known_first, known_last), (begin, end) in zip(
            found, listed, flights, strict=True
        ):
            assert known_first in (None, first) and known_last in (None, last)
            assert [m for m in heard if first <= m <= last] == [m for m in heard if begin <= m <= end]


def heard(first: int, last: int, callsign: str = "", on_ground: bool = False, step: int = 10) -> list[Heard]:
    return [Heard(moment, callsign, on_ground) for moment in range(first, last, step)]


@pytest.mark.parametrize(
    ("there", "border"),
    [
        # The list says that A lands at 1200 and B begins at 1000.
        (heard(1000, 1100, "A") + heard(1100, 1200, "B"), 1100),
        (heard(1000, 1050, "A") + heard(1050, 1100) + heard(1100, 1200, "B"), 1100),
        (heard(1000, 1200, "A"), 1191),  # B has nothing of it
        (heard(1000, 1200, "B"), 1000),
        # One wrong callsign, received badly.
        (
            [
                *heard(1000, 1050, "A"),
                Heard(1050, "B", False),
                *heard(1060, 1100, "A"),
                *heard(1100, 1200, "B"),
            ],
            1100,
        ),
        # No callsigns: on the ground, or in a pause.
        (heard(1000, 1050) + heard(1050, 1100, on_ground=True) + heard(1100, 1200), 1070),
        (heard(1000, 1050) + heard(1130, 1200), 1130),
        # Nothing at all.
        (heard(1000, 1200), None),
        (heard(1000, 1200, "C"), None),
    ],
)
def test_time_that_the_list_gives_to_two_flights(there, border):
    flights = [
        Listed("3c0001", "A ", 0, 1200, None, None),
        Listed("3c0001", "B", 1000, 5000, None, None),
    ]
    assert of_flights.overlaps(flights) == [(1000, 1200)]
    one, other = of_flights.with_all_times(flights, OfAircraft([], there))
    if border is None:
        assert (one.first, one.last, other.first, other.last) == (0, 1200, 1000, 5000)
        assert one.by_rule and other.by_rule
    else:
        assert (one.first, one.last, other.first, other.last) == (0, border - 1, border, 5000)
        assert not one.by_rule and not other.by_rule


def test_flight_inside_of_another_one():
    flights = [Listed("3c0001", "A", 0, 9000, None, None), Listed("3c0001", "B", 8000, 8500, None, None)]
    found = of_flights.with_all_times(flights, OfAircraft([], heard(8000, 8500, "B")))
    assert [(flight.first, flight.last, flight.by_rule) for flight in found] == [
        (0, 9000, True),
        (8000, 8500, True),
    ]


def test_landing_stays_with_its_flight(trino, tmp_path):
    """The two flights of 3c0003 overlap in the list for three minutes, and the first one lands in this time."""
    _, known = usual_traffic()
    for callsigns, name in ((("INV5", "INV6"), "callsigns"), ((None, None), "ground")):
        listed = [known[2] | {"callsign": callsigns[0]}, known[3] | {"callsign": callsigns[1]}]
        dataset = of_airport(trino, tmp_path / name, listed, every=1)
        assert dataset.sql(
            "SELECT callsign, epoch(max(timestamp)) FROM points WHERE callsign = 'INV5' GROUP BY 1"
        ).fetchall() == [("INV5", at("09:40") - 0.3)]
        assert [(row[2], row[3]) for row in flights(dataset)] == [("LSZH", "EDDH"), ("EDDH", "EKCH")]
        assert "overlaps" not in " ".join(dataset.manifest["download"]["notes"])


def test_flights_that_nothing_divides_are_counted(trino, tmp_path):
    begin, end = at("08:10"), at("09:50")
    states = flight("3c0001", "SAME", EDDF, EDDH, begin, end)
    rows = [
        in_list("3c0001", "SAME", "EDDF", "EDDH", begin, at("09:03")),
        in_list("3c0001", "SAME", "EDDH", "EDDF", at("09:00"), end),
    ]
    dataset = of_airport(trino, tmp_path / "eddh", rows, states)
    (note,) = [note for note in dataset.manifest["download"]["notes"] if "overlaps" in note]
    assert note.startswith("The time of 2 flights of EDDH overlaps with another flight of the same aircraft")


def track(begin: int, end: int, callsign: str) -> list[dict]:
    return flight("3c0001", callsign, EDDH, EDDF, begin, end)


@pytest.mark.parametrize(("origin", "ours"), [("EDDH", ["OUT1", "BACK2"]), ("EDDM", ["BACK2"])])
def test_neither_the_end_nor_the_next_beginning_is_known(trino, tmp_path, origin, ours):
    """The way out ends nobody knows when, and so begins the way back. If the way out was from elsewhere, it is left out."""
    states = track(at("08:10"), at("08:50"), "OUT1") + track(at("10:30"), at("11:20"), "BACK2")
    rows = [
        in_list("3c0001", "OUT1", origin, None, at("08:10"), at("08:50")) | {"lastseen": None},
        in_list("3c0001", "BACK2", None, "EDDH", 0, at("11:20")) | {"firstseen": None},
    ]
    dataset = of_airport(trino, tmp_path / "eddh", rows, states, hours=4, every=1)
    everything = {
        "OUT1": ("3c0001", "OUT1", "EDDH", None, "08:09", "08:49"),
        "BACK2": ("3c0001", "BACK2", None, "EDDH", "10:29", "11:19"),
    }
    assert flights(dataset) == [everything[name] for name in ours]
    assert dataset.sql("SELECT count(*) FROM points").fetchall()[0][0] >= sum(
        {"OUT1": 2400, "BACK2": 3000}[name] for name in ours
    )
    notes = " ".join(dataset.manifest["download"]["notes"])
    assert f"For {len(ours)} of these flights the time is missing on both sides" in notes


@pytest.mark.parametrize(
    ("began", "ended"),
    [
        (at("06:00"), at("12:20")),  # the way out has begun long before the chosen hours
        (at("09:10"), at("15:30")),  # the way back ends long after them
    ],
)
def test_flights_at_the_edge_of_the_chosen_hours(trino, tmp_path, began, ended):
    """Nobody has asked for positions before 9 and after 13 o'clock, so that is no pause that counts."""
    states = track(max(began, at("09:00")), at("09:50"), "OUT1") + track(at("11:30"), ended, "BACK2")
    rows = [
        in_list("3c0001", "OUT1", "EDDH", None, began, at("09:50")) | {"lastseen": None},
        in_list("3c0001", "BACK2", None, "EDDH", 0, ended) | {"firstseen": None},
    ]
    dataset = of_airport(trino, tmp_path / "eddh", rows, states, start="09:00", hours=4)
    assert [row[1:4] for row in flights(dataset)] == [("OUT1", "EDDH", None), ("BACK2", None, "EDDH")]


@pytest.mark.parametrize("between", ["EDDM", "EDDH"])
def test_flight_that_was_over_before_the_chosen_hours(trino, tmp_path, between):
    """What the list knows of 7 o'clock ends the flight of 3 o'clock, for which it knows no end."""
    states = track(at("09:20"), at("12:00"), "LONG")
    rows = [
        in_list("3c0001", "OUT1", "EDDH", None, at("03:00"), at("04:00")) | {"lastseen": None},
        in_list("3c0001", "KNOWN", between, "EDDF", at("07:00"), at("08:50")),
        in_list("3c0001", "LONG", "EDDF", "KJFK", at("09:20"), at("23:00")) | {"firstseen": None},
    ]
    with pytest.raises(vz.DownloadError, match="no positions of flights to or from EDDH"):
        of_airport(trino, tmp_path / "eddh", rows, states, start="09:00", hours=4)
    assert trino.hours_asked() == []


def test_doubled_landing_keeps_its_last_minutes(trino, tmp_path):
    _, known = usual_traffic()
    double = [known[0] | {"lastseen": at("09:16")}, known[0] | {"firstseen": None}]
    dataset = of_airport(trino, tmp_path / "eddh", double)
    assert flights(dataset) == [("3c0001", "INV1", "EDDF", "EDDH", "08:19", "09:19")]
    assert "does not know when" not in " ".join(dataset.manifest["download"]["notes"])


def test_notes_only_on_flights_of_the_recording(trino, tmp_path):
    """The last hour was never downloaded, so what is not known of its flights does not matter."""
    trino.page_rows = 100_000
    # Refused, the flights and their page, 8 o'clock and its page, then 9 o'clock, also in smaller pieces.
    trino.faults = [None] * 5 + [too_long()] * 4
    _, known = usual_traffic()
    listed = [known[0], known[1] | {"lastseen": None}]
    dataset = of_airport(trino, tmp_path / "eddh", listed, hours=2)
    notes = " ".join(dataset.manifest["download"]["notes"])
    assert "The recording ends at 09:00" in notes
    assert "does not know when" not in notes


def test_same_flight_with_other_seconds_in_a_recording(trino, tmp_path):
    _, known = usual_traffic()
    double = known[0] | {"firstseen": known[0]["firstseen"] + 4, "lastseen": known[0]["lastseen"] - 3}
    assert len(flights(of_airport(trino, tmp_path / "eddh", [*known, double], every=1))) == 4


def test_useless_rows_are_counted(trino, tmp_path):
    _, known = usual_traffic()
    useless = [
        known[0] | {"firstseen": None, "lastseen": None},
        known[0] | {"icao24": None},
        known[4] | {"icao24": "zz"},  # not at this airport
    ]
    dataset = of_airport(trino, tmp_path / "eddh", [*known, *useless])
    (note,) = [note for note in dataset.manifest["download"]["notes"] if "no usable" in note]
    assert note.startswith("In the lists of these days 2 flights of EDDH had no usable address or time.")
    assert "Nobody can say whether they fall into the chosen hours" in note


# --- Breaks -----------------------------------------------------------------------------------------------------------


def test_goes_on_after_a_break(trino, tmp_path):
    # The query for 8 o'clock and its page. What comes before it, the question for a guess, has no faults.
    trino.faults = [None] * 2 + [("status", 503)] * 4
    with pytest.raises(vz.DownloadError, match="cannot be reached .* the same download continues with it"):
        get(tmp_path / "day", start="08:00", hours=3)
    assert names(working(tmp_path)) == [
        ".pace.json",
        "in-use.lock",
        "states-20250710T0800-20250710T0900.parquet",
    ]
    trino.queries = []
    dataset = get(tmp_path / "day", start="08:00", hours=3)
    assert trino.hours_asked() == [9, 10]
    assert dataset.sql("SELECT count(DISTINCT icao24) FROM flights").fetchall() == [(3,)]
    assert names(tmp_path) == ["day"]


def test_airport_goes_on_with_the_same_list(trino, tmp_path):
    trino.faults = [None] * 5 + [("status", 503)] * 4
    with pytest.raises(vz.DownloadError):
        get(tmp_path / "eddh", None, airport="EDDH", start="08:00", hours=3)
    trino.queries = []
    get(tmp_path / "eddh", None, airport="EDDH", start="08:00", hours=3)
    assert trino.hours_asked() == [9, 10]
    assert len(trino.queries) == 2


def test_damaged_file_is_fetched_again(trino, tmp_path):
    trino.faults = [None] * 2 + [("status", 503)] * 4
    with pytest.raises(vz.DownloadError):
        get(tmp_path / "day", start="08:00", hours=3)
    file = next(working(tmp_path).glob("states-*"))
    file.write_bytes(file.read_bytes()[:100])
    trino.queries = []
    get(tmp_path / "day", start="08:00", hours=3)
    assert trino.hours_asked() == [8, 9, 10]


def test_cancel_ends_the_query(trino, tmp_path):
    def cancel(fraction: float, text: str) -> None:
        if "(piece 2 of" in text and "positions" in text:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        vz.download(
            "opensky-history",
            tmp_path / "day",
            area=EVERYWHERE,
            accept_terms=True,
            progress=cancel,
            **{"date": DATE, "start": "08:00", "hours": 3},
        )
    assert len(trino.ended) == 1
    assert not trino.running
    assert names(working(tmp_path)) == [
        ".pace.json",
        "in-use.lock",
        "states-20250710T0800-20250710T0900.parquet",
    ]


def limit() -> tuple[str, dict]:
    error = {"errorName": "GENERIC_USER_ERROR", "message": "Exceeded scan limit of 100GB"}
    return "answer", {"id": "q", "error": error}


def test_scan_limit_keeps_what_is_there(trino, tmp_path, monkeypatch):
    trino.page_rows = 100_000
    # The query for 8 o'clock, its page, the query for 9 o'clock.
    trino.faults = [None, None, None, limit()]
    dataset = get(tmp_path / "day", start="08:00", hours=3)
    assert trino.hours_asked() == [8, 9]  # neither repeated nor continued
    note = dataset.manifest["download"]["notes"][0]
    assert note.startswith("The recording ends at 09:00 on 2025-07-10 UTC instead of 11:00 on 2025-07-10. ")
    assert "100 GB" in note
    assert "do not repeat this download" in note


def too_long() -> tuple[str, dict]:
    error = {"errorName": "EXCEEDED_TIME_LIMIT", "message": "Query exceeded maximum time limit of 5.00m"}
    return "answer", {"id": "q", "error": error}


@pytest.mark.parametrize("fault", [too_long(), limit()])
def test_flights_are_not_listed_again_after_a_stop(trino, tmp_path, fault):
    trino.page_rows = 100_000
    # Refused without a token, the list, its page; then each query for positions.
    trino.faults = [None, None, None, *[fault] * 4]
    with pytest.raises(vz.DownloadError, match="has not answered a query") as caught:
        get(tmp_path / "eddh", None, airport="EDDH")
    assert "kept for" not in str(caught.value)
    trino.faults = []
    get(tmp_path / "eddh", None, airport="EDDH")
    assert sum("SELECT icao24, callsign, firstseen" in sql for sql in trino.queries) == 1


@pytest.mark.parametrize("fault", [too_long(), limit()])
def test_empty_hours_are_not_asked_for_again_after_a_stop(trino, tmp_path, fault):
    trino.page_rows = 100_000
    # Two requests for 6 and for 7 o'clock each, and then the queries for 8.
    trino.faults = [None] * 4 + [fault] * 4
    with pytest.raises(vz.DownloadError, match="has not answered a query") as caught:
        get(tmp_path / "day", start="06:00", hours=3)
    assert "kept for" not in str(caught.value)
    trino.faults, trino.queries = [], []
    dataset = get(tmp_path / "day", start="06:00", hours=3)
    assert set(trino.hours_asked()) == {8}
    assert "has no aircraft between 2025-07-10 06:00 and 08:" in " ".join(
        dataset.manifest["download"]["notes"]
    )


def test_fresh_empty_hours_are_asked_for_again_after_a_stop(trino, tmp_path, monkeypatch):
    monkeypatch.setattr(history, "_now", lambda: dt.datetime.fromtimestamp(at("12:00"), dt.UTC))
    trino.page_rows = 100_000
    trino.faults = [None] * 4 + [too_long()] * 4
    with pytest.raises(vz.DownloadError, match="longer than it may"):
        get(tmp_path / "day", start="06:00", hours=3)
    trino.faults, trino.queries = [], []
    get(tmp_path / "day", start="06:00", hours=3)
    assert sorted(set(trino.hours_asked())) == [6, 7, 8]


def test_scan_limit_at_once(trino, tmp_path):
    """An hour is the least that OpenSky reads, so nothing else is tried."""
    trino.faults = [limit()]
    with pytest.raises(vz.DownloadError, match="do not repeat this download.*contact@opensky") as caught:
        get(tmp_path / "day")
    assert "continues" not in str(caught.value)
    assert len(trino.queries) == 0


def test_token_runs_out_between_the_hours(trino, tmp_path):
    trino.page_rows = 100_000
    trino.faults = [None, None, ("expire", None)]
    dataset = get(tmp_path / "day", start="08:00", hours=3)
    assert dataset.sql("SELECT count(DISTINCT icao24) FROM flights").fetchall() == [(3,)]
    assert len(trino.logins) == 2


# --- Where the address and the token are ------------------------------------------------------------------------------


def command(out, *more: str) -> subprocess.Popen:
    """``visualizair download`` in a process of its own, as in a terminal."""
    arguments = [
        *(
            sys.executable,
            "-c",
            "import sys; from visualizair.cli import main; sys.exit(main())",
            "download",
            "opensky-history",
            "--out",
            str(out),
            "--accept-terms",
        ),
        *(
            "--set",
            f"date={DATE}",
            "--set",
            "airport=EDDH",
            "--set",
            "traffic=flights",
            "--set",
            "every=5",
            *more,
        ),
    ]
    environment = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.Popen(
        arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment, encoding="utf-8"
    )


def test_command_line(trino, tmp_path):
    """The whole way of a user: the command says where to sign in, and goes on when that has happened."""
    trino.signs_in_after = None
    process, said = command(tmp_path / "eddh"), []
    prefix = f"https://{HOST}/oauth2/token/initiate/"
    for line in process.stdout:
        said.append(line)
        if line.strip().startswith(prefix):
            urllib.request.urlopen(f"{trino.address}/{line.strip().removeprefix('https://')}").read()
    text = "".join(said)
    assert process.wait() == 0, text
    assert text.count(prefix) == 1
    dataset = vz.open(tmp_path / "eddh")
    assert dataset.sql("SELECT count(*) FROM flights WHERE origin = 'EDDH'").fetchall() == [(2,)]
    # Neither the address nor the token is anywhere else.
    secrets = ["oauth2", *trino.tokens]
    for file in (path for path in tmp_path.rglob("*") if path.is_file()):
        content = file.read_bytes()
        assert not any(secret.encode() in content for secret in secrets), file
    assert not any(token in text for token in trino.tokens)


@pytest.mark.skipif(sys.platform == "win32", reason="there is no such signal for one process")
def test_ctrl_c_while_the_server_is_silent(trino, tmp_path):
    trino.faults = [None, None, ("stall", 60)]
    process = command(tmp_path / "eddh")
    assert trino.stalled.wait(60)
    process.send_signal(signal.SIGINT)
    text = process.communicate(timeout=30)[0]
    assert process.returncode == 130, text
    assert "the same command continues it" in text
    assert len(trino.ended) == 1
    assert not trino.running


@pytest.mark.skipif(sys.platform == "win32", reason="there is no such signal for one process")
@pytest.mark.parametrize("busy", [1, 99])
def test_second_ctrl_c_while_the_query_is_ended(trino, tmp_path, busy):
    trino.faults = [None, None, ("stall", 60)]
    trino.delete_faults = [503] * busy
    process = command(tmp_path / "eddh")
    trino.at_delete = lambda: process.send_signal(signal.SIGINT)
    assert trino.stalled.wait(60)
    process.send_signal(signal.SIGINT)
    text = process.communicate(timeout=30)[0]
    assert process.returncode == 130, text
    assert "the same command continues it" in text
    assert ("could not be ended. It may still run there" in text) == (busy == 99)
    assert len(trino.running) == (busy == 99)


def test_nothing_private_in_progress_and_errors(trino, tmp_path):
    steps = []
    trino.faults = [None] * 3 + [("status", 403)]
    with pytest.raises(vz.DownloadError, match="request-data") as caught:
        vz.download(
            "opensky-history",
            tmp_path / "day",
            area=AREA,
            accept_terms=True,
            progress=lambda fraction, text: steps.append(text),
            **{"date": DATE, "start": "08:00", "hours": 2},
        )
    said = " ".join([*steps, str(caught.value)])
    assert "Waiting for your sign-in" in said
    assert not any(secret in said for secret in ["oauth2", *trino.tokens])


# --- Choices ----------------------------------------------------------------------------------------------------------


def test_estimate():
    one = estimate()
    assert one.text.startswith("One query. How long they take") is False
    assert one.text.startswith("One query. How long it takes depends on how busy OpenSky is.")
    assert "sign in to OpenSky in your browser" in one.text
    assert (one.name, one.size) == ("opensky-2025-07-10-0900-1h", None)
    assert "This is a lot" not in estimate(hours=24).text
    assert "This is a lot: 25 hours" in estimate(hours=25).text
    assert "area is large" in estimate(vz.Area(west=-10, south=35, east=30, north=70)).text
    assert estimate(None, airport="EDDH").name == "opensky-EDDH-2025-07-10-0900-1h"


GERMANY = vz.Area(west=5.8, south=47.2, east=15.1, north=55.1)
EUROPE = vz.Area(west=-12, south=34, east=35, north=71)
WORLD = vz.Area(west=-180, south=-90, east=180, north=90)


@pytest.mark.parametrize(
    ("area", "hours"),
    [
        (GERMANY, 72),
        (EUROPE, 3),
        (vz.Area(west=9, south=53.2, east=11, north=54.2), 168),
        (vz.Area(west=179, south=-18, east=-179, north=-17), 168),
        (vz.Area(west=9, south=53, east=9, north=54), 168),
        (vz.Area(west=9, south=53.2, east=11, north=54.2), 744),
    ],
)
def test_usual_amounts_fit(area, hours):
    assert estimate(area, hours=hours).name


@pytest.mark.parametrize(
    ("area", "hours", "field", "text"),
    [
        (WORLD, 1, "area", "too large even for one hour"),
        (WORLD, 168, "area", "too large even for one hour"),
        # Nearly nothing, but the margin around them makes much of it.
        (vz.Area(west=10, south=-90, east=10, north=90), 168, "hours", "this area 620 with the small margin"),
        (
            vz.Area(west=-180, south=0, east=180, north=0.05),
            168,
            "hours",
            "this area 126 with the small margin",
        ),
        (
            vz.Area(west=-180, south=-60, east=179.5, north=75),
            1,
            "area",
            "Choose at most 6,500 square degrees",
        ),
        (
            GERMANY,
            168,
            "hours",
            "^7 days of this area .* up to 80 hours, and 7 days fit for up to 38 square degrees",
        ),
        (EUROPE, 24, "hours", "up to 3 hours, and 24 hours fit for up to 270 square degrees"),
    ],
)
def test_too_much_for_one_download(area, hours, field, text):
    with pytest.raises(vz.DownloadError, match=text) as caught:
        estimate(area, hours=hours)
    assert caught.value.field == field
    assert "suspends accounts" in str(caught.value)
    assert "contact@opensky-network.org" in str(caught.value)
    # Only the flights of an airport, or some aircraft.
    assert estimate(area, hours=hours, airport="EDDH", traffic="flights").name
    assert estimate(area, hours=hours, aircraft="3c6444").name
    if area == WORLD:
        assert estimate(area, hours=hours, airport="EDDH").name  # the smaller of the two counts


def test_too_much_is_not_downloaded(trino, tmp_path):
    with pytest.raises(vz.DownloadError, match="too large"):
        get(tmp_path / "world", (-180, -90, 180, 90), hours=168)
    assert trino.asked == []


@pytest.mark.parametrize(
    ("options", "field", "text"),
    [
        ({"date": "2015-12-31"}, "date", "from 2016-01-01 on"),
        ({"date": "2999-01-01"}, "date", "not over yet"),
        ({"date": "9999-12-31", "hours": 48}, "date", "no recordings of this day"),
    ],
)
def test_impossible_times(options, field, text):
    with pytest.raises(vz.DownloadError, match=text) as caught:
        estimate(**options)
    assert caught.value.field == field


def test_needs_an_area_or_something_else():
    with pytest.raises(vz.DownloadError, match="Needs an airport, a list of aircraft or an area.") as caught:
        estimate(None)
    assert caught.value.field == "area"
    for enough in ({"airport": "EDDH"}, {"aircraft": "3c6444"}, {"airport": "EDDH", "traffic": "flights"}):
        assert estimate(None, **enough).name


@pytest.mark.parametrize(
    ("options", "area", "field", "text"),
    [
        ({"airport": "QQQQ"}, None, "airport", "list of airports has no QQQQ"),
        ({"traffic": "flights"}, HAMBURG, "airport", "to and from which airport"),
        (
            {"airport": "EDDM"},
            HAMBURG,
            "area",
            "EDDM with 25 NM around it is not in this area. Empty the area",
        ),
        (
            {"min_altitude": 20_000, "max_altitude": 10_000},
            HAMBURG,
            "min_altitude",
            "above 20,000 and below 10,000",
        ),
        ({"airport": "EDDH", "traffic": "flights", "hours": 169}, None, "hours", "can have 7 days at most"),
        ({"aircraft": "3c6444", "days": 8}, None, "days", "A list of aircraft can have 7 days at most"),
        ({"aircraft": "3c6444", "days": 8}, vz.Area(west=0, south=40, east=20, north=60), "days", "7 days"),
        ({"airport": "EDDH", "radius": 100, "days": 31}, None, "days", "with this radius"),
    ],
)
def test_choices_that_do_not_fit(options, area, field, text):
    with pytest.raises(vz.DownloadError, match=text) as caught:
        estimate(area, **options)
    assert caught.value.field == field


def test_no_limit_of_a_week_in_a_small_area():
    assert estimate(HAMBURG, aircraft="3c6444", days=31).name
    assert estimate(None, airport="EDDH", days=31).name == "opensky-EDDH-2025-07-10-31d"


@pytest.mark.parametrize(
    ("options", "name"),
    [
        ({"radius": 25}, "opensky-EDDH-2025-07-10-1d"),
        ({"radius": 80}, "opensky-EDDH-80NM-2025-07-10-1d"),
        ({"traffic": "flights"}, "opensky-EDDH-flights-2025-07-10-1d"),
        (
            {"traffic": "flights", "radius": 80},
            "opensky-EDDH-flights-2025-07-10-1d",
        ),  # it does not count there
        ({"squawk": "7000"}, "opensky-EDDH-7000-2025-07-10-1d"),
        ({"squawk": "7000 7600, 7700"}, "opensky-EDDH-3-codes-2025-07-10-1d"),
        ({"aircraft": "3C6444"}, "opensky-EDDH-3c6444-2025-07-10-1d"),
        ({"max_altitude": 10_000}, "opensky-EDDH-below-10000ft-2025-07-10-1d"),
        ({"min_altitude": 5000}, "opensky-EDDH-above-5000ft-2025-07-10-1d"),
        (
            {"min_altitude": 5000, "max_altitude": 10_000, "every": 10},
            "opensky-EDDH-5000-10000ft-every-10s-2025-07-10-1d",
        ),
    ],
)
def test_names_of_different_downloads(options, name):
    """Two of the same day must not get in each other's way."""
    assert estimate(None, airport="EDDH", days=1, **options).name == name


def test_longest_name_is_a_name_of_a_folder():
    """vz.Estimate takes no others."""
    many = {"squawk": " ".join(f"{code:04o}" for code in range(20))}
    many["aircraft"] = " ".join(f"{address:06x}" for address in range(50))
    limits = {"min_altitude": 99_000, "max_altitude": 100_000}
    assert len(estimate(None, airport="EDDH", radius=80, every=10, **many, **limits).name) < 100


def test_airport_that_is_none():
    """The engine's list has it at the North Pole."""
    with pytest.raises(vz.DownloadError, match="The list of airports has no XXXX") as caught:
        estimate(None, airport="xxxx")
    assert caught.value.field == "airport"


def test_fresh_hours_get_a_warning(trino, tmp_path, monkeypatch):
    now = dt.datetime.fromtimestamp(at("12:00"), dt.UTC)
    monkeypatch.setattr(history, "_now", lambda: now)
    assert "less than two days old" in estimate().text
    dataset = get(tmp_path / "day")
    assert "less than two days after" in dataset.manifest["download"]["notes"][-1]


@pytest.mark.parametrize(
    "given",
    [
        {"airport": "HAM"},
        {"airport": "EDD'"},
        {"airport": "ED H"},
        {"airport": "ÄDDH"},
        {"airport": 5},
        {"start": "24:00"},
        {"start": "9"},
        {"start": "09:00:00"},
        {"start": 9},
        {"hours": 0},
        {"hours": 745},
        {"days": 32},
        {"days": -1},
        {"radius": 4},
        {"radius": 101},
        {"traffic": "all"},
        {"squawk": "7008"},
        {"squawk": "700"},
        {"squawk": "7000' OR 1=1"},
        {"squawk": " ".join(f"{number:04o}" for number in range(21))},
        {"aircraft": "3c644"},
        {"aircraft": "3c6444') --"},
        {"aircraft": "DLH123"},
        {"aircraft": 5},
        {"aircraft": ",".join(f"{number:06x}" for number in range(51))},
        {"max_altitude": -1},
        {"every": 3},
        {"date": "yesterday"},
    ],
)
def test_wrong_choices(given):
    with pytest.raises(ValidationError):
        Options(**given)


def test_choices_are_put_in_order():
    options = Options(airport=" eddh", start="9:05", squawk="7000  1000,7000;", aircraft="3C6444,\n4b1815 ")
    assert (options.airport, options.start) == ("EDDH", "09:05")
    assert (options.squawk, options.aircraft) == ("7000, 1000", "3c6444, 4b1815")
    assert (options.codes, options.addresses) == (["7000", "1000"], ["3c6444", "4b1815"])
    assert Options(squawk=33).codes == ["0033"]


def test_few_people_need_these():
    """The page folds them away."""
    fields = Options.model_json_schema()["properties"]
    assert [name for name, field in fields.items() if field.get("advanced")] == [
        *("every", "min_altitude", "max_altitude", "squawk", "aircraft")
    ]


def test_wrong_choice_from_the_command_line(trino, tmp_path, capsys):
    code = main(
        [
            "download",
            "opensky-history",
            "--set",
            "airport=HAM",
            "--out",
            str(tmp_path / "x"),
            "--accept-terms",
        ]
    )
    assert code != 0
    assert "airport: needs the ICAO code with four letters" in capsys.readouterr().err
    assert trino.asked == []


@pytest.mark.parametrize(
    ("box", "texts"),
    [
        ((9, 53, 11, 54), ["lat BETWEEN 52.850000 AND 54.150000", "lon BETWEEN 8.743"]),
        ((170, -10, -170, 10), ["(lon >= 169.8", " OR lon <= -169.8"]),
        ((179.9, 0, 180, 1), ["(lon >= 179.7", " OR lon <= -179.8"]),
        ((-180, -90, 180, 90), ["lat BETWEEN -90.000000 AND 90.000000", "lon IS NOT NULL"]),
    ],
)
def test_area_in_a_query(box, texts):
    area = vz.Area(**dict(zip(("west", "south", "east", "north"), box, strict=True)))
    sql = " AND ".join(queries.box_sql(Box.of(area)))
    for text in texts:
        assert text in sql


def test_same_licence_as_a_file_of_opensky():
    assert named_profile("opensky-state-vectors").licence == about.LICENCE
    assert OpenskyHistory.hosts == (client.HOST, client.LOGIN_HOST)
    assert about.ACCESS in OpenskyHistory.note
    assert OpenskyHistory.keys_url == about.ACCESS


def test_plugin_loads_nothing_heavy():
    code = (
        "import sys, visualizair; before = set(sys.modules); import visualizair_downloads.plugin;"
        "print([m for m in set(sys.modules) - before if m.endswith(('trino', 'transport')) or m.startswith('pyarrow.parquet')])"
    )
    said = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert said.strip() == "[]"
