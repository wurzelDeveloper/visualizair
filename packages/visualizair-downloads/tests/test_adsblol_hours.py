"""A few hours of adsb.lol, from a small server on this computer to the finished recording. All traffic is invented."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
import visualizair as vz
from github import archive as archive_of_traces
from heatmaps import archive, callsign, half_hour, half_hours, position, seconds
from visualizair import plugins
from visualizair.cli import main
from visualizair.sources.profiles import available_profiles
from visualizair.sources.readsb import ADSB_LOL_LICENCE

from visualizair_downloads.adsblol import hours

DAY, NEXT = "2026-05-01", "2026-05-02"
TAG = "v2026.05.01-planes-readsb-prod-0"
NEXT_TAG = TAG.replace("05.01", "05.02")
DownloadError = vz.DownloadError


def fetch(out: Path, start: str = "10:00", hours: float = 1, day: str = DAY, **more) -> vz.Dataset:
    return vz.download("adsblol-hours", out, date=day, start=start, hours=hours, **more)


def notes(dataset: vz.Dataset) -> list[str]:
    return dataset.manifest["download"]["notes"]


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def asked_for(github, tag: str = TAG) -> int:
    return sum(path.endswith(".tar") and tag in path for path, _ in github.asked)


@pytest.fixture
def day(github) -> bytes:
    data = archive(half_hours(DAY, "09:40", 100))
    github.release(TAG, data)
    return data


def test_an_hour(github, day, tmp_path):
    steps = []
    dataset = fetch(tmp_path / "hour", progress=lambda fraction, text: steps.append((fraction, text)))
    flights = dataset.sql(
        'SELECT icao24, callsign, kind, epoch(start) % 86400, epoch("end") % 86400 FROM flights ORDER BY 1'
    ).fetchall()
    # From 10:00 on, although the aircraft came earlier.
    assert flights == [(f"d0000{i}", f"TEST{i}", "flight", 36_000, 39_590) for i in range(3)]
    row = dataset.sql(
        "SELECT altitude_m, groundspeed_ms, vertical_rate_ms, track, geoaltitude_m, on_ground, squawk, position_source"
        " FROM points JOIN flights USING (flight_id) WHERE icao24 = 'd00001' LIMIT 1"
    ).fetchall()[0]
    assert row == (pytest.approx(31_000 * 0.3048), pytest.approx(420 * 1852 / 3600), None, None, None, False, "1000", "adsb_icao")  # fmt: skip
    (source,) = dataset.manifest["sources"]
    assert source["name"] == "adsb.lol" and source["licence"] == vars(ADSB_LOL_LICENCE)
    download = dataset.manifest["download"]
    assert (download["source"], download["options"]) == (
        "adsblol-hours", {"date": DAY, "start": "10:00", "hours": 1.0}
    )  # fmt: skip
    note, movements = notes(dataset)
    assert "every 10 seconds at most, often only every 20" in note and "makes 2.5 km" in note
    assert "GPS altitude is missing" in movements and "landings and take-offs at airports can be" in movements
    asking = [text for _, text in steps if text.startswith("Looking for the half hours")]
    assert asking[0].endswith("(1 request)") and asking[1].endswith("(2 requests)")
    assert [fraction for fraction, _ in steps] == sorted(fraction for fraction, _ in steps)
    assert names(tmp_path) == ["hour"]


def test_area(github, day, tmp_path):
    dataset = fetch(tmp_path / "hour", area=(9, 50.5, 11, 51.5))
    assert dataset.sql("SELECT icao24 FROM flights").fetchall() == [("d00001",)]
    west, east = dataset.sql("SELECT min(longitude), max(longitude) FROM points").fetchall()[0]
    assert 9 <= west < 9.05 and 10.95 < east <= 11


def test_who_leaves_the_area_and_comes_back_gets_no_line_between(github, tmp_path):
    begin = seconds(DAY, "10:00")
    # Out of the area for 50 seconds, which is too short for a hole in reception.
    way = [10.0, 10.03, 10.06, 10.09, 10.12, 10.15, 10.18, 10.15, 10.12, 10.08, 10.05, 10.02]
    records = [(begin + 10 * i, position(0xD00000, 50, lon)) for i, lon in enumerate(way)]
    github.release(TAG, archive({20: half_hour(begin, records)}))
    dataset = fetch(tmp_path / "x", hours=0.5, area=(9, 49, 10.1, 51))
    rows = dataset.sql("SELECT longitude, gap_before FROM points ORDER BY timestamp").fetchall()
    assert [longitude for longitude, gap in rows if gap] == [10.08] and len(rows) == 7


def test_across_midnight(github, tmp_path):
    begin = seconds(DAY, "23:30")
    records = [(begin + 10 * i, position(0xD00000, 50, 5 + 0.0303 * i)) for i in range(360)]
    records.insert(0, (begin, callsign(0xD00000, "NIGHT")))
    first, second = ([(t, r) for t, r in records if (t >= begin + 1800) is late] for late in (False, True))
    github.release(TAG, archive({47: half_hour(begin, first)}))
    github.release(NEXT_TAG, archive({0: half_hour(begin + 1800, second)}, ("traces", "heatmap")))
    dataset = fetch(tmp_path / "x", "23:30", 1)
    assert dataset.sql("SELECT callsign, n_points_raw, duration_s FROM flights").fetchall() == [
        ("NIGHT", 360, 3590)
    ]
    # The callsign was only in the first file.
    assert dataset.sql("SELECT count(*) FROM points WHERE callsign IS NULL").fetchall() == [(0,)]


def test_an_archive_that_is_cut_in_the_middle_of_a_half_hour(github, tmp_path):
    halves = half_hours(DAY, "10:00", 60)
    data = archive(halves)
    cut = data.index(halves[20]) + 512
    github.release(TAG, data[:cut], data[cut:])
    dataset = fetch(tmp_path / "x", keep=True)
    assert dataset.manifest["rows"]["raw"] == 3 * 360
    kept = [name for name in names(tmp_path / "x-download") if ".ttf" in name]
    assert kept == [
        f"adsblol-{DAY}-1000.bin.ttf.1",
        f"adsblol-{DAY}-1000.bin.ttf.2",
        f"adsblol-{DAY}-1030.bin.ttf",
    ]


def test_kept_files_can_be_imported_again(github, day, tmp_path):
    fetch(tmp_path / "x", keep=True)
    dataset = vz.import_tracks(tmp_path / "x-download", tmp_path / "again")
    (source,) = dataset.manifest["sources"]
    assert (source["variant"], source["licence"]["name"]) == ("adsblol-heatmap", "ODbL-1.0")
    assert dataset.manifest["counts"]["flights"]["total"] == 3


# Continuing


def test_continued_where_it_broke(github, day, tmp_path):
    fetch(tmp_path / "whole", keep=True)
    sizes = {file.name: file.stat().st_size for file in (tmp_path / "whole-download").glob("*.ttf")}
    github.asked.clear()

    def stop(fraction: float, text: str) -> None:
        if "1030.bin.ttf" in text:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        fetch(tmp_path / "x", progress=stop)
    requests = asked_for(github)
    dataset = fetch(tmp_path / "x")
    # Neither the places nor the first half hour are asked for again, and of the second one at most the rest.
    assert asked_for(github) - requests <= 1
    assert dataset.manifest["counts"]["flights"]["total"] == 3 and len(sizes) == 2
    assert names(tmp_path) == ["whole", "whole-download", "x"]


def test_continued_although_github_answers_no_questions(github, day, tmp_path):
    real, github.limited = dict(github.files), False

    def stop(fraction: float, text: str) -> None:
        if text.startswith("Downloading"):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        fetch(tmp_path / "x", progress=stop)
    for path in real:
        if path.startswith("api.github.com"):
            github.files[path] = b"<html>"
    assert fetch(tmp_path / "x").manifest["counts"]["flights"]["total"] == 3


def test_a_day_that_was_published_anew_meanwhile(github, day, tmp_path):
    def stop(fraction: float, text: str) -> None:
        if text.startswith("Reading"):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        fetch(tmp_path / "x", progress=stop)
    github.files.clear()
    github.release(TAG, archive(half_hours(DAY, "10:00", 60, aircraft=5), ("acas", "heatmap")))
    dataset = fetch(tmp_path / "x")
    assert dataset.manifest["counts"]["flights"]["total"] == 5
    assert "were others than at the first try" in notes(dataset)[0]


def test_a_damaged_file_is_downloaded_again(github, day, tmp_path):
    path = next(path for path in github.files if path.endswith(".tar"))
    halves = half_hours(DAY, "09:40", 100)
    place = day.index(halves[21])
    github.files[path] = day[: place + 500] + bytes(100) + day[place + 600 :]
    with pytest.raises(
        DownloadError, match=r"from 10:30 was damaged on its way .* Start the download again"
    ) as caught:
        fetch(tmp_path / "x")
    assert "same download continues" in str(caught.value)
    github.files[path] = day
    github.asked.clear()
    assert fetch(tmp_path / "x").manifest["counts"]["flights"]["total"] == 3
    assert asked_for(github) == 1


def test_a_full_disk(github, day, tmp_path, monkeypatch):
    import errno

    import pyarrow.parquet as pq

    def full(table, path, **_):
        Path(path).write_bytes(b"some")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(pq, "write_table", full)
    with pytest.raises(DownloadError, match="is full. Make room and start the download again"):
        fetch(tmp_path / "x")
    (folder,) = tmp_path.iterdir()
    assert not [name for name in names(folder) if name.endswith(".new")]


# What is missing


def test_missing_half_hours_are_named(github, tmp_path):
    halves = half_hours(DAY, "10:00", 240)
    del halves[21], halves[22], halves[25]
    github.release(TAG, archive(halves))
    dataset = fetch(tmp_path / "x", hours=4)
    assert notes(dataset)[0] == (
        "adsb.lol has no file for the time from 10:30 to 11:30 on 2026-05-01 and from 12:30 to 13:00 on 2026-05-01 (UTC),"
        " so nothing is there."
    )


def test_nothing_is_there(github, tmp_path):
    github.release(TAG, archive(half_hours(DAY, "10:00", 60)))
    with pytest.raises(
        DownloadError, match="no file for the time from 12:00 to 13:00 on 2026-05-01 .UTC."
    ) as caught:
        fetch(tmp_path / "x", "12:00")
    assert caught.value.field == "start"


def test_a_day_that_is_not_complete_yet(github, tmp_path):
    halves = half_hours(DAY, "10:00", 60)
    data = archive(halves)
    github.release(TAG, data[: max(data.index(half) for half in halves.values()) + 100])
    with pytest.raises(
        DownloadError, match="is not complete at GitHub yet, .* Try again in some hours"
    ) as caught:
        fetch(tmp_path / "x")
    assert caught.value.field == "date"


def test_a_half_hour_with_next_to_nothing(github, tmp_path):
    """As on 2026-05-05: the files are there, but hardly anybody is in them."""
    halves = half_hours(DAY, "10:00", 60, aircraft=60)
    halves[21] = half_hours(DAY, "10:30", 5, aircraft=1)[21]
    github.release(TAG, archive(halves))
    dataset = fetch(tmp_path / "x")
    assert notes(dataset)[0].startswith(
        "At adsb.lol there is next to no traffic from 10:30 to 11:00 on 2026-05-01"
    )
    assert len(notes(dataset)) == 3


def test_nobody_in_the_area(github, day, tmp_path):
    with pytest.raises(DownloadError, match="no aircraft in this area from 10:00 to 11:00") as caught:
        fetch(tmp_path / "x", area=(100, 0, 110, 10))
    assert caught.value.field == "area"


def test_an_archive_without_half_hours(github, tmp_path):
    github.release(TAG, archive_of_traces(seconds(DAY)))
    with pytest.raises(DownloadError, match="or the whole day .adsblol-day."):
        fetch(tmp_path / "x")


def test_one_aircraft_that_only_circles(github, tmp_path):
    """The speed between its positions says nothing, and the units are certain without measuring them."""
    import math

    begin = seconds(DAY, "10:00")
    records = [
        (begin + 10 * i, position(0xD00000, 50 + 0.002 * math.sin(i * 2.6), 10 + 0.003 * math.cos(i * 2.6), 4000 + 25 * i, 55))
        for i in range(180)
    ]  # fmt: skip
    github.release(TAG, archive({20: half_hour(begin, records)}))
    dataset = fetch(tmp_path / "x", hours=0.5)
    assert dataset.sql("SELECT max(groundspeed_ms) FROM points").fetchall()[0][0] == pytest.approx(
        55 * 0.514444
    )


def test_vehicles_are_left_out(github, tmp_path):
    begin = seconds(DAY, "10:00")
    records = [(begin + 10 * i, position(1, 50, 10, "ground", 9, kind=1)) for i in range(180)]
    records += [(begin + 10 * i, position(2, 50, 10 + i * 0.03)) for i in range(180)]
    github.release(TAG, archive({20: half_hour(begin, records)}))
    dataset = fetch(tmp_path / "x", hours=0.5)
    assert dataset.sql("SELECT icao24 FROM flights").fetchall() == [("000002",)]
    assert dataset.manifest["counts"]["flights"]["left_out"]["vehicle"] == 1


@pytest.mark.parametrize("step, day", [(10, DAY), (30, "2023-07-23")])
def test_a_fast_airliner_is_no_mistake(github, tmp_path, step, day):
    """At 310 m/s with the wind behind it, seen at the beginning of one time slice and at the end of the next one."""
    begin, metres = seconds(day, "10:00"), 111_195
    late = [0.0, step - 0.1] * (900 // step)
    records = [
        (begin + step * i, position(1, 0, 10 + 310 * (step * i + extra) / metres, 38_000, 310 * 3600 / 1852))
        for i, extra in enumerate(late)
    ]
    github.release(
        f"v{day.replace('-', '.')}-planes-readsb-prod-0", archive({20: half_hour(begin, records, step)})
    )
    dataset = fetch(tmp_path / "x", hours=0.5, day=day)
    assert dataset.sql(
        "SELECT count(*), count(*) FILTER (plausible AND NOT gap_before) FROM points"
    ).fetchall() == [(len(records), len(records))]


# Choices


@pytest.mark.parametrize(
    "options, field, message",
    [
        ({"date": "2023-02-15"}, "date", "begin on 2023-02-16"),
        ({"date": "2999-01-01"}, "date", "is not over yet"),
        ({"start": "10:15"}, "start", "on the hour or half past"),
        ({"start": "24:00"}, "start", "on the hour or half past"),
        ({"start": 10}, "start", "on the hour or half past"),
        ({"hours": 0.75}, "hours", "0.5"),
        ({"hours": 0}, "hours", "0.5"),
        ({"hours": 12.5}, "hours", "12"),
    ],
)
def test_impossible_choices_are_refused_without_a_question(github, tmp_path, options, field, message):
    with pytest.raises(DownloadError, match=message) as caught:
        vz.download("adsblol-hours", tmp_path / "x", **options)
    assert caught.value.field == field
    assert github.asked == [] and names(tmp_path) == []


def test_hours_that_reach_into_today():
    yesterday = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=1)
    source = hours.AdsblolHours()
    source.estimate(hours.Options(date=yesterday, start="22:00", hours=2), None)
    with pytest.raises(DownloadError, match="which is not over yet. Take fewer hours") as caught:
        source.estimate(hours.Options(date=yesterday, start="22:00", hours=2.5), None)
    assert caught.value.field == "hours"


def test_estimate():
    source = hours.AdsblolHours()
    area = vz.Area(west=5, south=47, east=15, north=55)
    given = source.estimate(hours.Options(date="2026-05-01", start="9:30", hours=2.5), area)
    assert given.name == "adsblol-2026-05-01-0930-2.5h"
    assert (
        given.text
        == "About 76 MB from GitHub: 5 files with half an hour each, for the whole world in any case."
    )
    assert given.size == 152_000_000
    old = source.estimate(hours.Options(date="2023-07-23", start="23:00", hours=0.5), None)
    assert old.text.startswith("About 5 MB from GitHub: 1 file") and "Without an area" in old.text
    assert hours.Options(date=dt.date(2031, 1, 1))  # a year that nobody has thought of
    assert hours.AdsblolHours.Options().start == "09:00"


def test_the_profile_says_the_same_as_the_reader_of_the_engine():
    profile = available_profiles()["adsblol-heatmap"]
    assert profile.licence == ADSB_LOL_LICENCE and profile.source_name == "adsb.lol"


def test_the_command(github, day, tmp_path, capsys):
    source = plugins.trajectory_sources()["adsblol-hours"]
    assert (source.keys, source.terms, source.area) == ((), "", "optional")
    out = tmp_path / "x"
    choices = ["--set", f"date={DAY}", "--set", "start=10:00", "--set", "hours=0.5"]
    assert (
        main(["download", "adsblol-hours", *choices, "--out", str(out), "--area", "4,49,30,54", "--keep"])
        == 0
    )
    printed, progress = capsys.readouterr()
    assert "adsb.lol, ODbL-1.0" in printed and "Looking for the half hours" in progress
    places = json.loads((tmp_path / "x-download" / f"{DAY}-half-hours.json").read_text())
    assert places["complete"] and sorted(map(int, places["members"])) == [19, 20, 21, 22]
