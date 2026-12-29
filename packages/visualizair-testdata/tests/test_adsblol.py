"""Days of adsb.lol, from a small server on this computer. No recorded data is used."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from collections import namedtuple

import pytest
import visualizair as vz
from github import archive
from visualizair.cli import main

from visualizair_testdata import adsblol
from visualizair_testdata.adsblol_days import find_day
from visualizair_testdata.download import DownloadError

DAY = "2023-07-23"
TAG = "v2023.07.23-planes-readsb-prod-0"


def recording(day: str = DAY, aircraft: int = 3) -> bytes:
    return archive(int(dt.datetime.fromisoformat(f"{day}T00:00+00:00").timestamp()), aircraft)


def names(folder) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def test_a_day(github, tmp_path):
    github.release(TAG, recording())
    said, steps = [], []
    dataset = adsblol(
        DAY, tmp_path / "day", announce=said.append, progress=lambda fraction, text: steps.append(fraction)
    )
    flights = dataset.sql("SELECT icao24, epoch(start) % 86400 FROM flights ORDER BY 1").fetchall()
    assert flights == [("d00000", 36_000), ("d00001", 36_000), ("d00002", 36_000)]
    (source,) = dataset.manifest["sources"]
    assert (source["name"], source["licence"]["name"]) == ("adsb.lol", "ODbL-1.0")
    assert steps == sorted(steps)
    assert steps[-1] == 1.0
    (text,) = said
    for part in (
        "2023-07-23 (UTC), the whole world: 0.0 GB",
        "Free on the disk: ",
        "ODbL-1.0",
        "Without --area",
    ):
        assert part in text
    assert names(tmp_path) == ["day"]  # the archive is gone


def test_area_and_several_files(github, tmp_path):
    data = recording()
    half = (len(data) + 1) // 2
    github.release(TAG, data[:half], data[half:])
    said = []
    dataset = adsblol(DAY, tmp_path / "day", area=(9, 50.5, 11, 51.5), announce=said.append)
    assert dataset.sql("SELECT icao24 FROM flights").fetchall() == [("d00001",)]
    assert dataset.sql("SELECT max(longitude) FROM points").fetchall()[0][0] <= 11
    assert "Without --area" not in said[0]


def test_kept_archive_serves_another_area(github, tmp_path):
    github.release(TAG, recording())
    adsblol(DAY, tmp_path / "one", area=(9, 50.5, 11, 51.5), keep=True)
    assert names(tmp_path) == ["adsblol-2023-07-23-download", "one"]
    asked, said = len(github.asked), []
    adsblol(DAY, tmp_path / "two", area=(9, 49.5, 11, 50.5), announce=said.append)
    assert len(github.asked) == asked
    assert "already downloaded" in said[0]
    assert names(tmp_path) == ["one", "two"]


def test_stopped_and_continued(github, tmp_path):
    data = recording(aircraft=40)
    github.release(TAG, data)

    def stop(fraction: float, text: str) -> None:
        if text.startswith("Downloading"):
            raise KeyboardInterrupt

    github.faults = [("break", 5000)]
    with pytest.raises(KeyboardInterrupt):
        adsblol(DAY, tmp_path / "day", progress=stop)
    assert names(tmp_path) == ["adsblol-2023-07-23-download"]
    first = len(github.downloads())
    dataset = adsblol(DAY, tmp_path / "day")
    assert github.downloads()[first:] == [5000]  # continued where it stopped
    assert dataset.manifest["counts"]["flights"]["total"] == 40
    assert names(tmp_path) == ["day"]


def test_continued_although_github_answers_no_questions(github, tmp_path, monkeypatch):
    data = recording(aircraft=40)
    github.release(TAG, data)
    github.faults = [("break", 5000)] + [("break", 0)] * 9
    with pytest.raises(DownloadError, match="connection to GitHub broke"):
        adsblol(DAY, tmp_path / "day")
    github.faults = []
    for path in [path for path in github.files if path.startswith("api.github.com")]:
        github.files[path] = b"<html>"
    adsblol(DAY, tmp_path / "day")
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
        adsblol(DAY, tmp_path / "day")
    replaced(github, change)
    github.faults, github.asked, said = [], [], []
    dataset = adsblol(DAY, tmp_path / "day", announce=said.append)
    assert "from the beginning" in said[0] and github.downloads() == [0]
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
    with pytest.raises(vz.ReaderError, match="last part is missing"):
        adsblol(DAY, tmp_path / "day")
    github.files[api] = complete
    dataset = adsblol(DAY, tmp_path / "day")
    assert dataset.manifest["counts"]["flights"]["total"] == 40
    assert github.downloads() == [0, 0]  # each part once


def test_two_runs_at_once(github, tmp_path):
    github.release(TAG, recording())
    refused = []

    def second(fraction: float, text: str) -> None:
        if not refused:
            with pytest.raises(DownloadError, match="Another download of this day"):
                adsblol(DAY, tmp_path / "two")
            refused.append(text)

    adsblol(DAY, tmp_path / "one", progress=second)
    assert refused and names(tmp_path) == ["one"]
    adsblol(DAY, tmp_path / "two")


def test_other_files_in_the_folder_stay(github, tmp_path):
    github.release(TAG, recording())
    folder = tmp_path / "big disk" / "adsblol-2023-07-23-download"
    folder.mkdir(parents=True)
    (folder / "mine.txt").write_text("mine")
    adsblol(DAY, tmp_path / "day", download_to=tmp_path / "big disk")
    assert names(folder) == ["mine.txt"]


def test_too_little_room(github, tmp_path, monkeypatch):
    github.release(TAG, recording())
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(10, 9, 1))
    with pytest.raises(
        DownloadError, match="has only 0.0 GB free. Make room or choose another disk with --download-to"
    ):
        adsblol(DAY, tmp_path / "day")
    assert github.downloads() == []
    assert names(tmp_path) == []


def test_what_must_not_be_replaced_is_noticed_before_the_download(github, tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "thesis.txt").touch()
    with pytest.raises(vz.ReaderError, match="is not a visualizair dataset"):
        adsblol(DAY, tmp_path / "mine", overwrite=True)
    assert github.asked == []


def test_existing_dataset_is_noticed_before_the_download(github, tmp_path):
    (tmp_path / "day").mkdir()
    with pytest.raises(vz.ReaderError, match="already exists"):
        adsblol(DAY, tmp_path / "day")
    assert github.asked == []


@pytest.mark.parametrize(
    "area, message",
    [((1, 2, 3), "four numbers"), ((9, 54, 10, 53), "four numbers"), (("a", 1, 2, 3), "four numbers")],
)
def test_wrong_area(github, tmp_path, area, message):
    with pytest.raises(vz.ReaderError, match=message):
        adsblol(DAY, tmp_path / "day", area=area)
    assert github.asked == []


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


# The command


def test_command(github, tmp_path, capsys):
    github.release(TAG, recording())
    out = tmp_path / "day"
    assert main(["testdata", "adsblol", DAY, "--area", "9,50.5,11,51.5", "--out", str(out), "--keep"]) == 0
    printed, progress = capsys.readouterr()
    assert f"Archive: {tmp_path / 'adsblol-2023-07-23-download'}" in printed
    assert f"Dataset: {out}" in printed
    assert "1 flights" in printed
    assert "Source: adsb.lol, ODbL-1.0" in printed
    assert "Free on the disk" in progress


def test_command_stopped(github, tmp_path, capsys, monkeypatch):
    github.release(TAG, recording())

    def stop(*_, **__):
        raise KeyboardInterrupt

    monkeypatch.setattr("visualizair_testdata.adsblol_days.fetch", stop)
    assert main(["testdata", "adsblol", DAY, "--out", str(tmp_path / "day")]) == 130
    assert "run the same command again to continue" in capsys.readouterr().err


@pytest.mark.parametrize(
    "arguments, message",
    [([DAY, "--area", "5,6"], "needs four numbers"), (["23.7.2023"], "is no date. Write it like 2023-07-23"), ([], "DATE")],
)  # fmt: skip
def test_command_refuses(github, capsys, arguments, message):
    try:
        code = main(["testdata", "adsblol", *arguments])
    except SystemExit as error:
        code = error.code
    assert code != 0
    assert message in capsys.readouterr().err
    assert github.asked == []
