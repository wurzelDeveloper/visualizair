"""Nobody without the token, no other website, and no trick with names or sizes gets anything."""

import asyncio
import base64
import hashlib
import re
from dataclasses import replace
from urllib.parse import unquote_to_bytes

import pytest
from conftest import BEARER, HOST, TOKEN, write_csv
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from visualizair_server import pages
from visualizair_server.app import MAX_BODY, create_app
from visualizair_server.guard import Guard

DS = "/api/datasets/small-day-342b42"
OWN = {"origin": f"http://{HOST}"}
AREA = {"polygon": [[9, 53], [11, 53], [10, 54]]}


@pytest.fixture
def browser(stranger):
    """A browser that has opened the printed address."""
    answer = stranger.get(f"/?token={TOKEN}", follow_redirects=False)
    assert (answer.status_code, answer.headers["location"]) == (303, "/")
    return stranger


def every_route(app) -> list[tuple[str, str]]:
    api = app._app._plain
    values = {
        "ds": "small-day-342b42",
        "day": "2026-05-01",
        "level": "5s",
        "hour": "10",
        "flight_id": "1",
        "name": "x",
        **{"id": "0" * 64, "plugin": "p", "analysis": "a", "version": "0", "path": "index.js"},
        **{"table": "points", "kind": "csv", "number": "0"},
        **{"attributes": "a", "source": "s", "country": "DE", "date": "2026-01-01", "places": "airports"},
        **{"set": "rules", "column": "rules"},
    }
    return [
        (method.upper(), path.format(**values))
        for path, methods in api.openapi()["paths"].items()
        for method in methods
    ] + [("GET", "/api/openapi.json"), ("GET", "/api/basemap.json"), ("GET", "/api"), ("GET", "/api/")]


# --- Token ------------------------------------------------------------------------------------------------------


def test_nothing_below_api_answers_without_the_token(stranger):
    routes = every_route(stranger.app)
    assert len(routes) >= 30
    for method, path in routes:
        for headers in ({}, {"authorization": "Bearer wrong"}, {"cookie": "visualizair-8765=wrong"}):
            answer = stranger.request(method, path, headers=headers | OWN)
            assert answer.status_code == 401, (method, path)
            assert "visualizair serve" in answer.json()["detail"]


def test_the_printed_address_gives_a_cookie_and_hides_the_token(stranger):
    answer = stranger.get(f"/?token={TOKEN}&view=a%20b", follow_redirects=False)
    assert (answer.status_code, answer.headers["location"]) == (303, "/?view=a+b")
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith(f"visualizair-8765={TOKEN};")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert answer.headers["cache-control"] == "no-store"
    assert stranger.get("/api/datasets").status_code == 200
    assert stranger.get("/").status_code == 200


@pytest.mark.parametrize("address", ["/", "/?token=", "/?token=wrong", "/index.html", "/?token=%ff%C3%A4"])
def test_the_page_explains_a_missing_token(stranger, address):
    answer = stranger.get(address)
    assert answer.status_code == 401
    assert "set-cookie" not in answer.headers
    assert "needs a token" in answer.text and TOKEN not in answer.text


def test_the_token_does_not_count_in_other_addresses(stranger):
    assert stranger.get(f"/api/datasets?token={TOKEN}").status_code == 401


@pytest.mark.parametrize("cookie", ["", "=;;;=", 'visualizair-8765="', "visualizair-9999=" + TOKEN, "ä=ö"])
def test_strange_cookies_are_no_ticket(stranger, cookie):
    assert stranger.get("/api/datasets", headers={"cookie": cookie.encode()}).status_code == 401


@pytest.mark.parametrize(
    "other", ['prefs={"theme":"dark","n":1}', "theme=dark mode", "foo", "a@b=1", "x[0]=1", "name=Köln"]
)
def test_cookies_of_other_programs_do_not_lock_the_user_out(stranger, other):
    """The cookies of all ports of this computer arrive together, in any form."""
    for cookies in (f"{other}; visualizair-8765={TOKEN}", f"visualizair-8765={TOKEN}; {other}"):
        assert stranger.get("/api/datasets", headers={"cookie": cookies.encode()}).status_code == 200


# --- Host -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "evil.example",
        "evil.example:8765",
        "127.0.0.1.evil.example:8765",
        "localhost.evil.example",
        "192.168.1.5",
        "",
    ],
)
def test_other_names_are_refused_even_with_the_token(client, host):
    for path in ("/", "/api/datasets", f"/?token={TOKEN}", "/basemap/places.geojson"):
        answer = client.get(path, headers={"host": host}, follow_redirects=False)
        assert answer.status_code == 403
        assert "set-cookie" not in answer.headers


@pytest.mark.parametrize("host", ["localhost:8765", "LOCALHOST", "127.0.0.1:1234", "[::1]:8765", "127.0.0.2"])
def test_this_computer_has_several_names(client, host):
    assert client.get("/api/datasets", headers={"host": host}).status_code == 200


def test_a_server_for_the_network_answers_to_addresses_but_not_to_names():
    guard = Guard(None, TOKEN, "0.0.0.0", 8765)
    assert guard._is_own_name("192.168.1.5:8765") and guard._is_own_name("[fe80::1]:8765")
    assert not guard._is_own_name("evil.example:8765")
    assert Guard(None, TOKEN, "radar.lab", 8765)._is_own_name("radar.lab:8765")


# --- Origin -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "null",
        "http://evil.example",
        "http://127.0.0.1:5173",
        f"https://{HOST}",
        f"http://{HOST}.evil.example",
    ],
)
def test_other_websites_cannot_change_or_search(browser, origin):
    headers = {} if origin is None else {"origin": origin}
    assert browser.post(f"{DS}/flights/search", json=AREA, headers=headers).status_code == 403
    assert browser.put("/api/sessions/small-day-342b42/x", json={}, headers=headers).status_code == 403
    assert browser.delete("/api/sessions/small-day-342b42/x", headers=headers).status_code == 403
    if origin:  # also not with the token itself
        assert browser.post(f"{DS}/flights/search", json=AREA, headers=headers | BEARER).status_code == 403


def test_other_websites_cannot_start_or_change_anything(browser):
    """Every address that does more than answer, whatever is added to the program later."""
    routes = [(method, path) for method, path in every_route(browser.app) if method != "GET"]
    assert {path.split("/")[2] for _, path in routes} >= {
        "aero",
        "analyses",
        "attributes",
        "datasets",
        "imports",
        "jobs",
        "labels",
        "last",
        "results",
        "sessions",
    }
    for method, path in routes:
        for origin in ("http://evil.example", "null", "http://127.0.0.1:5173"):
            answer = browser.request(method, path, headers={"origin": origin}, json={})
            assert answer.status_code == 403 and "another website" in answer.json()["detail"], path


def test_the_page_itself_can(browser):
    assert browser.post(f"{DS}/flights/search", json=AREA, headers=OWN).status_code == 200
    assert browser.put("/api/sessions/small-day-342b42/x", json={}, headers=OWN).status_code == 200


def test_no_answer_allows_other_origins(browser):
    for path in ("/", "/api/datasets", "/basemap/places.geojson"):
        answer = browser.get(path, headers={"origin": "http://evil.example"})
        assert not any(name.startswith("access-control") for name in answer.headers)
        assert answer.headers["cross-origin-resource-policy"] == "same-origin"
    asked = browser.options(
        "/api/datasets", headers={"origin": "http://evil.example", "access-control-request-method": "GET"}
    )
    assert asked.status_code == 403


# --- WebSocket --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headers", "signed_in"),
    [
        ({}, False),
        (OWN, False),
        (OWN | {"authorization": "Bearer wrong"}, False),
        ({}, True),
        ({"origin": "http://evil.example"}, True),
        ({"origin": "http://127.0.0.1:5173"}, True),
        (OWN | {"host": "evil.example:8765"}, True),
        ({"origin": "http://evil.example:8765", "host": "evil.example:8765"}, True),
        (BEARER | {"origin": "http://evil.example"}, True),
    ],
)
def test_the_socket_is_closed_for_others(stranger, headers, signed_in):
    cookies = {"cookie": f"visualizair-8765={TOKEN}"} if signed_in else {}
    with pytest.raises(WebSocketDisconnect) as refused:
        with stranger.websocket_connect(f"ws://{HOST}/api/events", headers=headers | cookies):
            pass
    assert refused.value.code == 1008


@pytest.mark.parametrize("headers", [OWN | {"cookie": f"visualizair-8765={TOKEN}"}, BEARER, BEARER | OWN])
def test_the_socket_opens_for_the_page_and_for_programs(stranger, headers):
    with stranger.websocket_connect(f"ws://{HOST}/api/events", headers=headers) as socket:
        socket.send_text("whatever")


# --- Paths ------------------------------------------------------------------------------------------------------

TRICKS = [
    *(
        "..",
        "../..",
        "..%2f..",
        "%2e%2e",
        "%2e%2e%2f%2e%2e%2fsecret",
        "....//",
        "..\\..",
        "..%5c..",
        "%00",
        "small-day-342b42%00",
    ),
    *(
        "/etc/passwd",
        "%2fetc%2fpasswd",
        "*",
        "small-day-342b42/../small-day-342b42",
        "~",
        "C:%5c",
        "%c0%ae%c0%ae%2f",
    ),
]


@pytest.fixture
def secrets(data):
    """Files next to the dataset that must never be sent."""
    write_csv(data / "secret.csv")
    (data.parent / "secret").write_text("SECRET")
    (data / "small day" / "secret").write_text("SECRET")


@pytest.mark.parametrize("trick", TRICKS)
def test_no_name_leads_out_of_the_datasets(client, secrets, trick):
    addresses = [
        f"/api/datasets/{trick}",
        f"/api/datasets/{trick}/flights.arrow",
        f"{DS}/tracks/{trick}/raw/10.arrow",
        f"{DS}/tracks/2026-05-01/{trick}/10.arrow",
        f"{DS}/tracks/2026-05-01/raw/{trick}.arrow",
        f"{DS}/flights/{trick}.arrow",
        f"{DS}/labels/{trick}/rules.arrow",
        f"{DS}/labels/rules/{trick}.arrow",
        f"/api/sessions/{trick}/x",
        f"/api/sessions/small-day-342b42/{trick}",
        f"/basemap/{trick}",
        f"/basemap/glyphs/{trick}/0-255.pbf",
        f"/{trick}",
        f"/assets/{trick}",
    ]
    for address in addresses:
        status, body = raw_request(client, "GET", address)
        # 307 leads to the same address with a slash at the end.
        assert status in (307, 401, 404, 405, 422) or is_the_page(address, body), (address, status)
        assert b"SECRET" not in body and b"root:" not in body and b"3c0000" not in body


def is_the_page(address: str, body: bytes) -> bool:
    if body == pages.MISSING_PAGE.encode():  # it stands for the start page as long as that is not built
        return True
    return not address.startswith(("/api", "/basemap")) and body.lstrip().lower().startswith(
        b"<!doctype html>"
    )


def raw_request(client, method: str, address: str, body: bytes = b"", headers=()) -> tuple[int, bytes]:
    """Without the tidying of addresses that a client library does."""
    path, _, query = address.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote_to_bytes(path).decode("utf-8", "replace"),  # as uvicorn does it
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [(b"host", HOST.encode()), (b"authorization", f"Bearer {TOKEN}".encode()), *headers],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 8765),
        "state": {},
    }
    parts = [body[i : i + 65536] for i in range(0, len(body), 65536)] or [b""]
    sent = []

    async def receive():
        if not parts:
            await asyncio.sleep(3600)
        part = parts.pop(0)
        return {"type": "http.request", "body": part, "more_body": bool(parts)}

    async def send(message):
        sent.append(message)

    try:
        client.portal.call(client.app, scope, receive, send)
    except Exception:
        if not sent:  # the server reports an error to its own log after it has answered
            raise
    content = b"".join(message.get("body", b"") for message in sent[1:])
    return sent[0]["status"], content


@pytest.mark.parametrize(
    "path",
    [
        "tracks/2026-05-01/L0/10.arrow",
        "tracks/2026-05-01/5S/10.arrow",
        "tracks/2026-05-01/raw/24.arrow",
        "tracks/2026-05-01/raw/7.arrow",
        "tracks/2026-05-01/raw/-1.arrow",
        "tracks/2026-05-01/raw/10%0a.arrow",
        "tracks/2026-13-01/raw/10.arrow",
        "tracks/today/raw/10.arrow",
        "tracks/20260501/raw/10.arrow",
        "tracks/1777593600/raw/10.arrow",
        "tracks/2026-05-01T00:00/raw/10.arrow",
        "flights/1%20OR%201=1.arrow",
        "flights/-1.arrow",
        "flights/99999999999999999999999.arrow",
    ],
)
def test_only_exact_days_levels_hours_and_numbers(client, path):
    answer = client.get(f"{DS}/{path}")
    assert answer.status_code == 422 and isinstance(answer.json()["detail"], str)


@pytest.mark.parametrize(
    "name", ["%20", ".", "..", "a%2Fb", "a%5Cb", "a%00b", "a%0Ab", "a%E2%80%AEb", "x" * 81]
)
def test_names_of_views_are_checked(client, settings, name):
    status, _ = raw_request(client, "PUT", f"/api/sessions/small-day-342b42/{name}", b"{}")
    assert status in (404, 405, 422)
    folder = settings.sessions._folder
    assert not folder.exists() or list(folder.rglob("*.json")) == []


def test_views_stay_in_their_folder(client, settings, tmp_path):
    for name in ("CON", "a:b", "x" * 80, "ü" * 80, "..a", "a.json", "%"):
        assert (
            client.put(f"/api/sessions/small-day-342b42/{name.replace('%', '%25')}", json={}).status_code
            == 200
        )
    files = [
        file for file in tmp_path.rglob("*") if file.is_file() and not file.is_relative_to(tmp_path / "data")
    ]
    assert len(files) == 7
    assert all(file.parent.parent == settings.sessions._folder for file in files)


# --- Size -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/api/sessions/small-day-342b42/big"),
        ("PUT", "/api/last"),
        ("POST", f"{DS}/flights/search"),
        ("POST", f"{DS}/labels/rules"),
        ("POST", "/api/labels"),
    ],
)
def test_large_bodies_are_refused(client, method, path):
    body = b'{"a":"' + b"x" * MAX_BODY + b'"}'
    kind = (b"content-type", b"application/json")
    assert client.request(method, path, content=body).status_code == 413
    # Also if the length is not stated, or stated wrongly.
    assert raw_request(client, method, path, body, [kind])[0] == 413
    assert client.get("/api/sessions?dataset=small-day-342b42").json() == []


def test_a_body_just_below_the_limit_is_fine(client):
    assert (
        client.put("/api/sessions/small-day-342b42/big", json={"a": "x" * (MAX_BODY - 100)}).status_code
        == 200
    )


# --- Rules for the page -----------------------------------------------------------------------------------------


def test_the_page_can_only_load_from_here(client):
    for path in ("/", "/api/datasets", "/nothing", "/basemap/places.geojson"):
        answer = client.get(path)
        rules = dict(rule.split(" ", 1) for rule in answer.headers["content-security-policy"].split("; "))
        assert rules["default-src"] == "'none'"
        assert rules["connect-src"] == "'self'"
        # Only the page itself, once it is built, has an import map: see the next test.
        assert re.fullmatch("'self'( 'sha256-[^' ]+')?" if path == "/" else "'self'", rules["script-src"])
        assert "unsafe" not in answer.headers["content-security-policy"]
        assert rules["frame-ancestors"] == "'none'"
        assert answer.headers["x-content-type-options"] == "nosniff"


def test_only_the_import_map_may_stand_in_the_page(tmp_path):
    index = tmp_path / "static" / "index.html"
    index.parent.mkdir()
    page = pages.Page(index.parent)
    app = Guard(page, TOKEN, "127.0.0.1", 8765, (), page.inline_scripts)
    reader = TestClient(app, base_url=f"http://{HOST}", headers=BEARER)

    def scripts(path="/"):
        rules = reader.get(path).headers["content-security-policy"].split("; ")
        return next(rule for rule in rules if rule.startswith("script-src"))

    assert scripts() == "script-src 'self'"
    text = '{"imports": {"a": "/shared/a.js"}}'
    index.write_text(f'<script type="importmap">{text}</script><script>alert(1)</script>')
    digest = base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()
    assert scripts() == scripts("/index.html") == f"script-src 'self' 'sha256-{digest}'"
    index.write_bytes(b"<script type=importmap crossorigin>\r\n{}\r\n</script>")  # built again
    digest = base64.b64encode(hashlib.sha256(b"\n{}\n").digest()).decode()
    assert scripts() == f"script-src 'self' 'sha256-{digest}'"
    (index.parent / "shared").mkdir()
    (index.parent / "shared" / "a.js").write_text("export {}")
    shared = reader.get("/shared/a.js")
    assert shared.headers["cache-control"] == "no-cache"
    assert "sha256" not in shared.headers["content-security-policy"]


def test_only_named_hosts_are_added(settings):
    app = create_app(
        replace(settings, basemap="https://a.org/style.json", hosts=("https://a.org", "*.tiles.org"))
    )
    with TestClient(app, base_url=f"http://{HOST}", headers=BEARER) as client:
        rules = client.get("/").headers["content-security-policy"]
        assert "connect-src 'self' https://a.org https://*.tiles.org;" in rules
        assert re.search("; script-src 'self'( 'sha256-[^' ]+')?;", rules)
        assert client.get("/api/config").json()["basemap"]["style"] == "https://a.org/style.json"
