"""Whole days of adsb.lol, from a small server on this computer. No recorded data is used."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

import pytest
import visualizair as vz
from github import archive
from visualizair import plugins
from visualizair.cli import main

from visualizair_downloads.adsblol.releases import find_day

DownloadError = vz.DownloadError
DAY = "2023-07-23"
TAG = "v2023.07.23-planes-readsb-prod-0"


def recording(day: str = DAY, aircraft: int = 3) -> bytes:
    return archive(int(dt.datetime.fromisoformat(f"{day}T00:00+00:00").timestamp()), aircraft)


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def waiting(folder: Path) -> list[str]:
    """The files of a download that has not ended well."""
    (inside,) = folder.glob(".day.download-*")
    return [name for name in names(inside) if name != "in-use.lock"]


def fetch_day(out: Path, day: str = DAY, **more) -> vz.Dataset:
    return vz.download("adsblol-day", out, date=day, **more)


def test_a_day(github, tmp_path):
    github.release(TAG, recording())
    steps = []
    dataset = fetch_day(tmp_path / "day", progress=lambda fraction, text: steps.append(fraction))
    flights = dataset.sql("SELECT icao24, epoch(start) % 86400 FROM flights ORDER BY 1").fetchall()
    assert flights == [("d00000", 36_000), ("d00001", 36_000), ("d00002", 36_000)]
    (source,) = dataset.manifest["sources"]
    assert (source["name"], source["licence"]["name"]) == ("adsb.lol", "ODbL-1.0")
    assert [file["path"] for file in source["files"]] == [f"adsblol-{TAG}.tar"]
    download = dataset.manifest["download"]
    assert (download["source"], download["options"], download["notes"]) == ("adsblol-day", {"date": DAY}, [])
    assert steps == sorted(steps) and steps[-1] == 1.0
    assert names(tmp_path) == ["day"]  # the archive is gone


def test_area_and_several_files(github, tmp_path):
    data = recording()
    half = (len(data) + 1) // 2
    github.release(TAG, data[:half], data[half:])
    dataset = fetch_day(tmp_path / "day", area=(9, 50.5, 11, 51.5))
    assert dataset.sql("SELECT icao24 FROM flights").fetchall() == [("d00001",)]
    assert dataset.sql("SELECT max(longitude) FROM points").fetchall()[0][0] <= 11


def test_a_kept_archive_can_be_imported_again(github, tmp_path):
    github.release(TAG, recording())
    fetch_day(tmp_path / "one", area=(9, 50.5, 11, 51.5), keep=True)
    assert names(tmp_path) == ["one", "one-download"]
    dataset = vz.import_tracks(tmp_path / "one-download", tmp_path / "two", area=(9, 49.5, 11, 50.5))
    assert dataset.sql("SELECT icao24 FROM flights").fetchall() == [("d00000",)]
    assert dataset.manifest["sources"][0]["licence"]["name"] == "ODbL-1.0"


def test_stopped_and_continued(github, tmp_path):
    github.release(TAG, recording(aircraft=40))

    def stop(fraction: float, text: str) -> None:
        if text.startswith("Downloading"):
            raise KeyboardInterrupt

    github.faults = [("break", 5000)]
    with pytest.raises(KeyboardInterrupt):
        fetch_day(tmp_path / "day", progress=stop)
    assert waiting(tmp_path) == [f"adsblol-{TAG}.tar.part", "download.json"]
    first = len(github.downloads())
    dataset = fetch_day(tmp_path / "day")
    assert github.downloads()[first:] == [5000]  # continued where it stopped
    assert dataset.manifest["counts"]["flights"]["total"] == 40
    assert names(tmp_path) == ["day"]


def test_continued_although_github_answers_no_questions(github, tmp_path):
    github.release(TAG, recording(aircraft=40))
    github.faults = [("break", 5000)] + [("break", 0)] * 9
    with pytest.raises(DownloadError, match="connection to GitHub broke .* the same download continues"):
        fetch_day(tmp_path / "day")
    github.faults = []
    for path in [path for path in github.files if path.startswith("api.github.com")]:
        github.files[path] = b"<html>"
    fetch_day(tmp_path / "day")
    assert github.downloads()[-1] == 5000


def replaced(github, change: str) -> None:
    """What the project adsb.lol does now and then: it uploads a day again."""
    data = recording(aircraft=5)
    size = len(github.files[f"github.com/adsblol/globe_history_2023/releases/download/{TAG}/{TAG}.tar"])
    github.files.clear()
    if change == "tag":
        github.release(TAG.replace("prod", "staging"), data)
    elif change == "content":  # as long as before: the end of an archive is zeros
        github.release(TAG, data.ljust(size, b"\0"))
    else:
        github.release(TAG, data)


@pytest.mark.parametrize("change", ["tag", "size", "content"])
def test_a_day_that_was_published_anew_meanwhile(github, tmp_path, change):
    github.release(TAG, recording(aircraft=40))
    github.faults = [("break", 5000)] + [("break", 0)] * 9
    with pytest.raises(DownloadError, match="connection to GitHub broke"):
        fetch_day(tmp_path / "day")
    replaced(github, change)
    github.faults, github.asked = [], []
    dataset = fetch_day(tmp_path / "day")
    (note,) = dataset.manifest["download"]["notes"]
    assert "from the beginning" in note and github.downloads() == [0]
    assert dataset.manifest["counts"]["flights"]["total"] == 5
    assert names(tmp_path) == ["day"]


def test_a_part_that_was_not_published_yet(github, tmp_path):
    data = recording(aircraft=40)
    api = f"api.github.com/repos/adsblol/globe_history_2023/releases/tags/{TAG}"
    half = (len(data) // 1024) * 512
    github.release(TAG, data[:half], data[half:])
    complete = github.files[api]
    assets = json.loads(complete)["assets"]
    github.files[api] = json.dumps({"assets": assets[:1]}).encode()
    with pytest.raises(DownloadError, match="last part is missing.* is kept"):
        fetch_day(tmp_path / "day")
    github.files[api] = complete
    dataset = fetch_day(tmp_path / "day")
    assert dataset.manifest["counts"]["flights"]["total"] == 40
    assert github.downloads() == [0, 0]  # each part once


def test_a_day_that_is_no_whole_day(github, tmp_path):
    """As on 2026-05-05: named like a whole day, but only with positions from elsewhere."""
    github.release(TAG, archive(1690070400, source="other"))
    with pytest.raises(
        DownloadError, match="for 2023-07-23 is not the whole traffic.* Take another day.$"
    ) as caught:
        fetch_day(tmp_path / "day")
    assert caught.value.field == "date"
    assert names(tmp_path) == []  # of no use to anybody


def test_too_little_room(github, tmp_path, monkeypatch):
    github.release(TAG, recording())
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(10, 9, 1))
    with pytest.raises(DownloadError, match="has only 0 MB free. Make room, or choose a folder on another"):
        fetch_day(tmp_path / "day")
    assert github.downloads() == []
    assert names(tmp_path) == []


@pytest.mark.parametrize(
    "day, message",
    [("2023-02-15", "begin on 2023-02-16"), ("2999-01-01", "is not over yet"), ("23.7.2023", "must be a day such as")],
)  # fmt: skip
def test_impossible_days_are_refused_without_a_question(github, tmp_path, day, message):
    with pytest.raises(DownloadError, match=message) as caught:
        fetch_day(tmp_path / "day", day)
    assert caught.value.field == "date"
    assert github.asked == [] and names(tmp_path) == []


# Which release


def test_production_comes_first(github):
    for kind in ("staging-0", "prod-1", "prod-0", "mlatonly-0"):
        github.release(f"v2023.07.23-planes-readsb-{kind}", b"x" * 100)
    assert find_day(dt.date(2023, 7, 23)).tag == TAG


def test_nearly_empty_release_is_passed_over(github):
    github.release(TAG, b"x" * 40)
    github.release("v2023.07.23-planes-readsb-staging-0", b"x" * 100)
    assert find_day(dt.date(2023, 7, 23)).tag == "v2023.07.23-planes-readsb-staging-0"


def test_new_year_lies_in_the_repository_before(github):
    github.release("v2024.01.01-planes-readsb-prod-0", b"x", repository="2023")
    github.release("v2024.01.02-planes-readsb-prod-0", b"x")
    assert (
        find_day(dt.date(2024, 1, 1))
        .files[0]
        .url.startswith("https://github.com/adsblol/globe_history_2023/")
    )


def test_older_files_have_no_checksum(github):
    github.release(TAG, b"x", digest=False)
    (file,) = find_day(dt.date(2023, 7, 23)).files
    assert (file.name, file.size, file.sha256) == (f"adsblol-{TAG}.tar", 1, None)


def test_a_file_without_content_is_none(github):
    github.release(TAG, b"")
    with pytest.raises(DownloadError, match="no recording"):
        find_day(dt.date(2023, 7, 23))


@pytest.mark.parametrize(
    "release",
    ["{}", "[]", '{"assets": 3}', '{"assets": [{}]}', '{"assets": [{"name": "a.tar", "size": "x"}]}'],
)
def test_answers_without_sense(github, release):
    github.release(TAG, b"x")
    github.files[f"api.github.com/repos/adsblol/globe_history_2023/releases/tags/{TAG}"] = release.encode()
    with pytest.raises(DownloadError, match="makes no sense"):
        find_day(dt.date(2023, 7, 23))


def test_missing_day(github):
    github.release(TAG, b"x")
    with pytest.raises(DownloadError, match="no recording of 2023-07-24. Some days are missing"):
        find_day(dt.date(2023, 7, 24))
    with pytest.raises(DownloadError, match="no recording of 2024-05-01"):  # not even a repository
        find_day(dt.date(2024, 5, 1))


def test_days_that_cannot_be_there(github):
    with pytest.raises(DownloadError, match="begin on 2023-02-16"):
        find_day(dt.date(2023, 2, 15))
    today = dt.datetime.now(dt.UTC).date()
    with pytest.raises(DownloadError, match="is not over yet"):
        find_day(today)
    assert github.asked == []


# The plugin and the command


def test_the_package_is_found(github, tmp_path, capsys):
    github.release(TAG, recording())
    source = plugins.trajectory_sources()["adsblol-day"]
    assert (source.keys, source.terms, source.area) == ((), "", "optional")
    out = tmp_path / "day"
    arguments = ["download", "adsblol-day", "--set", f"date={DAY}", "--out", str(out)]
    assert main([*arguments, "--area", "9,50.5,11,51.5", "--keep"]) == 0
    printed, progress = capsys.readouterr()
    assert f"Files:    {tmp_path / 'day-download'}" in printed
    assert "Flights  1 (" in printed and "adsb.lol, ODbL-1.0" in printed
    assert "ODbL-1.0" in progress and "About 1.3 GB" in progress


def test_the_plugin_is_light():
    """It is loaded at every start of the program, also if nobody downloads anything."""
    code = (
        "import sys, visualizair\n"
        "before = set(sys.modules)\n"
        "import visualizair_downloads.plugin\n"
        "print(sorted({'urllib.request', 'http.client', 'ssl', 'tarfile', 'truststore'} & (sys.modules.keys() - before)))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "[]", done.stderr
