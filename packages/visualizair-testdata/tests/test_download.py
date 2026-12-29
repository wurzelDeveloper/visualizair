"""Downloads with everything that can go wrong."""

from __future__ import annotations

import errno
import hashlib
import socket
import ssl
import urllib.error
from pathlib import Path

import pytest

from visualizair_testdata import download
from visualizair_testdata.download import DownloadError, NotThere, RemoteFile, ask, fetch

DATA = bytes(range(256)) * 20_000  # 5 MB, so that it comes in several pieces
PATH = "github.com/adsblol/x/releases/download/v1/day.tar"


@pytest.fixture
def day(github) -> RemoteFile:
    github.files[PATH] = DATA
    return RemoteFile("day.tar", f"https://{PATH}", len(DATA), hashlib.sha256(DATA).hexdigest())


def quiet(fraction: float, text: str) -> None:
    pass


def test_download(github, day, tmp_path):
    steps = []
    path = fetch(day, tmp_path, lambda fraction, text: steps.append((fraction, text)))
    assert path == tmp_path / "day.tar"
    assert path.read_bytes() == DATA
    assert [file.name for file in tmp_path.iterdir()] == ["day.tar"]
    assert [fraction for fraction, _ in steps] == sorted(fraction for fraction, _ in steps)
    assert steps[-1] == (1.0, "Checking day.tar")
    assert github.agents == {"visualizair"}
    # What is there is not downloaded again.
    fetch(day, tmp_path, quiet)
    assert github.downloads() == [0]


def test_broken_connection_is_continued(github, day, tmp_path):
    github.faults = [("break", 1_500_000), ("status", 503), ("break", 2_000_000)]
    fetch(day, tmp_path, quiet)
    assert (tmp_path / "day.tar").read_bytes() == DATA
    first, *later = github.downloads()
    assert first == 0
    assert later == [1_500_000, 1_500_000, 3_500_000]


def test_continued_by_the_next_call(github, day, tmp_path):
    github.faults = [("break", 1_000_000)] + [("break", 0)] * 9
    with pytest.raises(
        DownloadError, match=r"1 of 5 MB of day.tar are downloaded. Run the same command again"
    ):
        fetch(day, tmp_path, quiet)
    assert (tmp_path / "day.tar.part").stat().st_size == 1_000_000
    assert not (tmp_path / "day.tar").exists()
    github.faults, github.asked = [], []
    fetch(day, tmp_path, quiet)
    assert (tmp_path / "day.tar").read_bytes() == DATA
    assert github.downloads() == [1_000_000]


def test_cancelled(github, day, tmp_path):
    def cancel(fraction: float, text: str) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        fetch(day, tmp_path, cancel)
    assert 0 < (tmp_path / "day.tar.part").stat().st_size < len(DATA)
    fetch(day, tmp_path, quiet)
    assert (tmp_path / "day.tar").read_bytes() == DATA


def test_server_that_always_begins_anew(github, day, tmp_path):
    github.continues = False
    (tmp_path / "day.tar.part").write_bytes(DATA[:1000])
    fetch(day, tmp_path, quiet)
    assert (tmp_path / "day.tar").read_bytes() == DATA


def test_damaged_file(github, day, tmp_path):
    github.files[PATH] = b"x" + DATA[1:]
    with pytest.raises(DownloadError, match="damaged on its way and has been deleted"):
        fetch(day, tmp_path, quiet)
    assert list(tmp_path.iterdir()) == []


def test_part_of_another_file(github, day, tmp_path):
    """The rest is appended, and the sum over all of it shows that the beginning was wrong."""
    (tmp_path / "day.tar.part").write_bytes(b"x" * 1000)
    with pytest.raises(DownloadError, match="damaged"):
        fetch(day, tmp_path, quiet)


@pytest.mark.parametrize("data", [DATA + b"more", DATA[:-1]])
def test_other_size_than_announced(github, day, tmp_path, data):
    github.files[PATH] = data
    with pytest.raises(DownloadError, match="on the server, but 5,120,000 were announced"):
        fetch(day, tmp_path, quiet)


@pytest.mark.parametrize("header, value", [("Content-Range", None), ("Content-Length", "abc")])
def test_odd_headers(github, day, tmp_path, header, value):
    github.headers = {header: value}
    (tmp_path / "day.tar.part").write_bytes(DATA[:1000])
    try:
        fetch(day, tmp_path, quiet)
    except DownloadError as error:
        assert "another part" in str(error) and header == "Content-Range"
    else:
        assert (tmp_path / "day.tar").read_bytes() == DATA


def test_foreign_file_is_not_overwritten(github, day, tmp_path):
    (tmp_path / "day.tar").write_bytes(b"mine")
    with pytest.raises(DownloadError, match="is not the file that is needed"):
        fetch(day, tmp_path, quiet)
    assert (tmp_path / "day.tar").read_bytes() == b"mine"


def test_disk_full(github, day, tmp_path, monkeypatch):
    class Full:
        def __init__(self, file) -> None:
            self.file = file

        def __enter__(self):
            return self

        def __exit__(self, *_) -> None:
            self.file.close()

        def write(self, piece: bytes) -> None:
            self.file.write(piece[:1000])
            raise OSError(errno.ENOSPC, "No space left on device")

    really = Path.open

    def opened(path: Path, *mode, **more):
        file = really(path, *mode, **more)
        return Full(file) if path.suffix == ".part" and mode == ("wb",) else file

    monkeypatch.setattr(Path, "open", opened)
    with pytest.raises(
        DownloadError, match="is full. 0.0 GB more are needed. Make room and run the same command"
    ):
        fetch(day, tmp_path, quiet)
    assert (tmp_path / "day.tar.part").read_bytes() == DATA[:1000]
    assert len(github.downloads()) == 1  # trying again would not help


def test_not_there(github, tmp_path):
    with pytest.raises(NotThere):
        fetch(RemoteFile("a", "https://github.com/a/releases/download/a", 5), tmp_path, quiet)
    with pytest.raises(NotThere):
        ask("https://api.github.com/nothing")


def test_too_many_questions(github):
    github.limited = True
    with pytest.raises(DownloadError, match=r"only 60 questions per hour .* Try again after \d\d:\d\d"):
        ask("https://api.github.com/anything")


def test_not_followed_elsewhere(github, day, tmp_path):
    github.redirect = "https://example.org/day.tar"
    with pytest.raises(DownloadError, match="sends the download to example.org, which is not followed"):
        fetch(day, tmp_path, quiet)


@pytest.mark.parametrize(
    "url", ["http://github.com/a", "https://github.com.example.org/a", "file:///etc/passwd"]
)
def test_only_from_github(url):
    with pytest.raises(DownloadError, match="not followed"):
        ask(url)


def test_other_mirrors_are_refused(monkeypatch):
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", "http://192.0.2.1:80")
    with pytest.raises(DownloadError, match="only for tests"):
        ask("https://api.github.com/anything")


def test_offline(monkeypatch):
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", "http://127.0.0.1:1")
    with pytest.raises(DownloadError, match="GitHub cannot be reached .* online"):
        ask("https://api.github.com/anything")


def test_a_certificate_that_the_system_does_not_trust(day, tmp_path, monkeypatch):
    """The computer is online, and trying again would not help."""
    asked = []

    def refuse(*_, **__):
        asked.append(1)
        raise urllib.error.URLError(ssl.SSLCertVerificationError("expired"))

    monkeypatch.setattr(download._OPENER, "open", refuse)
    for call in (lambda: ask("https://api.github.com/x"), lambda: fetch(day, tmp_path, quiet)):
        with pytest.raises(DownloadError, match=r"does not trust the certificate of GitHub \(expired\)"):
            call()
    assert len(asked) == 2


def test_answer_without_sense(github):
    github.files["api.github.com/page"] = b"<html>"
    with pytest.raises(DownloadError, match="makes no sense"):
        ask("https://api.github.com/page")


def test_silent_server(github, day, tmp_path, monkeypatch):
    """A connection that stays open and sends nothing counts as broken."""
    monkeypatch.setattr(download, "SILENCE_S", 0.2)
    monkeypatch.setattr(download, "PAUSES_S", ())
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", f"http://127.0.0.1:{silent.getsockname()[1]}")
        with pytest.raises(DownloadError, match="no answer"):
            fetch(day, tmp_path, quiet)
