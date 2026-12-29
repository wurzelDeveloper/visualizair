"""Folders and files as Linux, Windows and macOS know them: links, hidden marks, other computers, capitals, rights."""

import ctypes
import json
import os
import socket
import stat
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest

from visualizair_server import command, imports, places, sessions
from visualizair_server.imports import Imports, Refused
from visualizair_server.library import Library
from visualizair_server.sessions import Sessions

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="only Windows has them")
on_macos = pytest.mark.skipif(sys.platform != "darwin", reason="only macOS does this")


@pytest.fixture
def junction(monkeypatch):
    """Makes a junction. Elsewhere it is a link that Python does not know as one."""
    made = set()

    def make(link: Path, target: Path) -> None:
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "mklink", "/J", link, target], check=True, capture_output=True)
        else:
            link.symlink_to(target)
            made.add(str(link))

    if sys.platform != "win32":
        is_symlink = os.path.islink
        monkeypatch.setattr(os.path, "islink", lambda path: os.fspath(path) not in made and is_symlink(path))
        for module in (places, imports):
            monkeypatch.setattr(module, "is_junction", lambda path: os.fspath(path) in made)
    return make


@pytest.fixture
def hide(monkeypatch):
    """Hides something as the system does. Linux has no such mark, so there only the rest can be tested."""
    marked, by_name = set(), imports.is_hidden

    def mark(path: Path) -> None:
        if sys.platform == "win32":
            assert ctypes.windll.kernel32.SetFileAttributesW(str(path), stat.FILE_ATTRIBUTE_HIDDEN)
        elif sys.platform == "darwin":
            # -h: of a link itself, not of its target
            subprocess.run(["chflags", "-h", "hidden", path], check=True)
        else:
            marked.add(str(path))

    if sys.platform != "win32":
        monkeypatch.setattr(imports, "is_hidden", lambda path: os.fspath(path) in marked or by_name(path))
    return mark


@pytest.fixture
def tree(tmp_path) -> Path:
    """ "private" is not allowed, "home" is."""
    for folder in ("private", "home/documents", "home/data"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "a.csv").write_text(folder)
    return tmp_path / "home"


def names(allowed: Imports, folder: Path) -> list[str]:
    found = allowed.listing(str(folder))
    return [entry.name for entry in (*found.folders, *found.files)]


# --- Links and hidden things ------------------------------------------------------------------------------------


def test_a_junction_is_a_link(tree, junction):
    junction(tree / "data" / "out", tree.parent / "private")
    junction(tree / "documents" / "inside", tree / "data")
    allowed = Imports(None, (tree,))
    assert names(allowed, tree / "data") == ["a.csv"]
    for path in (tree / "data", tree):
        with pytest.raises(Refused, match="is a link to a place"):
            allowed.files([str(path)])
    with pytest.raises(Refused) as refused:
        allowed.file(str(tree / "data" / "out" / "a.csv"))
    assert refused.value.status == 403
    assert names(allowed, tree / "documents") == ["inside", "a.csv"]
    assert allowed.files([str(tree / "documents")]) == [tree / "documents"]


def test_a_junction_cannot_be_replaced_by_a_dataset(tree, junction):
    junction(tree / "data" / "day", tree.parent / "private")
    with pytest.raises(Refused, match="is a link to another folder"):
        Imports(tree / "data", (tree,)).folder_of("day", overwrite=True)


def test_the_hidden_junctions_of_windows_are_passed_over(tree, junction, hide):
    """Every user has them: "My Music" in the documents, "Application Data" beside them."""
    for link in (tree / "documents" / "My Music", tree / "Application Data"):
        junction(link, tree.parent / "private")
        hide(link)
    allowed = Imports(None, (tree,))
    assert allowed.files([str(tree / "documents")]) == [tree / "documents"]
    assert allowed.files([str(tree)]) == [tree]
    assert names(allowed, tree) == ["data", "documents"]


def test_what_the_system_hides(tree, hide):
    """AppData and ~/Library have ordinary names."""
    (tree / "AppData" / "servers").mkdir(parents=True)
    (tree / "AppData" / "servers" / "8765.json").write_text("SECRET")
    (tree / "ntuser.dat").write_text("SECRET")
    hide(tree / "AppData")
    hide(tree / "ntuser.dat")
    allowed = Imports(None, (tree,))
    assert names(allowed, tree) == ["data", "documents"]
    for path in ("AppData", "AppData/servers", "AppData/servers/8765.json", "ntuser.dat"):
        with pytest.raises(Refused) as refused:
            allowed.file(str(tree / path))
        assert refused.value.status == 403
    # What the user has allowed counts, wherever it is. The folder of the tests is in there itself on Windows.
    inside = Imports(None, (tree / "AppData",))
    assert names(inside, tree / "AppData") == ["servers"]


@pytest.mark.skipif(
    sys.platform != "win32" or "CI" not in os.environ, reason="reads the documents of the user"
)
def test_the_folders_of_the_real_user():
    home = Path.home()
    allowed = Imports(None, (home,))
    assert "AppData" not in names(allowed, home)
    if (home / "Documents").resolve().is_relative_to(home):  # it can be in OneDrive or on another disk
        assert allowed.files([str(home / "Documents")])


@on_macos
def test_the_library_of_the_real_user():
    assert "Library" not in names(Imports(None, (Path.home().resolve(),)), Path.home())


# --- Other computers --------------------------------------------------------------------------------------------

SHARE = PureWindowsPath(r"\\office\Recordings\2026")


@pytest.mark.parametrize(
    ("path", "folders", "elsewhere"),
    [
        (r"\\192.0.2.1\share\x", [r"C:\data"], True),
        ("//192.0.2.1/share/x", [r"C:\data"], True),
        (r"\\?\UNC\192.0.2.1\share\x", [r"C:\data"], True),
        (r"\\.\pipe\x", [r"C:\data"], True),
        (r"\\office\recordings\2025", [SHARE], False),
        (r"\\office\private\2025", [SHARE], True),
        (r"D:\data", [r"C:\data"], False),
    ],
)
def test_paths_to_other_computers(path, folders, elsewhere):
    assert places.is_elsewhere(PureWindowsPath(path), map(PureWindowsPath, folders)) is elsewhere


@on_windows
@pytest.mark.parametrize(
    "path",
    [r"\\192.0.2.1\share\x", "//192.0.2.1/share/x", r"\\?\UNC\192.0.2.1\share", r"\??\UNC\192.0.2.1\s"],
)
def test_no_other_computer_is_asked(tree, data, monkeypatch, path):
    """Windows would offer it the login of the user."""
    asked = []
    for module, name in ((os.path, "realpath"), (os, "stat"), (os, "lstat")):
        real = getattr(module, name)
        monkeypatch.setattr(
            module, name, lambda p, *a, real=real, **k: asked.append(str(p)) or real(p, *a, **k)
        )
    library = Library([data])
    with pytest.raises(Refused):
        Imports(None, (tree,)).file(path)
    assert library.at(path) is None
    assert asked and not [one for one in asked if "192.0.2.1" in one]


# --- One folder, several names ----------------------------------------------------------------------------------


def test_a_dataset_is_found_by_every_name_of_its_folder(data, tmp_path):
    library = Library([data])
    (entry,) = library.entries()
    (tmp_path / "link").symlink_to(data)
    for path in (
        data / "small day",
        str(tmp_path / "link" / "small day"),
        data / "none" / ".." / "small day",
    ):
        assert library.at(path) is entry
    for path in ("small day", data, data / "none", "a\0b", ""):
        assert library.at(path) is None
    other_capitals = data / "SMALL day"
    assert library.at(other_capitals) is (entry if other_capitals.exists() else None)


@pytest.mark.skipif(sys.platform == "linux", reason="Linux tells capitals apart")
def test_an_allowed_folder_in_other_capitals(tree):
    allowed = Imports(None, (tree,))
    assert allowed.file(str(tree.parent / "HOME" / "Data" / "a.csv")).samefile(tree / "data" / "a.csv")
    (tree / ".secret").mkdir()
    for path in (tree.parent / "PRIVATE", tree.parent / "HOME" / ".Secret"):
        with pytest.raises(Refused):
            allowed.file(str(path))


@pytest.mark.parametrize("system", ["win32", "darwin"])
def test_saved_views_belong_to_the_folder_however_it_is_written(tmp_path, monkeypatch, system):
    store = Sessions(tmp_path / "views")
    monkeypatch.setattr(sessions, "sys", SimpleNamespace(platform="linux"))
    typed, other = tmp_path / "Data" / "Zürich", tmp_path / "data" / "ZU\u0308RICH"
    store.save(typed, "old", {"a": 1})  # as the first versions did it everywhere
    store.save(typed, "both", {"a": 1})
    monkeypatch.setattr(sessions, "sys", SimpleNamespace(platform=system))
    if system == "win32":
        monkeypatch.setattr(os.path, "normcase", lambda path: str(path).lower())
        other = tmp_path / "data" / "ZÜRICH"
    store.save(other, "new", {"a": 2})
    store.save(other, "both", {"a": 2})
    assert [name for name, _ in store.names(typed)] == ["both", "new", "old"]
    assert store.load(other, "old") == {"a": 1} and store.load(typed, "both") == {"a": 2}
    left = [json.loads(file.read_bytes()) for file in (tmp_path / "views").rglob("*.json")]
    assert len(left) == 4  # nothing was thrown away
    assert store.delete(typed, "old") and store.load(other, "old") is None


# --- Names and rights -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["aux", "CON", "nul.2026", "COM1", "lpt9.csv"])
def test_names_that_windows_keeps(name):
    with pytest.raises(Refused, match="Windows keeps the name"):
        imports._checked(name)
    for harmless in ("auxiliary", "com1 x", "my nul", "console"):
        assert imports._checked(harmless) == harmless


@on_windows
def test_a_folder_that_cannot_be_written_to(tree):
    assert Imports.allowed(tree / "data", [tree], True).reason is None
    assert [path.name for path in (tree / "data").iterdir()] == ["a.csv"]
    subprocess.run(["icacls", tree / "data", "/deny", "*S-1-1-0:(WD,AD)"], check=True, capture_output=True)
    try:
        try:
            (tree / "data" / "attempt").mkdir()
        except PermissionError:
            pass
        else:
            pytest.skip("an administrator in Git Bash may write everywhere")
        assert "cannot be written" in Imports.allowed(tree / "data", [tree], True).reason
    finally:
        subprocess.run(["icacls", tree / "data", "/remove:d", "*S-1-1-0"], check=True, capture_output=True)


def test_a_backslash_before_the_closing_quote(monkeypatch):
    path = Path('my data" --port 9000')
    monkeypatch.setattr(places, "sys", SimpleNamespace(platform="linux"))
    assert places.no_folder(path) == f"{path} is not a folder"
    monkeypatch.setattr(places, "sys", SimpleNamespace(platform="win32"))
    assert "Leave out the backslash" in places.no_folder(path)


# --- Ports ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("hosts", [("127.0.0.1", "0.0.0.0"), ("0.0.0.0", "127.0.0.1")])
def test_two_servers_do_not_share_a_port(hosts):
    with command._listen(hosts[0], None) as one, command._listen(hosts[1], None) as two:
        assert one.getsockname()[1] != two.getsockname()[1]


def test_the_question_whether_a_port_is_answered():
    """macOS needs it before it opens a port."""
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        for family in (socket.AF_INET, socket.AF_INET6):
            assert command._is_answered(family, port)
    assert not command._is_answered(socket.AF_INET, port)


def test_all_addresses_are_also_those_of_ipv4():
    try:
        socket.create_server(("::1", 0), family=socket.AF_INET6).close()
    except OSError:
        pytest.skip("this computer has no IPv6")
    with command._listen("::", None) as listener:
        socket.create_connection(("127.0.0.1", listener.getsockname()[1]), 3).close()


def test_the_event_loop_that_keeps_its_port(monkeypatch):
    for system, version, loop in (
        ("linux", (3, 11, 9), "auto"),
        ("win32", (3, 13, 9), "asyncio:SelectorEventLoop"),
        ("win32", (3, 14, 10), "asyncio:SelectorEventLoop"),
        ("win32", (3, 14, 11), "auto"),
    ):
        monkeypatch.setattr(command, "sys", SimpleNamespace(platform=system, version_info=version))
        assert command._loop() == loop
