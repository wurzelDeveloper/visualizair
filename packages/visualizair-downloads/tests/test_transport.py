"""Downloads with everything that can go wrong."""

from __future__ import annotations

import errno
import hashlib
import socket
import ssl
import threading
import traceback
import urllib.error
from dataclasses import replace
from pathlib import Path

import pytest

from visualizair_downloads import transport
from visualizair_downloads.adsblol.releases import GITHUB
from visualizair_downloads.transport import (
    DownloadError,
    NotThere,
    Refused,
    RemoteFile,
    Transport,
)

ask, fetch = GITHUB.ask, GITHUB.fetch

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
    assert github.agents == {"visualizair/0.1.0"}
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
    with pytest.raises(DownloadError, match=r"1 of 5 MB of day.tar are downloaded"):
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
        DownloadError, match="is full. 0.0 GB more are needed. Make room and start the download again"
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

    monkeypatch.setattr(GITHUB._opener, "open", refuse)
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
    monkeypatch.setattr(transport, "SILENCE_S", 0.2)
    monkeypatch.setattr(transport, "PAUSES_S", ())
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", f"http://127.0.0.1:{silent.getsockname()[1]}")
        with pytest.raises(DownloadError, match="no answer"):
            fetch(day, tmp_path, quiet)


# Answers and parts


@pytest.fixture
def owner() -> Transport:
    """A service with two servers, which both are the one on this computer."""

    def explain(status, headers):
        return f"Wait {headers['X-Wait']} s." if status == 429 else None

    return Transport("Office", ("a.example.org", "b.example.org"), explain)


@pytest.fixture
def office(monkeypatch):
    """What it answers, one after the other: (status, headers, body). ``asked`` has path, headers and body of each request."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = self.rfile.read(int(self.headers["Content-Length"] or 0))
            self.server.asked.append((self.command, self.path, dict(self.headers), body))
            status, headers, answer = self.server.answers.pop(0)
            self.send_response(status)
            for name, value in {"Content-Length": str(len(answer)), **headers}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(answer)

        do_POST = do_GET

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.asked, server.answers = [], []
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()
    server.server_close()


KEY = {"Authorization": "Bearer top-secret-token"}


def test_a_form_and_its_answer(office, owner):
    office.answers = [(200, {"X-Left": "17"}, b'{"a": 1}')]
    answer = owner.request("https://a.example.org/token", data={"id": "me", "secret": "a b&c"})
    assert answer.json() == {"a": 1} and answer.headers.get("x-left") == "17"
    ((method, path, headers, body),) = office.asked
    assert (method, path, body) == ("POST", "/a.example.org/token", b"id=me&secret=a+b%26c")
    assert headers["User-Agent"] == "visualizair/0.1.0"


@pytest.mark.parametrize("host, sent", [("a", True), ("b", False)])
def test_a_key_does_not_follow_to_another_server(office, owner, host, sent):
    office.answers = [
        (302, {"Location": f"https://{host}.example.org/there?signed=x"}, b""),
        (200, {}, b"[]"),
    ]
    owner.ask("https://a.example.org/here", KEY)
    first, second = office.asked
    assert first[2]["Authorization"] == KEY["Authorization"]
    assert second[1] == f"/{host}.example.org/there?signed=x"
    assert ("Authorization" in second[2]) is sent


def test_answers_that_are_errors(office, owner):
    office.answers = [(429, {"X-Wait": "30"}, b"private"), (401, {}, b"private"), (404, {}, b"private")]
    with pytest.raises(Refused, match="^Wait 30 s.$") as caught:
        owner.ask("https://a.example.org/x?key=top-secret", KEY)
    assert caught.value.status == 429 and caught.value.headers.get("x-wait") == "30"
    with pytest.raises(Refused, match="^Office refuses the download .answer 401.. Try again later.$"):
        owner.ask("https://a.example.org/x?key=top-secret", KEY)
    with pytest.raises(NotThere, match="^Office does not have this file.$"):
        owner.ask("https://a.example.org/x?key=top-secret", KEY)


def test_no_error_shows_an_address_or_a_header(office, owner):
    """Neither the message nor the errors behind it."""
    url = "https://a.example.org/x?key=top-secret-key"
    office.answers = [
        (500, {}, b"top-secret-key"),
        (302, {"Location": "https://evil.example.com/?key=top-secret-key"}, b""),
        (200, {}, b"<top-secret-key>"),
        *[(302, {"Location": url}, b"")] * 12,
    ]
    for address in (url, url, url, url, "https://a.example.org/x y?key=top-secret-key"):
        with pytest.raises(DownloadError) as caught:
            owner.ask(address, KEY)
        text = "".join(traceback.format_exception(caught.value))
        assert "top-secret-" not in text, text


def test_a_busy_server_is_asked_again(office, owner):
    office.answers = [(503, {}, b""), (503, {}, b""), (200, {}, b"[]")]
    assert owner.request("https://a.example.org/", again=True).json() == []
    office.answers = [(503, {}, b""), (200, {}, b"[]")]
    with pytest.raises(Refused):
        owner.request("https://a.example.org/")
    office.answers = [(400, {}, b""), (200, {}, b"[]")]
    with pytest.raises(Refused):
        owner.request("https://a.example.org/", again=True)


def test_an_answer_that_breaks_off(office, owner):
    office.answers = [(200, {"Content-Length": "20"}, b'{"a": 1}'), (200, {}, b'{"a": 2}')]
    assert owner.request("https://a.example.org/", again=True).json() == {"a": 2}
    office.answers = [(200, {"Content-Length": "20"}, b'{"a": 1}')]
    with pytest.raises(DownloadError, match="cannot be reached .it ended too early"):
        owner.request("https://a.example.org/")


def test_some_bytes_of_a_file(github, day):
    assert GITHUB.read(day.url, 1000, 512) == DATA[1000:1512]
    github.faults = [("break", 100), ("status", 502)]
    assert GITHUB.read(day.url, 0, 512) == DATA[:512]
    with pytest.raises(DownloadError, match="ended too early"):
        GITHUB.read(day.url, len(DATA) - 5, 10)
    github.continues = False  # it sends everything instead
    with pytest.raises(DownloadError, match="another part"):
        GITHUB.read(day.url, 1000, 512)


def test_a_part_of_a_file_is_continued(github, day, tmp_path):
    part = RemoteFile("half.bin", day.url, 3_000_000, hashlib.sha256(DATA[7:3_000_007]).hexdigest(), first=7)
    github.faults = [("break", 1_000_000)]
    assert GITHUB.fetch(part, tmp_path, quiet).read_bytes() == DATA[7:3_000_007]
    assert github.downloads() == [7, 1_000_007]
    github.continues = False
    with pytest.raises(DownloadError, match="another part"):
        GITHUB.fetch(replace(part, name="other.bin", first=0), tmp_path, quiet)
