"""The folder with the stored results, without any plugin."""

import os
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest
from conftest import not_on_windows
from visualizair import patient, plugins

from visualizair_server import results as store
from visualizair_server.results import Results

IDS = [f"{i:064x}" for i in range(6)]


def working(results: Results) -> Path:
    work = results.work_folder()
    results.make(work)
    return work


def save(results: Results, id: str, rows: int = 10) -> Path:
    """Stores a result as a worker and the server do it together."""
    table = plugins.Table("t", pa.table({"a": list(range(rows)), "b": [os.urandom(40).hex()] * rows}))
    work = working(results)
    plugins.Result(tables=[table]).save(work / "result", {"id": id})
    results.publish(work, id)
    results.discard(work)
    return results._folder / id


@pytest.fixture
def results(tmp_path) -> Results:
    return Results(tmp_path / "results")


@not_on_windows
def test_only_the_user_can_read_results(results):
    folder = save(results, IDS[0])
    assert folder.stat().st_mode & 0o777 == results._folder.stat().st_mode & 0o777 == 0o700
    assert results.find(IDS[0]).tables[0].rows == 10
    assert [path.name for path in results._folder.iterdir()] == [IDS[0]]


def cut(file: Path) -> None:
    file.write_bytes(file.read_bytes()[:-20])


DAMAGES = {
    "no description": lambda folder: (folder / "result.json").unlink(),
    "cut description": lambda folder: cut(folder / "result.json"),
    "no JSON": lambda folder: (folder / "result.json").write_text("[" * 100_000),
    "other JSON": lambda folder: (folder / "result.json").write_text("{}"),
    "cut table": lambda folder: cut(folder / "t.parquet"),
    "cut table for the page": lambda folder: cut(folder / "t.arrow"),
    "empty table": lambda folder: (folder / "t.arrow").write_bytes(b""),
    "no table": lambda folder: (folder / "t.arrow").unlink(),
    "another result": lambda folder: folder.rename(folder.with_name(IDS[1])),
}


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_damaged_result_is_no_result_and_is_replaced(results, damage):
    DAMAGES[damage](save(results, IDS[0]))
    assert results.find(IDS[0]) is None and results.find(IDS[1]) is None
    assert list(results._folder.iterdir()) == []
    save(results, IDS[0])
    assert results.find(IDS[0])


@pytest.mark.parametrize("name", ["t.arrow", "t.parquet"])
def test_damage_in_the_middle_is_found_before_a_result_is_used_again(results, name):
    file = save(results, IDS[0]) / name
    assert results.is_intact(IDS[0])
    content = bytearray(file.read_bytes())
    content[len(content) // 2] ^= 0xFF
    file.write_bytes(content)
    assert results.find(IDS[0])  # reads no whole tables, because the page asks for it often
    assert not results.is_intact(IDS[0]) and results.find(IDS[0]) is None


def test_an_export_of_a_damaged_result_removes_it(results):
    file = save(results, IDS[0], 5000) / "t.parquet"
    content = file.read_bytes()
    file.write_bytes(content[:4] + b"\xff" * (len(content) // 2) + content[4 + len(content) // 2 :])
    assert results.table(IDS[0], "t", "csv") is None
    assert results.find(IDS[0]) is None


def test_publishing_over_a_damaged_result(results):
    cut(save(results, IDS[0]) / "t.parquet")
    save(results, IDS[0])
    assert results.find(IDS[0])


def test_the_first_of_two_equal_results_stays(results):
    folder = save(results, IDS[0])
    number = folder.stat().st_ino
    save(results, IDS[0])
    assert folder.stat().st_ino == number and results.find(IDS[0])


def test_an_incomplete_result_is_not_published(results):
    work = working(results)
    (work / "result").mkdir()
    (work / "result" / "result.json").write_text("{}")
    with pytest.raises(ValueError):
        results.publish(work, IDS[0])
    assert results.find(IDS[0]) is None


def test_the_oldest_unused_results_make_room(results):
    folders = [save(results, id) for id in IDS[:4]]
    for age, folder in zip((400, 300, 200, 100), folders, strict=True):
        os.utime(folder / "result.json", (time.time() - age,) * 2)
    results.find(IDS[0])  # used just now
    size = sum(file.stat().st_size for file in folders[0].iterdir())
    results._max_bytes = int(size * 3.5)
    save(results, IDS[4])
    assert sorted(path.name for path in results._folder.iterdir()) == [IDS[0], IDS[3], IDS[4]]
    results._max_bytes = 10  # a result that is larger than the limit can still be looked at
    save(results, IDS[5])
    assert [path.name for path in results._folder.iterdir()] == [IDS[5]]


def test_what_killed_servers_have_left_is_removed_a_day_later(results):
    new, old = working(results), working(results)
    (old / "t.parquet").write_text("x")
    os.utime(old, (time.time() - 2 * 24 * 3600,) * 2)
    results.clean()
    assert new.exists() and not old.exists()


@pytest.mark.parametrize(
    "name", ["", "..", "../results", "0" * 63, "0" * 65, "G" * 64, IDS[0].upper() + "\n"]
)
def test_other_names_are_no_results(results, name):
    save(results, IDS[0])
    assert results.find(name) is None and results.table(IDS[0], name, "csv") is None


def test_csv_is_made_once(results):
    save(results, IDS[0])
    file = results.table(IDS[0], "t", "csv")
    made = file.stat().st_mtime_ns
    assert file.read_text().startswith("a,b\n0,") and file.read_text().count("\n") == 11
    assert results.table(IDS[0], "t", "csv").stat().st_mtime_ns == made
    assert results.chart(IDS[0], 0) is None
    assert [path.name for path in results._folder.iterdir()] == [IDS[0]]


# --- Files that another program has open ------------------------------------------------------------------------


@pytest.fixture
def busy(monkeypatch):
    """Makes the next moves or reads fail, as Windows does while a file is open."""
    for module in (patient, store):
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(patient, "PATIENCE_S", 0.3)

    def fail(method: str, times: float) -> None:
        real, left = getattr(Path, method), [times]

        def work(path, *arguments):
            left[0] -= 1
            if left[0] >= 0:
                raise PermissionError(13, "in use", str(path))
            return real(path, *arguments)

        monkeypatch.setattr(Path, method, work)

    return fail


def test_a_file_in_use_delays_a_result(results, busy):
    busy("rename", 2)
    save(results, IDS[0])
    busy("replace", 2)
    results.adopt(IDS[0], "day", "1")
    assert results.find(IDS[0]).dataset == "day"
    busy("replace", 2)
    assert results.table(IDS[0], "t", "csv").exists()
    busy("read_bytes", 2)
    assert results.is_intact(IDS[0])
    assert [path.name for path in results._folder.iterdir()] == [IDS[0]]


def test_a_result_that_is_in_use_is_not_damaged(results, busy):
    save(results, IDS[0])
    busy("read_bytes", float("inf"))
    assert results.find(IDS[0]) is None and not results.is_intact(IDS[0])
    assert (results._folder / IDS[0] / "result.json").exists()


def test_what_is_in_use_stays_and_leaves_no_empty_folders(results, busy):
    for id in IDS[:3]:
        save(results, id)
        time.sleep(0.01)
    results._max_bytes = 10
    busy("rename", 1)
    results.tidy(keep=IDS[2])
    assert sorted(path.name for path in results._folder.iterdir()) == [IDS[0], IDS[2]]


def test_a_file_that_is_really_open(results):
    """On Windows it cannot be replaced meanwhile, elsewhere it makes no difference."""
    file = save(results, IDS[0]) / "result.json"
    opened = file.open("rb")
    threading.Timer(0.5, opened.close).start()
    results.adopt(IDS[0], "day", "1")
    opened.close()
    assert results.find(IDS[0]).dataset == "day"
    shutil.rmtree(results._folder / IDS[0])
