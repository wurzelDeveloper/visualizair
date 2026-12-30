"""The example day against the truth that it was made from. It is made once for all tests of this file."""

from __future__ import annotations

import hashlib
import re
from bisect import bisect
from collections import Counter, defaultdict
from math import hypot
from pathlib import Path

import pyarrow as pa
import pytest
import visualizair as vz
from visualizair.cli import main

import visualizair_testdata.example_day as package
from visualizair_testdata import example
from visualizair_testdata.example_day.day import DATE, write_day
from visualizair_testdata.example_day.flights import DAY_S

MIDNIGHT = DATE.timestamp()


class Made:
    """The dataset, and what is known about its flights."""

    def __init__(self, folder: Path) -> None:
        def write(file: Path):
            self.flights, self.receivers = write_day(file)
            self.recording = hashlib.sha256(file.read_bytes()).hexdigest()
            return self.flights, self.receivers

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(package, "write_day", write)
            self.dataset = example(folder / "deep" / "example-day")
        self.folder = folder


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> Made:
    return Made(tmp_path_factory.mktemp("example"))


@pytest.fixture(scope="module")
def runways(made) -> list[dict]:
    """What the engine says about landings and take-offs, with the operation and the aircraft."""
    of_flight = {row[0]: row[1:] for row in made.dataset.sql("SELECT flight_id, icao24, operation FROM flights").fetchall()}  # fmt: skip
    rows = pa.table(vz.attributes("airports.runways", made.dataset)).to_pylist()
    return [{**row, "aircraft": of_flight[row["flight_id"]][0], "operation": of_flight[row["flight_id"]][1]} for row in rows]  # fmt: skip


def test_dataset(made):
    manifest = made.dataset.manifest
    (source,) = manifest["sources"]
    assert source["name"] == "Made-up example day"
    assert source["licence"]["name"] == "CC0-1.0"
    assert source["licence"]["redistributable"] is True
    assert any("never took place" in note for note in source["notes"])
    assert 1_600 < manifest["counts"]["flights"]["total"] <= len(made.flights)
    assert sum(file["bytes"] for file in manifest["files"]) < 30e6
    # Nothing is left beside it.
    assert [path.name for path in (made.folder / "deep").iterdir()] == ["example-day"]


def test_same_every_time(made, tmp_path):
    write_day(tmp_path / "again.parquet")
    assert hashlib.sha256((tmp_path / "again.parquet").read_bytes()).hexdigest() == made.recording


def test_no_real_aircraft(made):
    """Addresses from a block that no country has, registrations of no country, airlines with four letters."""
    aircraft = {flight.aircraft for flight in made.flights}
    assert all(re.fullmatch(r"d[0-9a-f]{5}", one.address) for one in aircraft)
    assert all(re.fullmatch(r"Q-[A-Z]{4}", one.registration) for one in aircraft)
    assert (
        len({one.address for one in aircraft}) == len({one.registration for one in aircraft}) == len(aircraft)
    )
    for flight in made.flights:
        assert re.fullmatch(r"[A-Z]{4}\d\w{0,3}|Q[A-Z]{4}", flight.callsign), flight.callsign
    seen = made.dataset.sql("SELECT DISTINCT icao24, callsign FROM flights").fetchall()
    assert {row[0] for row in seen} <= {one.address for one in aircraft}
    assert {row[1] for row in seen} <= {flight.callsign for flight in made.flights}


def test_every_kind_of_traffic(made):
    count = Counter(dict(made.dataset.sql("SELECT operation, count(*) FROM flights GROUP BY 1").fetchall()))
    assert set(count) == {
        "airline", "cargo", "business", "private", "training", "glider", "rescue", "parachuting", "survey"
    }  # fmt: skip
    assert count["airline"] > 1000
    ends = dict(made.dataset.sql("SELECT start_reason, count(*) FROM flights GROUP BY 1").fetchall())
    assert ends["area_edge"] > 700  # overflights and arrivals
    assert ends["ground"] > 500
    taxiing = made.dataset.sql(
        "SELECT count(DISTINCT flight_id) FROM points WHERE on_ground AND groundspeed_ms BETWEEN 3 AND 15"
    ).fetchall()
    assert taxiing[0][0] > 700


def test_day_and_night(made):
    per_hour = [0] * 24
    for flight in made.flights:
        if flight.operation == "airline" and 0 <= flight.start < DAY_S:
            per_hour[int(flight.start // 3600)] += 1
    assert max(per_hour[0:3]) * 4 < min(per_hour[8:17])


def test_wrong_values_are_found(made):
    marked = made.dataset.manifest["counts"]["marked"]
    made_wrong = made.receivers.wrong
    # Some of them lie outside of the area, or beside a hole.
    assert 0.4 * made_wrong["position"] < marked["implausible_jump"] <= made_wrong["position"]
    assert 0.7 * made_wrong["altitude"] < marked["implausible_altitude"] <= 1.5 * made_wrong["altitude"]


def test_reception_has_holes(made):
    holes = made.dataset.sql("SELECT count(DISTINCT flight_id) FROM points WHERE gap_before").fetchall()
    assert holes[0][0] > 50


def _matches(made: Made, runways: list[dict], operations: set[str]) -> tuple[Counter, Counter]:
    """How many landings and take-offs of the truth the engine found on the right runway, on none, on a wrong one."""
    found = defaultdict(list)
    for row in runways:
        found[row["aircraft"], row["movement"]].append(row)
    result = {"landing": Counter(), "take-off": Counter()}
    for flight in made.flights:
        for event in flight.events:
            if flight.operation not in operations or event.kind not in result or not 0 <= event.time < DAY_S:
                continue
            near = [
                row
                for row in found[flight.aircraft.address, event.kind]
                if abs(row["time"].timestamp() - MIDNIGHT - event.time) < 240
            ]
            if not near:
                result[event.kind]["missing"] += 1
            elif near[0]["runway"] is None:
                result[event.kind]["unclear"] += 1
            else:
                right = (near[0]["airport"], near[0]["runway"]) == (event.airport, event.runway)
                result[event.kind]["right" if right else "wrong"] += 1
    return result["landing"], result["take-off"]


def test_runways_of_large_airports(made, runways):
    for count in _matches(made, runways, {"airline", "cargo", "business"}):
        assert count.total() > 500
        assert count["wrong"] == 0
        assert count["right"] > 0.97 * count.total()


def test_runways_of_small_airfields(made, runways):
    """Not all of them have a receiver near by."""
    for count in _matches(made, runways, {"private", "glider", "parachuting"}):
        assert count.total() > 140
        assert count["wrong"] == 0
        assert count["right"] > 0.8 * count.total()


def test_times_of_landings_and_take_offs(made, runways):
    """Also in circuits, where the same runway comes again every few minutes."""
    truth = defaultdict(list)
    for flight in made.flights:
        for event in flight.events:
            truth[flight.aircraft.address, event.kind].append(MIDNIGHT + event.time)
    late = defaultdict(list)
    for row in runways:
        if row["runway"] and (times := truth[row["aircraft"], row["movement"]]):
            late[row["operation"]].append(min(abs(row["time"].timestamp() - time) for time in times))
    for operation in ("airline", "private", "training"):
        assert len(late[operation]) > 40
        assert sum(seconds < 35 for seconds in late[operation]) > 0.95 * len(late[operation]), operation


def test_landings_per_runway(made, runways):
    """The counts that a user can read in the page are those that were made."""
    made_up, seen = (
        Counter(
            (event.airport, event.runway)
            for flight in made.flights
            for event in flight.events
            if event.kind == "landing" and event.airport in ("EDDB", "EDDH", "EDDP") and 0 <= event.time < DAY_S
        ),
        Counter((row["airport"], row["runway"]) for row in runways if row["movement"] == "landing" and row["runway"]),
    )  # fmt: skip
    assert len(made_up) == 5  # two pairs of parallel runways, and one of crossing ones
    for runway, count in made_up.items():
        assert count - 5 <= seen[runway] <= count, runway


def test_one_wind_for_the_whole_day(made):
    """Everybody at an airport lands in the same direction."""
    directions = defaultdict(set)
    for flight in made.flights:
        for event in flight.events:
            if event.runway:  # helicopters need none
                directions[event.airport].add(event.runway[:2])
    assert directions["EDDB"] == {"24"}
    assert directions["EDDP"] == {"26"}
    assert all(1 <= len(names) <= 2 for names in directions.values())
    assert all(
        17 <= int(name) <= 33 for names in directions.values() for name in names
    )  # the wind is from the west


def test_separation_on_runways(made):
    """The next landing on a runway is at least two minutes behind."""
    landings = defaultdict(list)
    for flight in made.flights:
        if flight.rules == "IFR":
            for event in flight.events:
                if event.kind == "landing":
                    landings[event.airport, event.runway].append(event.time)
    for times in landings.values():
        times.sort()
        assert all(after - before > 119 for before, after in zip(times, times[1:], strict=False))


def test_nobody_flies_on_top_of_another(made):
    """Flights of one airport never come within 4 km on the same height, except on parallel final approaches."""
    places = defaultdict(list)
    for number, flight in enumerate(made.flights):
        if flight.operation not in ("airline", "cargo"):
            continue
        track = flight.track
        for step in range(int(max(track.t[0], 0) // 20) + 1, int(min(track.t[-1], DAY_S) // 20)):
            i = bisect(track.t, step * 20)
            share = (step * 20 - track.t[i - 1]) / (track.t[i] - track.t[i - 1])
            x, y, h = (line[i - 1] + share * (line[i] - line[i - 1]) for line in (track.x, track.y, track.h))
            if h > 1300:
                places[step].append((x, y, h, number))
    close = set()
    for together in places.values():
        for i, (x, y, h, number) in enumerate(together):
            for x2, y2, h2, other in together[:i]:
                if abs(h - h2) < 250 and hypot(x - x2, y - y2) < 4000:
                    one, two = made.flights[number], made.flights[other]
                    if (
                        {one.origin, one.destination}
                        & {two.origin, two.destination}
                        & {"EDDB", "EDDH", "EDDP", "EDDV"}
                    ):
                        close.add((one.callsign, two.callsign))
    assert len(close) <= 2


def test_speeds_and_heights_fit_the_type(made):
    rows = made.dataset.sql("""
        SELECT typecode, max(altitude_ft) FILTER (altitude_plausible), quantile_cont(groundspeed_kt, 0.99),
            quantile_cont(vertical_rate_fpm, 0.99) FILTER (vertical_rate_fpm > 200)
        FROM points JOIN flights USING (flight_id) WHERE NOT on_ground GROUP BY 1""").fetchall()
    limits = {"A320": (41_000, 540, 3600), "AT76": (25_000, 330, 2000), "C172": (10_000, 150, 1100), "EC35": (2_500, 160, 1600)}  # fmt: skip
    seen = {row[0]: row[1:] for row in rows}
    for typecode, highest in limits.items():
        for value, most in zip(seen[typecode], highest, strict=True):
            assert 0.35 * most < value < most, (typecode, value, most)


def test_existing_folder(tmp_path):
    (tmp_path / "mine").mkdir()
    with pytest.raises(vz.ReaderError, match="already exists"):
        example(tmp_path / "mine")


def test_nothing_is_left_after_a_failure(tmp_path, monkeypatch):
    def fail(file: Path):
        file.write_bytes(b"half")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(package, "write_day", fail)
    with pytest.raises(OSError, match="No space"):
        example(tmp_path / "day")
    assert list(tmp_path.iterdir()) == []


def test_the_download_of_real_days_has_moved(capsys):
    assert main(["testdata", "adsblol", "2023-07-23", "--area", "5.5,47,15.5,55.5"]) == 2
    assert "This moved: visualizair download adsblol-day" in capsys.readouterr().err
