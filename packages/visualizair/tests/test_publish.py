"""How finished folders get to their place, also where another program holds one of them."""

import subprocess
import sys
import threading
from pathlib import Path

import pytest
from conftest import track, write_points

import visualizair as vz
from visualizair import patient, publish

ONLY_WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="only Windows keeps folders in their place")


@pytest.fixture
def day(tmp_path):
    """A recording, and the dataset "out" that was made from it."""
    file = write_points(tmp_path / "in" / "a.synthetic", track())
    vz.import_tracks(file, tmp_path / "out")
    return file


@pytest.fixture
def held(monkeypatch):
    """Names of folders that another program has in use."""
    names = set()
    rename = Path.rename

    def refuse(self, target):
        if {self.name, Path(target).name} & names:
            raise PermissionError(13, "Access is denied")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", refuse)
    monkeypatch.setattr(patient, "PATIENCE_S", 0.05)
    return names


def in_folder(path):
    return sorted(entry.name for entry in path.iterdir())


def fail(file, out, **options):
    with pytest.raises(OSError) as caught:
        vz.import_tracks(file, out, overwrite=True, gap_s=300, **options)
    return str(caught.value)


def test_a_dataset_that_does_not_move_stays_and_the_new_one_is_beside_it(day, tmp_path, held):
    """Somebody has opened it during the import."""

    def progress(fraction, text):
        if text == "Checking the result":
            held.add("replaced")

    (tmp_path / "out-new").mkdir()  # this name is taken
    with pytest.raises(publish.NotPublished) as caught:
        vz.import_tracks(day, tmp_path / "out", overwrite=True, gap_s=300, progress=progress)
    said = str(caught.value)
    assert f"{tmp_path / 'out'} could not be replaced (Access is denied)" in said
    assert f"is now {tmp_path / 'out-new-2'}." in said and "The old one" not in said
    assert vz.open(tmp_path / "out").manifest["options"]["gap_s"] != 300
    assert vz.open(tmp_path / "out-new-2").manifest["options"]["gap_s"] == 300
    assert in_folder(tmp_path) == ["in", "out", "out-new", "out-new-2"]


def test_neither_dataset_is_lost_if_none_can_take_the_place(day, tmp_path, monkeypatch):
    rename = Path.rename

    def refuse(self, target):
        if Path(target).name == "out":
            raise PermissionError(13, "Access is denied")
        return rename(self, target)

    def progress(fraction, text):
        if text == "Checking the result":  # not before: Windows is asked at the beginning, too
            monkeypatch.setattr(Path, "rename", refuse)

    said = fail(day, tmp_path / "out", progress=progress)
    assert str(tmp_path / "out-new") in said and str(tmp_path / "out-old") in said
    assert vz.open(tmp_path / "out-new").manifest["options"]["gap_s"] == 300
    assert vz.open(tmp_path / "out-old").manifest["options"]["gap_s"] != 300
    assert in_folder(tmp_path) == ["in", "out-new", "out-old"]


def test_what_cannot_be_moved_at_all_stays_where_it_was_made(day, tmp_path, held):
    held.add("dataset")
    said = fail(day, tmp_path / "out")
    (work,) = tmp_path.glob(".out.import-*")
    assert str(work / "dataset") in said and vz.open(work / "dataset").version
    assert vz.open(tmp_path / "out").version


def test_a_dataset_in_the_folder_of_a_killed_import_is_not_called_rubbish(day, tmp_path):
    work = tmp_path / ".out.import-abc"
    work.mkdir()
    (tmp_path / "out").rename(work / "replaced")
    with pytest.warns(UserWarning, match="first move the folder 'replaced' in it back to"):
        vz.import_tracks(day, tmp_path / "out")
    assert vz.open(work / "replaced").version


def test_windows_is_asked_before_the_work_begins(day, tmp_path, held, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    with publish.working_folder(tmp_path / "out", "import") as work:
        assert in_folder(tmp_path) == [work.name, "in", "out"]
    held.add("out")
    with pytest.raises(OSError, match="out cannot be replaced now .Access is denied.*Close it first"):
        with publish.working_folder(tmp_path / "out", "import"):
            pytest.fail("the work has begun")
    assert in_folder(tmp_path) == ["in", "out"]


def test_a_folder_is_recognised_by_other_names(tmp_path):
    folder = tmp_path / "Day"
    (folder / "in").mkdir(parents=True)
    assert publish.holds_one_of(folder, [tmp_path / "x", folder / "in" / "not there.csv"])
    assert publish.holds_one_of(folder, [folder]) and not publish.holds_one_of(folder, [tmp_path / "x"])
    if (tmp_path / "day").exists():  # the disk ignores capitals
        assert publish.holds_one_of(folder, [tmp_path / "day" / "in"])
        assert publish.holds_one_of(tmp_path / "day", [folder / "in"])


@ONLY_WINDOWS
def test_a_file_that_is_open_for_a_moment_only_delays_the_import(day, tmp_path):
    opened = (tmp_path / "out" / "flights.parquet").open("rb")
    threading.Timer(1, opened.close).start()
    assert vz.import_tracks(day, tmp_path / "out", overwrite=True).version
    assert in_folder(tmp_path) == ["in", "out"]


@ONLY_WINDOWS
def test_a_file_that_stays_open_is_noticed_at_once(day, tmp_path, monkeypatch):
    monkeypatch.setattr(patient, "PATIENCE_S", 0.2)
    before = vz.open(tmp_path / "out").version
    with (tmp_path / "out" / "flights.parquet").open("rb"):
        assert "cannot be replaced now" in fail(day, tmp_path / "out")
    assert vz.open(tmp_path / "out").version == before
    assert in_folder(tmp_path) == ["in", "out"]


@ONLY_WINDOWS
def test_a_dataset_has_the_rights_of_its_neighbours(day, tmp_path):
    def rights(folder):
        said = subprocess.run(["icacls", str(folder)], capture_output=True, check=True).stdout
        return sorted(
            line.split()[-1]
            for line in said.replace(str(folder).encode(), b"").splitlines()[:-1]
            if line.strip()
        )

    shared = tmp_path / "shared"
    shared.mkdir()
    subprocess.run(["icacls", str(shared), "/grant", "*S-1-1-0:(OI)(CI)R"], capture_output=True, check=True)
    (shared / "plain").mkdir()
    vz.import_tracks(day, shared / "day")
    assert rights(shared / "day") == rights(shared / "plain")
