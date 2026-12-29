"""What systems put on disks, and names that only some of them allow."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from conftest import track, write_points

import visualizair as vz
from visualizair import disk, sql
from visualizair.ingest import inputs
from visualizair.sources.readsb import workers
from visualizair.sources.tables import files as tables


def link(place: Path, target: Path) -> None:
    """A junction on Windows, for which nobody needs special rights."""
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(place), str(target)], check=True, capture_output=True
        )
    else:
        place.symlink_to(target, target_is_directory=True)


def close(folder: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(["icacls", str(folder), "/deny", "*S-1-1-0:(RD)"], check=True, capture_output=True)
    else:
        folder.chmod(0o333)


def open_again(folder: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(["icacls", str(folder), "/remove:d", "*S-1-1-0"], check=True, capture_output=True)
    else:
        folder.chmod(0o700)


def test_a_whole_disk_can_be_imported(tmp_path):
    """Its system folders let nobody in, and one of them holds deleted files."""
    top = tmp_path / "disk"
    for name in ("day/a", "$RECYCLE.BIN/deleted"):
        write_points(top / f"{name}.synthetic", track())
    (top / "day" / "._a.synthetic").write_bytes(b"\0\5\26\7")
    link(top / "day" / "again", top)
    closed = [top / name for name in ("System Volume Information", ".Trashes", "lost+found")]
    for folder in closed:
        folder.mkdir()
        close(folder)
    try:
        assert list(disk.walk(top)) == [(top, []), (top / "day", ["a.synthetic"])]
        assert inputs.expand_paths(top) == [top]
        assert vz.import_tracks(str(top / "d*"), top / "day" / "out").flights.fetchall()
        # With a dataset in it, the rest of the folder is taken apart.
        assert inputs.expand_paths(top) == [top / "day" / "a.synthetic"]
        assert inputs.expand_paths(str(top / "*")) == inputs.expand_paths(top)
    finally:
        for folder in closed:
            open_again(folder)


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows marks folders in this way")
def test_the_closed_junctions_of_windows_are_passed_over(tmp_path):
    write_points(tmp_path / "in" / "a.synthetic", track())
    (tmp_path / "Music").mkdir()
    music = tmp_path / "in" / "My Music"
    link(music, tmp_path / "Music")
    subprocess.run(["icacls", str(music), "/deny", "*S-1-1-0:(RD)", "/L"], check=True, capture_output=True)
    subprocess.run(["attrib", "+h", "+s", str(music), "/L"], check=True, capture_output=True)
    try:
        assert disk.is_passed_over(music)
        assert vz.inspect(tmp_path / "in").files == [tmp_path / "in" / "a.synthetic"]
    finally:
        subprocess.run(["icacls", str(music), "/remove:d", "*S-1-1-0", "/L"], check=True, capture_output=True)
        os.rmdir(music)


def test_links_to_recordings_elsewhere(tmp_path):
    """They count also when an earlier dataset lies beside them. Links in a circle come to an end."""
    top, elsewhere = tmp_path / "data", tmp_path / "elsewhere"
    write_points(top / "b.synthetic", track())
    write_points(elsewhere / "day" / "a.synthetic", track("abc123"))
    vz.import_tracks(top / "b.synthetic", top / "earlier")
    vz.import_tracks(top / "b.synthetic", elsewhere / "earlier")
    try:
        (top / "raw").symlink_to(elsewhere, target_is_directory=True)
        (elsewhere / "back").symlink_to(top, target_is_directory=True)
    except OSError:
        pytest.skip("Windows lets only some users make links")
    assert inputs.expand_paths(top) == [top / "b.synthetic", top / "raw" / "day"]
    assert len(vz.import_tracks(top, tmp_path / "out").flights.fetchall()) == 2


def test_a_dataset_in_the_folder_does_not_uncover_hidden_files(tmp_path):
    top = tmp_path / "data"
    for name in ("a.synthetic", ".b.synthetic", ".old/c.synthetic", "day/.d.synthetic"):
        write_points(top / name, track())
    vz.import_tracks(top / "a.synthetic", top / "earlier")
    assert inputs.expand_paths(top) == [top / "a.synthetic", top / "day"]
    assert inputs.expand_paths(top / ".old") == [top / ".old"]  # what the user names counts


@pytest.fixture
def hide(monkeypatch):
    """Hides something as the system does. Linux has no such mark, so there only the rest can be tested."""
    marked = set()

    def mark(place: Path) -> None:
        if sys.platform == "win32":
            subprocess.run(["attrib", "+h", str(place)], check=True, capture_output=True)
        elif sys.platform == "darwin":
            subprocess.run(["chflags", "hidden", str(place)], check=True)
        else:
            marked.add(place)

    if sys.platform not in ("win32", "darwin"):
        for module in (disk, inputs, tables):
            monkeypatch.setattr(module, "is_hidden", lambda place: place in marked)
    return mark


def test_nothing_is_read_from_hidden_folders(tmp_path, hide):
    """AppData and ~/Library have no dot in front of their names."""
    home = tmp_path / "home"
    for name in ("data/a.csv", "data/hidden.csv", "AppData/program/b.csv"):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("time,icao24,lat\n")
    hide(home / "AppData")
    hide(home / "data" / "hidden.csv")
    assert tables.list_files([home]) == [home / "data" / "a.csv"]
    assert inputs.expand_paths(str(home / "*")) == [home / "data"]
    # What somebody names is read, wherever it is. The folder of the tests is in AppData itself on Windows.
    inside = home / "AppData" / "program" / "b.csv"
    assert tables.list_files(inputs.expand_paths(home / "AppData")) == [inside]
    # With a dataset in it, the rest of the folder is taken apart.
    write_points(tmp_path / "x.synthetic", track())
    vz.import_tracks(tmp_path / "x.synthetic", home / "earlier")
    assert inputs.expand_paths(home) == [home / "data"]


def test_groups_have_the_same_names_on_every_system(tmp_path):
    files = [tmp_path / "north" / "hamburg" / "x.csv", tmp_path / "south" / "y.csv"]
    assert list(inputs.group_by_folder(files)) == ["north/hamburg", "south"]


def test_files_on_two_disks(monkeypatch):
    if sys.platform != "win32":

        def refuse(paths):
            raise ValueError("Paths don't have the same drive")

        monkeypatch.setattr(os.path, "commonpath", refuse)
    files = [Path("C:/a/x.csv"), Path("D:/b/y.csv")]
    assert inputs.group_by_folder(files) == {"C:/a": files[:1], "D:/b": files[1:]}
    monkeypatch.setattr(inputs, "MAX_GROUPS", 1)
    assert inputs.group_by_folder(files) == {"several disks": files}


@pytest.mark.parametrize("name", ["con", "Aux", "NUL.txt", "com1", "LPT9.tar.gz"])
def test_names_of_devices(name):
    assert disk.is_device(name)
    assert not disk.is_device(f"{name[:3]}x") and not disk.is_device(f"a{name}")


def test_a_full_disk_is_noticed_in_every_language(monkeypatch, tmp_path):
    error = duckdb.IOException("Es steht nicht genug Speicherplatz auf dem Datenträger zur Verfügung.")
    monkeypatch.setattr(sys, "platform", "win32")
    for free, full in ((1_000_000, True), (10**12, False)):
        monkeypatch.setattr(sql.shutil, "disk_usage", lambda _, free=free: SimpleNamespace(free=free))
        assert sql.is_disk_full(error, tmp_path) is full
        assert not sql.is_disk_full(error) and not sql.is_disk_full(duckdb.BinderException("x"), tmp_path)


def test_windows_takes_no_more_than_61_processes(monkeypatch):
    class Stop(Exception):
        pass

    def pool(processes, *_):
        raise Stop(processes)

    monkeypatch.setattr(workers, "ProcessPoolExecutor", pool)
    for system, processes in (("win32", 61), ("linux", 70)):
        monkeypatch.setattr(sys, "platform", system)
        with pytest.raises(Stop, match=str(processes)):
            next(workers.parse_all(None, None, [[]] * 80, 70))
