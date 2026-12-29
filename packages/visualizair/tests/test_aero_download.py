"""Downloads, from a server on this computer that behaves like a bad one. Nothing here uses the internet."""

import ssl
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import truststore
from aero_files import airspace, navaid, reporting_point, write

from visualizair import aero
from visualizair.aero import network, store
from visualizair.aero.model import Licence
from visualizair.plugins import Cancel, Cancelled

FOLDER = "/s3.openaip.net/openaip-system-exports/"


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.files: dict[str, bytes] = {}
        self.asked: list[tuple[str, dict[str, str]]] = []
        self.answers: list[int] = []
        self.behave = None  # a function that answers in another way
        self.closing = threading.Event()

    def handle_error(self, request, client_address):
        pass  # the client went away, which is what some tests want


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append((self.path, dict(self.headers)))
        if self.server.behave:
            return self.server.behave(self)
        content = self.server.files.get(self.path)
        if content is None:
            return self.answer(404)
        etag = f'"{hash(content)}"'
        if self.headers["If-None-Match"] == etag:
            return self.answer(304)
        self.answer(200, content, ETag=etag)

    def answer(self, status, content=b"", **headers):
        self.server.answers.append(status)
        self.send_response(status)
        for name, value in {"Content-Length": str(len(content)), **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


@pytest.fixture
def server(tmp_path, monkeypatch):
    for name in ("XDG_DATA_HOME", "XDG_CACHE_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    server = Server()
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.closing.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def offer(server, tmp_path):
    def put(name, *features):
        server.files[FOLDER + name] = write(tmp_path / "offered", name, *features).read_bytes()

    return put


def left_over():
    """Files that nobody needs any more after a download that failed."""
    folder = store.aero_folder()
    return [path.name for path in folder.rglob("*") if ".new-" in path.name or path.suffix == ".part"]


def test_a_country_is_downloaded(server, offer):
    offer("de_asp.geojson", airspace())
    offer("de_nav.geojson", navaid())
    said = []
    found = aero.fetch("openaip", "de", progress=lambda share, text: said.append((share, text)))
    info = found.answer()
    assert found.id.startswith("openaip/DE/")
    assert (info["counts"]["airspaces"], info["counts"]["navaids"]) == (1, 1)
    assert (info["title"], info["country"], info["added"]) == ("openAIP Germany", "DE", False)
    assert (info["licence"], info["noncommercial"]) == ("CC BY-NC 4.0", True)
    assert [document["url"] for document in found.facts["documents"]] == [
        "https://s3.openaip.net/openaip-system-exports/de_asp.geojson",
        "https://s3.openaip.net/openaip-system-exports/de_nav.geojson",
    ]
    shares = [share for share, _ in said]
    assert all(0 <= share <= 1 for share in shares) and shares[-1] > 0.9
    # Points are optional: the server was asked, and had none.
    assert [path for path, _ in server.asked] == [
        f"{FOLDER}de_{what}.geojson" for what in ("asp", "nav", "rpp")
    ]
    for _, headers in server.asked:
        assert headers["User-Agent"] == "visualizair"
        assert set(headers) <= {"User-Agent", "Accept-Encoding", "Host", "Connection"}
    assert left_over() == []


def test_airports_are_only_asked_for_with_reporting_points(server, offer):
    offer("de_asp.geojson", airspace())
    offer("de_rpp.geojson", reporting_point(airports=["x1"]))
    airport = {"_id": "x1", "icaoCode": "XXMF", "trafficType": [0]}
    offer("de_apt.geojson", {"properties": airport, "geometry": None})
    found = aero.fetch("openaip", "DE")
    assert [path.split("_")[1][:3] for path, _ in server.asked] == ["asp", "nav", "rpp", "apt"]
    assert found.table("points")["airports"].to_pylist() == [["XXMF"]]
    del server.files[f"{FOLDER}de_apt.geojson"]
    assert aero.fetch("openaip", "DE").table("points")["airports"].to_pylist() == [[]]


def test_a_file_is_only_sent_again_if_it_has_changed(server, offer):
    offer("de_asp.geojson", airspace(name="OLD"))
    aero.fetch("openaip", "DE")
    server.answers.clear()
    again = aero.fetch("openaip", "DE")
    assert server.answers == [304, 404, 404]
    assert again.table("airspaces")["name"].to_pylist() == ["OLD"]
    offer("de_asp.geojson", airspace(name="NEW"))
    server.answers.clear()
    assert aero.fetch("openaip", "DE").table("airspaces")["name"].to_pylist() == ["NEW"]
    assert server.answers == [200, 404, 404]
    assert len(aero.sets()) == 1  # the same day


def test_a_kept_file_that_is_damaged_is_not_used(server, offer):
    offer("de_asp.geojson", airspace())
    aero.fetch("openaip", "DE")
    (kept,) = store.downloads_folder().rglob("*de_asp.geojson")
    kept.write_text("{}")
    server.answers.clear()
    assert aero.fetch("openaip", "DE").answer()["counts"]["airspaces"] == 1
    assert server.answers[0] == 200


def redirect(handler):
    handler.answer(302, Location="http://127.0.0.1:1/elsewhere")


def cut_off(handler):
    handler.send_response(200)
    handler.send_header("Content-Length", "1000")
    handler.end_headers()
    handler.wfile.write(b'{"type"')


def cut_off_in_pieces(handler):
    handler.protocol_version = "HTTP/1.1"
    handler.send_response(200)
    handler.send_header("Transfer-Encoding", "chunked")
    handler.end_headers()
    handler.wfile.write(b"ff\r\n{")


def silent(handler):
    handler.server.closing.wait(5)


def silent_in_the_middle(handler):
    handler.send_response(200)
    handler.send_header("Content-Length", "1000")
    handler.end_headers()
    handler.wfile.write(b"{")
    handler.wfile.flush()
    handler.server.closing.wait(5)


def says_too_large(handler):
    handler.send_response(200)
    handler.send_header("Content-Length", str(400 << 20))
    handler.end_headers()


def grows_too_large(handler):
    handler.send_response(200)
    handler.end_headers()
    for _ in range(300):
        handler.wfile.write(b" " * 1000)


@pytest.mark.parametrize(
    ("behave", "message"),
    [
        (redirect, "which is not followed"),
        (cut_off, "ended too early"),
        (cut_off_in_pieces, "damaged"),
        (silent, "does not answer"),
        (silent_in_the_middle, "does not answer"),
        (says_too_large, "larger than"),
        (grows_too_large, "larger than"),
        (lambda handler: handler.answer(500), "Try again later"),
        (lambda handler: handler.answer(429), "Try again later"),
        (lambda handler: handler.answer(401), "refuses"),
        (lambda handler: handler.answer(404), "openAIP has no data for Germany"),
        (lambda handler: handler.answer(200, b"<html>Please sign in</html>"), "something else than expected"),
        (lambda handler: handler.answer(200, b"[1, 2]"), "something else than expected"),
        (lambda handler: handler.answer(200, b""), "something else than expected"),
    ],
)
def test_a_bad_server_is_explained_and_leaves_nothing(server, monkeypatch, behave, message):
    monkeypatch.setattr(network, "SILENCE_S", 0.4)
    if behave is grows_too_large:
        monkeypatch.setattr(network, "MAX_BYTES", 100_000)
    server.behave = behave
    with pytest.raises(aero.AeroError, match=message):
        aero.fetch("openaip", "DE")
    assert aero.sets() == []
    assert left_over() == []


def test_a_failed_update_keeps_the_old_data(server, offer):
    offer("de_asp.geojson", airspace())
    found = aero.fetch("openaip", "DE")
    offer("de_asp.geojson", airspace(name="NEW"))
    server.behave = cut_off
    with pytest.raises(aero.AeroError):
        aero.fetch("openaip", "DE")
    assert aero.open_set(found.id).table("airspaces")["name"].to_pylist() == ["TEST A1"]
    server.behave = None
    assert aero.fetch("openaip", "DE").table("airspaces")["name"].to_pylist() == ["NEW"]


def test_a_server_that_drips_is_given_up(server, monkeypatch):
    """Every byte arrives in time, but the file would take for ever."""

    def drip(handler):
        handler.send_response(200)
        handler.end_headers()
        while not handler.server.closing.wait(0.05):
            handler.wfile.write(b" ")

    monkeypatch.setattr(network, "TOTAL_S", 0.5)
    server.behave = drip
    began = time.monotonic()
    with pytest.raises(aero.AeroError, match="not complete"):
        aero.fetch("openaip", "DE")
    assert time.monotonic() - began < 3


def test_a_download_can_be_cancelled_while_the_server_is_silent(server):
    cancel = Cancel()
    server.behave = silent
    threading.Timer(0.3, cancel.cancel).start()
    began = time.monotonic()
    with pytest.raises(Cancelled):
        aero.fetch("openaip", "DE", cancel=cancel)
    assert time.monotonic() - began < 2
    assert left_over() == []


def test_a_server_that_is_not_there(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", "http://127.0.0.1:1")
    with pytest.raises(aero.AeroError, match=r"could not be downloaded.*add it here"):
        aero.fetch("openaip", "DE")


def test_the_list_of_countries_is_no_limit(server, offer):
    """openAIP has no data for these today. As soon as it has some, they can be loaded."""
    assert {"DE", "ES", "US"} <= set(aero.sources()["openaip"].countries())
    assert "AS" not in aero.sources()["openaip"].countries()
    with pytest.raises(aero.AeroError, match="openAIP has no data for American Samoa"):
        aero.fetch("openaip", "AS")
    offer("as_asp.geojson", airspace(country="AS"))
    assert aero.fetch("openaip", "AS").id.startswith("openaip/AS/")


def test_countries_that_a_source_does_not_offer(server):
    with pytest.raises(aero.AeroError, match="two letters"):
        aero.fetch("openaip", "../DE")
    with pytest.raises(aero.AeroError, match="no source"):
        aero.fetch("nobody", "DE")
    assert server.asked == []


class Source:
    id, title, url, note = "office", "Office", "https://example.org", ""
    licence = Licence("Test")
    hosts = ("data.example.org",)


@pytest.mark.parametrize(
    "url",
    [
        "http://data.example.org/x",
        "file:///etc/hostname",
        "https://example.org/x",
        "https://data.example.org.evil.example/x",
        "https://data.example.org@evil.example/x",
        "https://user:word@data.example.org/x",
        "https://data.example.org:8443/x",
    ],
)
def test_only_the_named_servers_are_asked(server, tmp_path, url):
    """A plugin says which servers it uses, and the user can rely on it."""
    downloads = network.Downloads(Source(), tmp_path / "kept", lambda share, text: None)
    with pytest.raises(network.DownloadError):
        downloads.get(url)
    assert server.asked == []


def test_the_address_for_tests_can_only_be_this_computer(monkeypatch, tmp_path):
    downloads = network.Downloads(Source(), tmp_path / "kept", lambda share, text: None)
    for mirror in ("http://example.org", "https://127.0.0.1", "http://127.0.0.1.example.org"):
        monkeypatch.setenv("VISUALIZAIR_TEST_DOWNLOADS", mirror)
        with pytest.raises(network.DownloadError, match="only for tests"):
            downloads.get("https://data.example.org/x")


@pytest.mark.parametrize("facts", [{}, {"reason": "CERTIFICATE_VERIFY_FAILED", "verify_message": "expired"}])
def test_a_certificate_that_the_system_does_not_trust(monkeypatch, facts):
    """Python fills in the reason, but the check of Windows and macOS does not."""
    error = ssl.SSLCertVerificationError("expired")
    for name, value in facts.items():
        setattr(error, name, value)

    def refuse(*_, **__):
        raise urllib.error.URLError(error)

    monkeypatch.setattr(network._OPENER, "open", refuse)
    monkeypatch.delenv("VISUALIZAIR_TEST_DOWNLOADS", raising=False)
    with pytest.raises(aero.AeroError, match=r"does not trust the certificate of s3.openaip.net \(expired\)"):
        aero.fetch("openaip", "DE")


def test_downloads_ask_the_system_about_certificates():
    (handler,) = [one for one in network._OPENER.handlers if isinstance(one, urllib.request.HTTPSHandler)]
    assert isinstance(handler._context, truststore.SSLContext)
