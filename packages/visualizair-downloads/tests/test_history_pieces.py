"""How ``opensky-history`` divides its work: queries that take time, are ended, and go on with less. The clock is invented."""

from __future__ import annotations

import datetime as dt
import json
import math

import pyarrow.parquet as pq
import pytest
import visualizair as vz
from invented_trino import DAY, EDDH, Load, at, flight, in_list, usual_traffic
from visualizair.sources.download import DownloadContext

from visualizair_downloads.opensky import history
from visualizair_downloads.opensky import trino as client
from visualizair_downloads.opensky.choices import Options
from visualizair_downloads.opensky.history import OpenskyHistory

DATE = "2025-07-10"
GERMANY = (5.8, 47.2, 15.1, 55.1)
EUROPE = (-12.0, 34.0, 35.0, 71.0)
#: How a query can end before it is over. The last one means that OpenSky never ends it, so we do.
ENDS = [
    *("EXCEEDED_TIME_LIMIT", "ADMINISTRATIVELY_KILLED", "ADMINISTRATIVELY_PREEMPTED", "USER_CANCELED"),
    *("ABANDONED_QUERY", "EXCEEDED_CPU_LIMIT", "CLUSTER_OUT_OF_MEMORY", "gone", ""),
]


@pytest.fixture
def load(trino, monkeypatch) -> Load:
    """Queries take time, and nobody waits for it."""
    trino.load = Load()
    trino.page_rows = 100_000
    trino.fill(circles(3), usual_traffic()[1])
    monkeypatch.setattr(client, "time", trino.load.clock)
    monkeypatch.setattr(history, "PAUSE_S", (1.0, 10.0))
    return trino.load


def circles(days: int) -> list[dict]:
    """An aircraft that flies around Hamburg for days, with a position every 20 seconds."""
    (one, *_) = flight("3c0009", "ROUND", EDDH, (53.7, 9.99), DAY, DAY + 10)
    rows = []
    for moment in range(DAY, DAY + days * 86_400, 20):
        angle = moment / 600
        rows.append(
            one
            | {"time": moment, "hour": moment - moment % 3600, "onground": False}
            | {"lat": 53.63 + 0.2 * math.sin(angle), "lon": 9.99 + 0.3 * math.cos(angle)}
            | {"baroaltitude": 1500.0, "geoaltitude": 1540.0}
            | {"lastposupdate": moment - 0.3, "lastcontact": moment - 0.1}
        )
    return rows


def get(out, area=None, **options) -> vz.Dataset:
    said = options.pop("said", None)
    return vz.download(
        "opensky-history",
        out,
        area=area,
        accept_terms=True,
        keep=True,
        progress=lambda fraction, text: said.append((fraction, text)) if said is not None else None,
        **{"date": DATE, **options},
    )


def times_in(folder) -> list[int]:
    return [
        time
        for file in sorted(folder.glob("states-*.parquet"))
        for time in pq.read_table(file)["time"].to_pylist()
    ]


def is_complete(folder, begin: int, end: int) -> bool:
    """Each position once, and none is missing."""
    return times_in(folder) == list(range(begin, end, 20))


def ended(load) -> list[str]:
    return [how for *_, how in load.log if how]


def minutes(trino) -> list[int]:
    return [(end - begin) // 60 for begin, end in trino.pieces()]


# --- Usual requests ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shorter_reads_less", [True, False])
@pytest.mark.parametrize(
    ("area", "options", "queries"),
    [
        (None, {"airport": "EDDH", "days": 1}, (1, 1)),
        (None, {"airport": "EDDH", "days": 3, "max_altitude": 10_000}, (3, 3)),
        ((6.6, 51.3, 11.6, 53.9), {"days": 1}, (5, 24)),  # Lower Saxony
        (GERMANY, {"hours": 3}, (4, 10)),
        (EUROPE, {"hours": 1}, (4, 13)),
    ],
)
def test_usual_requests(trino, load, tmp_path, area, options, queries, shorter_reads_less):
    load.shorter_reads_less = shorter_reads_less
    get(tmp_path / "x", area, **options)
    assert queries[0] <= len(trino.queries) <= queries[1]
    assert not ended(load)
    assert max(ran for _, ran, *_ in load.log) <= 180
    assert trino.at_once == 1
    begin, end = Options(date=DATE, **options).period()
    assert is_complete(tmp_path / "x-download", begin, end)
    fewest, most = expected(area, **options)
    assert fewest <= len(trino.queries) <= most


def expected(area, **options) -> tuple[int, int]:
    from visualizair_downloads.opensky.choices import boxes_of
    from visualizair_downloads.opensky.pace import Pace

    chosen = Options(date=DATE, **options)
    boxes = boxes_of(
        chosen, area and vz.Area(**dict(zip(("west", "south", "east", "north"), area, strict=True)))
    )
    return Pace(history._first_seconds(chosen, boxes)).queries(*chosen.period())


def test_an_hour_is_not_read_again_and_again(trino, load, tmp_path):
    """If ten minutes cost as much reading as an hour, whole hours follow."""
    load.shorter_reads_less = False
    get(tmp_path / "x", GERMANY, hours=4)
    assert minutes(trino)[0] == 10
    assert minutes(trino)[-3:] == [60, 60, 60]
    assert json.loads((tmp_path / "x-download" / ".pace.json").read_text())["pace"]["reads_less"] is False


def test_query_for_a_day_around_an_airport(trino, load, tmp_path):
    """This one is known to work."""
    get(tmp_path / "x", airport="EDDH", days=1, max_altitude=10_000)
    (sql,) = trino.queries
    assert (
        f"WHERE hour >= {DAY} AND hour <= {DAY + 23 * 3600} AND time >= {DAY} AND time < {DAY + 86_400}"
        in sql
    )
    # 25 NM to each side, and no margin around it.
    assert "lat BETWEEN 53.213" in sql
    assert "AND 54.047" in sql
    assert "lon BETWEEN 9.28" in sql
    assert "AND 10.69" in sql
    assert "(baroaltitude <= 3048.5 OR baroaltitude IS NULL OR onground)" in sql


# --- Queries that are ended -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ENDS)
def test_goes_on_with_less(trino, load, tmp_path, how):
    """A day would take 460 seconds. The recording is complete all the same."""
    load.slowness = 4.0
    load.kills_with, load.most_s = (how, 200.0) if how else ("", math.inf)
    said = []
    dataset = get(tmp_path / "x", airport="EDDH", days=1, said=said)
    assert minutes(trino)[:2] == [24 * 60, 6 * 60]
    assert ended(load) == [how or "DELETE"]
    assert len(set(trino.queries)) == len(trino.queries)  # none twice
    assert trino.at_once == 1
    assert not trino.running
    assert is_complete(tmp_path / "x-download", DAY, DAY + 86_400)
    assert not any("ends at" in note for note in dataset.manifest["download"]["notes"])
    assert any("Going on with 6 hours after a pause" in text for _, text in said)
    fractions = [fraction for fraction, _ in said]
    assert fractions == sorted(fractions)


@pytest.mark.parametrize("how", ENDS)
def test_nothing_works(trino, load, tmp_path, how):
    load.slowness = 1000.0
    load.kills_with, load.most_s = (how, 200.0) if how else ("", math.inf)
    with pytest.raises(vz.DownloadError) as caught:
        get(tmp_path / "x", airport="EDDH", days=1)
    text = str(caught.value)
    assert minutes(trino) == [24 * 60, 6 * 60, 60, 30]
    assert "It was tried with 24 hours, 6 hours, 1 hour and 30 minutes." in text
    assert "Choose a smaller radius, fewer hours or one position every 10 seconds." in text
    assert "the same download can work at another time" in text
    assert "kept for" not in text
    # Later the same download begins with what has not been tried yet.
    trino.queries.clear()
    load.slowness = 1.0
    get(tmp_path / "x", airport="EDDH", days=1)
    assert minutes(trino)[0] == 15
    assert is_complete(tmp_path / "x-download", DAY, DAY + 86_400)


def test_stops_before_it_reads_the_same_hour_too_often(trino, load, tmp_path):
    load.slowness, load.shorter_reads_less = 10.0, False
    dataset = get(tmp_path / "x", EUROPE, hours=1)
    assert minutes(trino) == [5, 2, 1]
    note = dataset.manifest["download"]["notes"][0]
    assert note.startswith("The recording ends at 09:03 on 2025-07-10 UTC instead of 10:00")
    assert "reads as much for some minutes as for the whole hour" in note
    assert "Choose a smaller area, the surroundings of an airport or one position every 10 seconds." in note


def test_stops_in_the_middle_and_keeps_what_is_there(trino, load, tmp_path):
    usual = load.of
    load.of = lambda sql: usual(sql) if f"time >= {DAY + 2 * 86_400}" not in sql else (9e9, 9e9, 1.0)
    dataset = get(tmp_path / "x", airport="EDDH", days=3)
    assert minutes(trino) == [1440, 1440, 1440, 360, 60, 30]
    note = dataset.manifest["download"]["notes"][0]
    assert note.startswith(
        "The recording ends at 00:00 on 2025-07-12 UTC instead of 00:00 on 2025-07-13. OpenSky has not"
    )
    assert "because it ran for 4 minutes, after which visualizAIR ends it itself" in note
    assert is_complete(tmp_path / "x-download", DAY, DAY + 2 * 86_400)


def test_three_times_in_a_row_and_not_in_all(trino, load, tmp_path):
    """After each success there are three tries again."""
    usual = load.of
    load.most_s = 200

    def of(sql: str) -> tuple[float, float, float]:
        length = end_of(sql) - begin_of(sql)
        return (900, 900, 1.0) if length > 3600 else usual(sql)

    load.of = of
    get(tmp_path / "x", airport="EDDH", hours=5, start="00:00")
    assert len(ended(load)) >= 1
    assert is_complete(tmp_path / "x-download", DAY, DAY + 5 * 3600)


def begin_of(sql: str) -> int:
    return int(sql.split("time >= ")[1].split()[0])


def end_of(sql: str) -> int:
    return int(sql.split("time < ")[1].split()[0])


def test_scan_limit_of_a_day_is_tried_with_a_quarter(trino, load, tmp_path):
    trino.faults = [("answer", {"error": {"errorName": "EXCEEDED_SCAN_LIMIT", "message": ""}})]
    get(tmp_path / "x", airport="EDDH", days=1)
    assert minutes(trino)[0] == 360
    assert is_complete(tmp_path / "x-download", DAY, DAY + 86_400)


# --- Queries that are ended although they were quick ------------------------------------------------------------------


@pytest.mark.parametrize("shorter_reads_less", [True, False])
@pytest.mark.parametrize("how", ["ADMINISTRATIVELY_KILLED", "ADMINISTRATIVELY_PREEMPTED", "gone"])
def test_one_end_does_not_stop_a_long_download(trino, load, tmp_path, how, shorter_reads_less):
    """Germany for a day. Its hours take 50 seconds, and one of them is ended after 3."""
    load.shorter_reads_less = shorter_reads_less
    load.ends = {12: (3.0, how)}
    dataset = get(tmp_path / "x", GERMANY, start="00:00", hours=24)
    assert ended(load) == [how]
    assert not any("ends at" in note for note in dataset.manifest["download"]["notes"])
    assert is_complete(tmp_path / "x-download", DAY, DAY + 86_400)
    lengths = minutes(trino)
    assert lengths[12:15] == [60, 30, 30]  # the same time in two halves
    assert set(lengths[15:]) == {60}  # and then as before
    assert len(set(trino.queries)) == len(trino.queries)


@pytest.mark.parametrize("which", [0, 1, 2])
def test_one_end_does_not_make_all_that_follow_smaller(trino, load, tmp_path, which):
    load.ends = {which: (20.0, "ADMINISTRATIVELY_KILLED")}
    get(tmp_path / "x", airport="EDDH", days=5)
    halves = [1440, 720, 720]
    assert minutes(trino) == [*[1440] * which, *halves, *[1440] * (4 - which)]


def test_size_recovers_after_a_busy_time(trino, load, tmp_path):
    """The first day comes to a limit, although nothing was wrong with its size."""
    load.ends = {0: (90.0, "EXCEEDED_TIME_LIMIT")}
    get(tmp_path / "x", airport="EDDH", days=6)
    assert minutes(trino)[0:4] == [1440, 360, 360, 360]
    assert minutes(trino)[-3:] == [1440] * 3
    assert len(trino.queries) <= 11


def test_longer_pause_after_somebody_has_ended_a_query(trino, load, tmp_path):
    load.ends = {0: (3.0, "ADMINISTRATIVELY_PREEMPTED")}
    begins = []
    usual = load.of
    load.of = lambda sql: (begins.append(load.clock.now), usual(sql))[1]
    get(tmp_path / "x", airport="EDDH", days=1)
    assert begins[1] - begins[0] >= 30


def test_all_are_ended_after_a_moment(trino, load, tmp_path):
    """Nobody knows why, so the size is not blamed. There are three more tries."""
    load.shorter_reads_less = False
    usual = load.of

    def of(sql: str) -> tuple[float, float, float]:
        if begin_of(sql) >= at("12:00"):
            load.ends[len(trino.pieces()) - 1] = (3.0, "ADMINISTRATIVELY_KILLED")
        return usual(sql)

    load.of = of
    dataset = get(tmp_path / "x", GERMANY, start="08:00", hours=6)
    assert ended(load) == ["ADMINISTRATIVELY_KILLED"] * 4
    note = dataset.manifest["download"]["notes"][0]
    assert note.startswith("The recording ends at 12:00 on 2025-07-10 UTC instead of 14:00")
    assert "Nothing says that the queries were too large. If this happens again, ask OpenSky" in note
    assert "smaller area" not in note
    assert "reads as much" not in note


def test_no_second_query_if_the_first_may_still_run(trino, load, tmp_path):
    load.slowness, load.most_s = 100.0, math.inf
    trino.delete_faults = [503] * 99
    with pytest.raises(vz.DownloadError, match="could not be ended. It may still run"):
        get(tmp_path / "x", airport="EDDH", days=1)
    assert len(trino.queries) == 1


def test_no_query_if_the_guess_may_still_run(trino, load, tmp_path):
    trino.explains_not, trino.delete_faults = "hangs", [500] * 99
    with pytest.raises(vz.DownloadError, match="30 seconds.* could not be ended. It may still run"):
        get(tmp_path / "x", airport="EDDH", days=1)
    assert trino.queries == []


# --- Politeness -------------------------------------------------------------------------------------------------------


def test_pauses_and_what_the_user_sees(trino, load, tmp_path):
    load.waits_s = 40
    said = []
    get(tmp_path / "x", airport="EDDH", days=2, said=said)
    texts = [text for _, text in said]
    assert (
        "Between 2025-07-10 00:00 and 2025-07-11 00:00 UTC (piece 1 of about 2): waits its turn at OpenSky"
        in texts
    )
    running = [text for text in texts if "piece 2 of about 2" in text and "running for 60 s" in text]
    assert running
    assert "positions, running for 60 s, " in running[0]
    assert running[0].endswith("GB read at OpenSky")
    assert any("piece 2 of about 2): a short pause, so that others get their turn" in text for text in texts)


def test_guess_of_the_server_makes_the_first_query_smaller(trino, load, tmp_path):
    trino.guess = 4e12
    get(tmp_path / "x", airport="EDDH", days=1)
    assert len(trino.explained) == 1
    assert minutes(trino)[0] == 180


def test_only_the_guess_is_refused(trino, load, tmp_path):
    trino.explains_not = "PERMISSION_DENIED"
    get(tmp_path / "x", airport="EDDH", days=1)
    assert minutes(trino) == [1440]


@pytest.mark.parametrize("guess", ["NaN", 30e9, None, []])
def test_without_a_guess(trino, load, tmp_path, guess):
    trino.guess = guess
    get(tmp_path / "x", airport="EDDH", days=1)
    assert minutes(trino) == [1440]


def test_server_that_explains_nothing(trino, load, tmp_path):
    trino.explains_not = "SYNTAX_ERROR"
    get(tmp_path / "x", airport="EDDH", days=1)
    assert minutes(trino) == [1440]


# --- A later start ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("forgets_the_pace", [True, False])
def test_goes_on_behind_the_last_piece(trino, load, tmp_path, forgets_the_pace):
    def cancel(fraction: float, text: str) -> None:
        if "piece 4 of" in text and "running" in text:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        vz.download(
            "opensky-history",
            tmp_path / "x",
            area=GERMANY,
            accept_terms=True,
            progress=cancel,
            **{"date": DATE, "hours": 3},
        )
    (folder,) = [path for path in tmp_path.iterdir() if ".download-" in path.name]
    there = len(list(folder.glob("states-*.parquet")))
    assert there == 3
    before = trino.pieces()[:3]
    assert not trino.running
    if forgets_the_pace:  # the next pieces have other lengths
        (folder / ".pace.json").write_text("{")
    trino.queries.clear()
    get(tmp_path / "x", GERMANY, hours=3)
    assert trino.pieces()[0][0] == before[-1][1]
    assert (minutes(trino)[0] <= 10) == forgets_the_pace
    assert is_complete(tmp_path / "x-download", at("09:00"), at("12:00"))


def test_hole_between_pieces_is_filled(trino, load, tmp_path):
    """A damaged file in the middle. What is asked for ends where the next one begins."""
    with pytest.raises(KeyboardInterrupt):
        steps = iter(range(10**6))

        def cancel(fraction: float, text: str) -> None:
            if "piece 5 of" in text and next(steps) > 2:
                raise KeyboardInterrupt

        vz.download(
            "opensky-history",
            tmp_path / "x",
            area=GERMANY,
            accept_terms=True,
            progress=cancel,
            **{"date": DATE, "hours": 3},
        )
    (folder,) = [path for path in tmp_path.iterdir() if ".download-" in path.name]
    second = sorted(folder.glob("states-*.parquet"))[1]
    second.write_bytes(b"nothing")
    trino.queries.clear()
    get(tmp_path / "x", GERMANY, hours=3)
    assert is_complete(tmp_path / "x-download", at("09:00"), at("12:00"))


def test_scan_limit_is_not_met_again(trino, load, tmp_path):
    """What a query may read does not depend on how busy OpenSky is, so quick queries say nothing against it."""
    load.ends = {0: (4.0, "EXCEEDED_SCAN_LIMIT")}
    load.slowness = 0.1
    get(tmp_path / "x", airport="EDDH", days=4)
    assert minutes(trino)[1] == 360
    assert max(minutes(trino)[1:]) == 720


def test_rest_as_a_recording_of_its_own(trino, load, tmp_path):
    """The files are gone after the import, so the note says exactly what is missing."""
    usual, busy = load.of, True
    load.of = lambda sql: (9e9, 9e9, 1.0) if busy and end_of(sql) > at("06:00") else usual(sql)
    dataset = vz.download(
        *("opensky-history", tmp_path / "x"),
        airport="EDDH",
        hours=12,
        start="00:00",
        date=DATE,
        accept_terms=True,
    )
    assert [path.name for path in tmp_path.iterdir()] == ["x"]
    # Twelve hours were too much, and so were the six behind the first six, an hour, its half and its quarter.
    assert minutes(trino) == [720, 360, 360, 60, 30, 15]
    note = dataset.manifest["download"]["notes"][0]
    assert note.startswith("The recording ends at 06:00 on 2025-07-10 UTC instead of 12:00")
    assert "with the same choices except for date=2025-07-10 start=06:00 hours=6." in note
    assert (
        "Do not start the same download again, because it would ask for everything from the beginning."
        in note
    )
    assert "the same download can work" not in note
    trino.queries.clear()
    busy = False
    get(tmp_path / "rest", airport="EDDH", start="06:00", hours=6)
    assert is_complete(tmp_path / "rest-download", at("06:00"), at("12:00"))


@pytest.mark.parametrize(
    ("options", "until", "now", "expected"),
    [
        ({"days": 3}, DAY + 86_400, None, "date=2025-07-11 days=2"),
        ({"days": 3}, at("06:00"), None, "date=2025-07-10 start=06:00 hours=66 days=0"),
        ({"start": "22:00", "hours": 50}, DAY + 86_400, None, "date=2025-07-11 days=2"),
        ({"start": "22:00", "hours": 5}, DAY + 86_400 + 3600, None, "date=2025-07-11 start=01:00 hours=2"),
        ({"start": "09:00", "hours": 3}, at("09:26"), None, "date=2025-07-10 start=09:26 hours=3"),
        # The minutes behind the end are not over yet.
        ({"start": "09:00", "hours": 3}, at("10:26"), at("12:05"), "date=2025-07-10 start=10:00 hours=2"),
    ],
)
def test_choices_for_the_rest(tmp_path, monkeypatch, options, until, now, expected):
    if now:
        monkeypatch.setattr(history, "_now", lambda: dt.datetime.fromtimestamp(now, dt.UTC))
    ctx = DownloadContext(tmp_path)
    fetching = history._Fetching(ctx, Options(date=DATE, airport="EDDH", **options))
    assert f"except for {expected}. " in fetching._rest_text(until)
    # They are choices that work, and nothing is missing between the two recordings.
    rest = Options(**dict(part.split("=") for part in expected.split()))
    begin, end = rest.period()
    assert begin <= until
    assert end >= fetching._end


def test_new_start_after_useless_pieces_asks_again(trino, load, tmp_path):
    """Nothing was found before OpenSky was too slow. The next day it is quick."""
    trino.fill([row for row in circles(1) if row["time"] >= at("09:14")], [])
    load.shorter_reads_less = False
    # Without positions there is no recording, so the folder stays, with what is known of the size.
    load.ends = {number: (25.0, "EXCEEDED_TIME_LIMIT") for number in range(2, 9)}
    with pytest.raises(vz.DownloadError, match="the same download can work at another time of day"):
        get(tmp_path / "x", EUROPE, hours=1)
    (folder,) = [path for path in tmp_path.iterdir() if ".download-" in path.name]
    kept = json.loads((folder / ".pace.json").read_text())["pace"]
    assert kept["most"] < 300
    assert kept["reads_less"] is False
    load.ends = {}
    trino.queries.clear()
    get(tmp_path / "x", EUROPE, hours=1)
    assert minutes(trino) == [4, 8, 17, 17]
    assert is_complete(tmp_path / "x-download", at("09:14"), at("10:00"))


# --- Without any position ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "options",
    [
        {"aircraft": "3c0009"},
        {"airport": "EDDH", "squawk": "0012"},
        {"airport": "EDDH", "min_altitude": 9000},
    ],
)
def test_days_without_a_certain_aircraft_are_usual(trino, load, tmp_path, options):
    """It is there on the fifth day only."""
    rare = [
        row | {"squawk": "0012", "baroaltitude": 3000.0}
        for row in circles(5)
        if row["time"] >= DAY + 4 * 86_400
    ]
    trino.fill(rare, [])
    said = []
    get(tmp_path / "x", days=6, said=said, **options)
    assert is_complete(tmp_path / "x-download", DAY + 4 * 86_400, DAY + 5 * 86_400)
    texts = " ".join(text for _, text in said)
    assert ", none has positions so far)" in texts
    last = said[-10][1]
    assert "none has" not in last


def test_highest_altitude_still_stops(trino, load, tmp_path):
    """Everywhere are aircraft below an altitude, so three days without any mean that something is wrong."""
    trino.fill([], [])
    with pytest.raises(vz.DownloadError, match="has stopped there"):
        get(tmp_path / "x", airport="EDDH", days=7, max_altitude=10_000)
    assert len(trino.queries) == 3


# --- Asking for less --------------------------------------------------------------------------------------------------


def one_minute(icao24: str, begin: str, **values) -> list[dict]:
    (one, *_) = flight(icao24, icao24.upper(), EDDH, (53.8, 9.99), at(begin), at(begin) + 60)
    return [
        one
        | {
            "time": time,
            "lat": 53.6 + (time - at(begin)) / 1000,
            "lastposupdate": time - 0.3,
            "lastcontact": time - 0.1,
        }
        | {"onground": False, "baroaltitude": 1000.0}
        | values
        for time in range(at(begin), at(begin) + 60)
    ]


@pytest.fixture
def several(trino) -> None:
    trino.fill(
        [
            *one_minute("aaaaa1", "09:05", baroaltitude=10_000 * 0.3048, squawk="7000"),
            *one_minute("aaaaa2", "09:05", baroaltitude=10_100 * 0.3048),
            *one_minute("aaaaa3", "09:05", baroaltitude=None),
            *one_minute("aaaaa4", "09:05", baroaltitude=4000.0, onground=True),
            *one_minute("aaaaa5", "09:05", squawk=None, onground=None),
        ],
        [],
    )


@pytest.mark.parametrize(
    ("options", "expected", "note"),
    [
        ({}, "12345", ""),
        (
            {"max_altitude": 10_000},
            "1345",
            "at or below 10,000 ft of barometric altitude, on the ground, or without",
        ),
        ({"min_altitude": 10_000}, "124", "at or above 10,000 ft"),
        ({"min_altitude": 5000, "max_altitude": 10_000}, "1", "between 5,000 and 10,000 ft"),
        ({"squawk": "7000 0033"}, "1", "with the transponder code 7000 or 0033"),
        ({"aircraft": "AAAAA2, aaaaa3"}, "23", "Only 2 aircraft: aaaaa2, aaaaa3."),
    ],
)
def test_conditions(trino, several, tmp_path, options, expected, note):
    dataset = get(tmp_path / "x", airport="EDDH", **options)
    found = dataset.sql("SELECT DISTINCT icao24 FROM flights ORDER BY 1").fetchall()
    assert "".join(row[0][-1] for row in found) == expected
    notes = " ".join(dataset.manifest["download"]["notes"])
    assert "a square that reaches 25 NM from the airport to each side" in notes
    assert note in notes
    assert ("it has a gap here, or it ends" in notes) == ("altitude" in str(options) or "squawk" in options)


def test_aircraft_everywhere(trino, several, tmp_path):
    get(tmp_path / "x", aircraft="aaaaa2")
    (sql,) = trino.queries
    assert "lat IS NOT NULL AND lon IS NOT NULL" in sql
    assert "icao24 IN ('aaaaa2')" in sql


def test_airport_within_an_area(trino, several, tmp_path):
    get(tmp_path / "x", (9.9, 53.5, 11, 54), airport="EDDH")
    assert trino.queries[0].count("lat BETWEEN") == 2


def test_some_aircraft_of_the_flights_of_an_airport(trino, tmp_path):
    get(tmp_path / "x", airport="EDDH", traffic="flights", start="08:00", hours=3, aircraft="3c0003")
    assert all("icao24 IN ('3c0003')" in sql for sql in trino.queries[1:])


# --- The list of flights ----------------------------------------------------------------------------------------------


def test_long_list_of_flights_is_divided(trino, load, tmp_path):
    begin, end = at("09:00"), at("09:50")
    listed = [
        in_list("3c0009", f"F{day}", "EDDH", "EDDH", begin + day * 86_400, end + day * 86_400)
        for day in range(3)
    ]
    trino.fill(circles(3), listed)
    ended_there = ("answer", {"error": {"errorName": "EXCEEDED_TIME_LIMIT", "message": ""}})
    trino.faults = [None, ended_there]  # refused without a token, then the list of three days
    dataset = get(tmp_path / "x", airport="EDDH", traffic="flights", days=3)
    lists = [sql for sql in trino.queries if "SELECT icao24, callsign, firstseen" in sql]
    assert len(lists) == 3
    assert dataset.sql("SELECT count(*) FROM flights").fetchall() == [(3,)]
    assert [begin // 3600 for begin, _ in trino.pieces()] == [9, 33, 57]


def test_list_of_flights_that_never_comes(trino, load, tmp_path):
    ended_there = ("answer", {"error": {"errorName": "ABANDONED_QUERY", "message": ""}})
    trino.faults = [None, *[ended_there] * 9]
    with pytest.raises(
        vz.DownloadError, match="around EDDH instead of its flights, or fewer days. If OpenSky"
    ):
        get(tmp_path / "x", airport="EDDH", traffic="flights", days=3)
    assert len(trino.faults) == 9 - 3  # three days, then one, and this once more


def one_flight(trino) -> None:
    trino.fill(circles(1), [in_list("3c0009", "ROUND", "EDDH", "EDDH", at("09:10"), at("09:50"))])


@pytest.mark.parametrize("how", ["ADMINISTRATIVELY_KILLED", "ADMINISTRATIVELY_PREEMPTED", "ABANDONED_QUERY"])
def test_list_of_a_day_gets_a_second_try(trino, load, tmp_path, how):
    one_flight(trino)
    trino.faults = [None, ("answer", {"error": {"errorName": how, "message": ""}})]
    began = load.clock.now
    dataset = get(tmp_path / "x", airport="EDDH", traffic="flights")
    assert dataset.sql("SELECT count(*) FROM flights").fetchall() == [(1,)]
    assert load.clock.now - began >= 30
    # But not a third one, and no advice that cannot be followed.
    trino.faults = [("answer", {"error": {"errorName": how, "message": ""}})] * 5
    with pytest.raises(vz.DownloadError, match="around EDDH instead of its flights. If OpenSky"):
        get(tmp_path / "y", airport="EDDH", traffic="flights")
    assert len(trino.faults) == 3


def test_list_of_a_day_that_was_too_much_is_not_repeated(trino, load, tmp_path):
    trino.faults = [None, *[("answer", {"error": {"errorName": "EXCEEDED_TIME_LIMIT", "message": ""}})] * 5]
    with pytest.raises(vz.DownloadError, match="It was the one for the list of flights"):
        get(tmp_path / "x", airport="EDDH", traffic="flights")
    assert len(trino.faults) == 4


# --- Before the download ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "area", "text"),
    [
        ({"airport": "EDDH"}, None, "One query. How long it takes"),
        (
            {"airport": "EDDH", "days": 31},
            None,
            "Between 2025-07-10 00:00 and 2025-08-10 00:00 UTC. About 31 queries, more if OpenSky is slow, one after the other"
            " with short pauses.",
        ),
        (
            {"hours": 3},
            GERMANY,
            "Between 5 and 18 queries, one after the other with short pauses. The first one asks for 10 minutes, and the next"
            " ones ask for more if OpenSky is quick.",
        ),
        (
            {"airport": "EDDH", "traffic": "flights", "hours": 24, "start": "00:00"},
            None,
            "One query for the list of flights, and for their positions between 5 and 24 queries",
        ),
    ],
)
def test_estimate(options, area, text):
    box = area and vz.Area(**dict(zip(("west", "south", "east", "north"), area, strict=True)))
    found = OpenskyHistory().estimate(Options(date=DATE, **options), box)
    assert found.text.startswith(text)
    assert "This is a lot" not in found.text


def test_whole_days_leave_no_time_that_did_not_count():
    options = Options(days=2, start="09:00", hours=5)
    assert (options.start, options.hours) == ("00:00", 48)
    begin, end = options.period()
    assert (begin % 86400, end - begin) == (0, 2 * 86400)
