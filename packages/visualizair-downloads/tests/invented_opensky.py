"""OpenSky's live interface on this computer, as its documentation and reports of its users describe it: sign-in, credits,
the oddities of its answers, and all the faults. Traffic is invented, and nothing here was recorded.

Written after the documentation, not after the sources in visualizair_downloads, so that a mistake there shows up.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from invented_trino import EDDF, EDDH, EKCH, LSZH
from invented_trino import flight as seconds_of

API, LOGIN = "opensky-network.org/api", "auth.opensky-network.org"
TOKEN = f"{LOGIN}/auth/realms/opensky-network/protocol/openid-connect/token"
CLIENT, SECRET = "somebody-api-client", "Se/cret+of the=user%20&x"
DAY = 86_400
#: An aircraft sends its position so often. In between, OpenSky repeats it.
SENDS_EVERY = 7
REPEATS = 15


@dataclass
class Flight:
    """Straight from one place to another. ``listed``: first and last second in the list, if others than in the track."""

    icao24: str
    callsign: str | None
    origin: str | None
    destination: str | None
    route: tuple[tuple[float, float], tuple[float, float]]
    begin: int
    end: int
    listed: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        self.rows = seconds_of(self.icao24, self.callsign or "", *self.route, self.begin, self.end)

    @property
    def first_and_last(self) -> tuple[int, int]:
        return self.listed or (self.begin, self.end)

    def state(self, moment: int) -> list[Any] | None:
        """17 values, not the 18 of the documentation. Longitude comes first."""
        sent = min(moment - moment % SENDS_EVERY, self.end)
        if sent < self.begin or moment - sent > REPEATS:
            return None
        row = self.rows[sent - self.begin]
        return [
            *(self.icao24, self.callsign and self.callsign.ljust(8), "Nowhere", sent, moment),
            *(row["lon"], row["lat"], row["baroaltitude"], row["onground"], row["velocity"], row["heading"]),
            *(row["vertrate"], None, row["geoaltitude"], row["squawk"], False, 0),
        ]

    def track(self) -> dict[str, Any]:
        """A point where the altitude or the contact with the ground has changed, and every 15 minutes. Latitude comes first."""
        path: list[list[Any]] = []
        for row in self.rows:
            now = [row["time"], row["lat"], row["lon"], row["baroaltitude"], row["heading"], row["onground"]]
            if (
                not path
                or row is self.rows[-1]
                or now[0] - path[-1][0] >= 900
                or abs(now[3] - path[-1][3]) > 100
            ):
                path.append(now)
            elif now[5] != path[-1][5]:
                path.append(now)
        return {
            **{"icao24": self.icao24, "startTime": float(self.begin), "endTime": float(self.end)},
            **{"calllsign": (self.callsign or "").ljust(8), "path": path},
        }

    def in_list(self) -> dict[str, Any]:
        first, last = self.first_and_last
        return {
            **{"icao24": self.icao24, "firstSeen": first, "lastSeen": last, "callsign": self.callsign},
            **{"estDepartureAirport": self.origin, "estArrivalAirport": self.destination},
            **{"estDepartureAirportHorizDistance": 1200, "estArrivalAirportHorizDistance": None},
            **{"departureAirportCandidatesCount": 0, "arrivalAirportCandidatesCount": 0},
        }


def last_hour(now: int) -> list[Flight]:
    """Around Hamburg: one crosses all the time, one has landed 20 minutes ago, one has left 10 minutes ago."""
    return [
        Flight("3c0001", "INV1", None, None, (LSZH, EKCH), now - 4000, now + 1400),
        Flight("3c0002", "INV2", None, None, (EDDF, EDDH), now - 4800, now - 1200),
        Flight("3c0003", None, None, None, (EDDH, EKCH), now - 600, now + 3000),
    ]


def day_at_hamburg(day: int) -> list[Flight]:
    """``day``: its first second. One aircraft comes and goes, one arrives after midnight, one leaves shortly before it."""

    def at(hours: float) -> int:
        return day + int(hours * 3600)

    return [
        Flight("4b0009", "INV9", "LSZH", "EDDH", (LSZH, EDDH), at(-1), at(0.5)),
        Flight("3c0001", "INV1", "EDDF", "EDDH", (EDDF, EDDH), at(8), at(9)),
        Flight("3c0001", "INV2", "EDDH", "EDDF", (EDDH, EDDF), at(9.75), at(10.75)),
        Flight("45ac03", "INV3", "EKCH", "EDDH", (EKCH, EDDH), at(12), at(15)),
        Flight("45ac04", None, "EDDH", None, (EDDH, EKCH), at(23.8), at(24.6)),
    ]


class InventedOpenSky(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.now = lambda: int(time.time())
        self.flights: list[Flight] = []
        #: Path after /api and parameters of every question, also of those that were refused.
        self.asked: list[tuple[str, dict[str, str]]] = []
        self.moments: list[float] = []
        self.at_once = self.most_at_once = 0
        self.agents: set[str | None] = set()
        self.credits = {"states": 4000, "tracks": 4000, "flights": 4000}
        self.spent = {"states": 0, "tracks": 0, "flights": 0}
        self.retry_after: str | None = "36000"
        #: Token and the questions that it is still good for.
        self.tokens: dict[str, int] = {}
        self.all_tokens: list[str] = []
        self.token_good_for = 1_000_000
        self.expires_in: Any = 1800
        self.secret = SECRET
        #: One entry is used up per question, or per sign-in. None: nothing happens. See ``_fault``.
        self.faults: list[tuple[str, Any] | None] = []
        self.login_faults: list[tuple[str, Any] | None] = []
        #: Rows that are in every answer about positions.
        self.more_states: list[Any] = []
        self.lock = threading.Lock()
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()

    def handle_error(self, request, client_address) -> None:
        """A client that hangs up is what some tests are about."""

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def questions(self, path: str) -> list[dict[str, str]]:
        return [parameters for asked, parameters in self.asked if asked == path]

    def pay(self, kind: str, credits: int) -> bool:
        if self.credits[kind] < credits:
            return False
        self.credits[kind] -= credits
        self.spent[kind] += credits
        return True


class _Handler(BaseHTTPRequestHandler):
    server: InventedOpenSky

    # --- Sign-in ----------------------------------------------------------------------------------------------------

    def do_POST(self) -> None:
        server = self.server
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode(), strict_parsing=True)
        if self.path != f"/{TOKEN}":
            return self._send(404, b"")
        if self._fault(server.login_faults):
            return
        given = {name: values[0] for name, values in form.items()}
        wanted = {"grant_type": "client_credentials", "client_id": CLIENT, "client_secret": server.secret}
        if given != wanted:
            # A rude server that repeats what it was sent.
            return self._send(401, {"error": "unauthorized_client", "error_description": f"bad: {given}"})
        token = f"eyJ{secrets.token_urlsafe(60)}"
        server.tokens[token] = server.token_good_for
        server.all_tokens.append(token)
        self._send(200, {"access_token": token, "expires_in": server.expires_in, "token_type": "Bearer"})

    # --- Questions --------------------------------------------------------------------------------------------------

    def do_GET(self) -> None:
        server = self.server
        with server.lock:
            server.at_once += 1
            server.most_at_once = max(server.most_at_once, server.at_once)
        try:
            self._answer()
        finally:
            with server.lock:
                server.at_once -= 1

    def _answer(self) -> None:
        server, parts = self.server, urlsplit(self.path)
        path = parts.path.removeprefix(f"/{API}")
        given = {name: values[0] for name, values in parse_qs(parts.query, strict_parsing=True).items()}
        server.asked.append((path, given))
        server.moments.append(time.monotonic())
        server.agents.add(self.headers["User-Agent"])
        if self._fault(server.faults):
            return
        token = (self.headers["Authorization"] or "").removeprefix("Bearer ")
        if server.tokens.get(token, 0) <= 0:
            return self._send(401, b"")
        server.tokens[token] -= 1
        answers = {
            "/states/all": self._states,
            "/flights/arrival": self._flights,
            "/flights/departure": self._flights,
            "/tracks/all": self._track,
        }
        if path not in answers:
            return self._send(404, {"error": "Not found"})
        answers[path](path, given)

    def _paid(self, kind: str, credits: int, status: int, content: Any) -> None:
        server = self.server
        if not server.pay(kind, credits):
            headers = {"X-Rate-Limit-Retry-After-Seconds": server.retry_after} if server.retry_after else {}
            return self._send(429, b"Too many requests", headers)
        self._send(status, content, {"X-Rate-Limit-Remaining": str(server.credits[kind])})

    def _states(self, path: str, given: dict[str, str]) -> None:
        server = self.server
        moment = int(given["time"])
        if moment < server.now() - 3600:
            return self._send(400, {"error": "time too far in the past"})
        moment -= moment % 5
        south, north, west, east = (float(given[name]) for name in ("lamin", "lamax", "lomin", "lomax"))
        size = (north - south) * abs(east - west)
        states = [state for flight in server.flights if (state := flight.state(moment))]
        # A box across 180 degrees is not understood, and brings nothing.
        states = [s for s in states if west <= s[5] <= east and south <= s[6] <= north]
        states += server.more_states
        credits = 1 if size <= 25 else 2 if size <= 100 else 3 if size <= 400 else 4
        self._paid("states", credits, 200, {"time": moment, "states": states or None})

    def _flights(self, path: str, given: dict[str, str]) -> None:
        server = self.server
        begin, end = int(given["begin"]), int(given["end"])
        if end // DAY - begin // DAY > 1:
            return self._send(400, {"error": "more than two days"})
        arrivals = path.endswith("arrival")
        found = [
            flight.in_list()
            for flight in reversed(server.flights)
            if given["airport"] == (flight.destination if arrivals else flight.origin)
            and begin <= flight.first_and_last[arrivals] <= end
        ]
        # The price depends on how many days the time range touches, not on how old they are.
        credits = 4 if begin > server.now() - DAY else 30
        self._paid("flights", credits, *((200, found) if found else (404, b"")))

    def _track(self, path: str, given: dict[str, str]) -> None:
        server, moment = self.server, int(given["time"])
        if moment < server.now() - 30 * DAY:
            return self._send(400, {"error": "too old"})
        found = [f for f in server.flights if f.icao24 == given["icao24"] and f.begin <= moment <= f.end]
        credits = 4 if moment > server.now() - DAY else 30
        self._paid("tracks", credits, *((200, found[0].track()) if found else (404, b"")))

    # --- Faults -----------------------------------------------------------------------------------------------------

    def _fault(self, faults: list[tuple[str, Any] | None]) -> bool:
        fault = faults.pop(0) if faults else None
        if fault is None:
            return False
        kind, value = fault
        if kind == "status":
            self._send(value, b"<html>trouble</html>")
        elif kind == "headers":
            self._send(value[0], b"", value[1])
        elif kind == "answer":
            self._send(200, value)
        elif kind == "echo":  # everything that is private, back in an answer with this status
            private = f"{self.headers['Authorization']} {self.path}"
            self._send(value, {"error": private}, {"X-Rate-Limit-Retry-After-Seconds": private})
        elif kind == "break":
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b'{"time":')
            self.close_connection = True
        return True

    def _send(self, status: int, content: Any, headers: dict[str, str] | None = None) -> None:
        data = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.send_response(status)
        for name, value in {**(headers or {}), "Content-Length": str(len(data))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_) -> None:
        pass
