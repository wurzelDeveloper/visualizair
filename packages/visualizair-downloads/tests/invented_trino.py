"""OpenSky's historical database on this computer: Trino's protocol with invented traffic, the sign-in, and all the faults.

DuckDB answers the queries, so what is in them counts. Nothing here was recorded.

With ``server.load = Load(...)`` a query takes time as well, on a ``Clock`` that costs the tests none, and it is ended after
five minutes. How long a query really takes at OpenSky is not known. The numbers are chosen so that they fit to what is: a day
of 25 NM around an airport works, a day of Germany does not.
"""

from __future__ import annotations

import base64
import gzip
import itertools
import json
import math
import re
import threading
import time as real_time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import duckdb
import pyarrow as pa

HOST = "trino.opensky-network.org"
#: 2025-07-10, a Thursday.
DAY = 1_752_105_600
EDDF, EDDH, EKCH, LSZH = (50.03, 8.57), (53.63, 9.99), (55.62, 12.65), (47.46, 8.55)
FOOT_STEP, RATE_STEP = 7.62, 0.32512

STATES = {
    **{"time": pa.int64(), "icao24": pa.string(), "lat": pa.float64(), "lon": pa.float64()},
    **{"velocity": pa.float64(), "heading": pa.float64(), "vertrate": pa.float64(), "callsign": pa.string()},
    **{"onground": pa.bool_(), "alert": pa.bool_(), "spi": pa.bool_(), "squawk": pa.string()},
    **{"baroaltitude": pa.float64(), "geoaltitude": pa.float64(), "lastposupdate": pa.float64()},
    **{"lastcontact": pa.float64(), "serials": pa.list_(pa.int32()), "hour": pa.int64()},
}
FLIGHTS = {
    **{"icao24": pa.string(), "firstseen": pa.int64(), "estdepartureairport": pa.string()},
    **{"lastseen": pa.int64(), "estarrivalairport": pa.string(), "callsign": pa.string(), "day": pa.int64()},
}


def at(clock: str, day: int = DAY) -> int:
    hours, minutes = map(int, clock.split(":"))
    return day + 3600 * hours + 60 * minutes


def flight(icao24: str, callsign: str, origin: tuple, target: tuple, begin: int, end: int) -> list[dict]:
    """Straight from one place to the other, up to 6,000 m and down again. One vector per second."""
    rows = []
    north, east = target[0] - origin[0], target[1] - origin[1]
    metres_north = math.radians(north) * 6_371_009
    metres_east = math.radians(east) * 6_371_009 * math.cos(math.radians((origin[0] + target[0]) / 2))
    speed = math.hypot(metres_north, metres_east) / (end - begin)
    heading = math.degrees(math.atan2(metres_east, metres_north)) % 360
    for time in range(begin, end + 1):
        # The position was received a little before.
        received = time - 0.3
        share = max(received - begin, 0) / (end - begin)
        height = min((time - begin) * 10.0, (end - time) * 10.0, 6000.0)
        rate = 0.0 if height == 6000 else 10.0 if share < 0.5 else -10.0
        rows.append(
            {
                **{"time": time, "hour": time - time % 3600, "icao24": icao24, "callsign": callsign},
                **{"lat": origin[0] + north * share, "lon": origin[1] + east * share},
                **{"velocity": speed, "heading": heading, "vertrate": round(rate / RATE_STEP) * RATE_STEP},
                **{"onground": height < 5, "alert": False, "spi": False, "squawk": "1000", "serials": [1]},
                "baroaltitude": round(height / FOOT_STEP) * FOOT_STEP,
                "geoaltitude": round(height / FOOT_STEP) * FOOT_STEP + 6 * FOOT_STEP,
                **{"lastposupdate": received, "lastcontact": time - 0.1},
            }
        )
    return rows


def in_list(icao24: str, callsign: str, origin: str | None, target: str | None, begin: int, end: int) -> dict:
    """A row of the table of flights, which is filed under the day of its end.

    For times that OpenSky does not know, put None there afterwards: ``in_list(...) | {"firstseen": None}``.
    """
    return {
        **{"icao24": icao24, "callsign": callsign, "firstseen": begin, "lastseen": end},
        **{"estdepartureairport": origin, "estarrivalairport": target, "day": end - end % 86_400},
    }


@cache
def usual_traffic() -> tuple[list[dict], list[dict]]:
    """At Hamburg one lands and leaves again, one turns so quickly that its two flights overlap in the list, one passes by."""
    states = [
        *flight("3c0001", "INV1", EDDF, EDDH, at("08:20"), at("09:20")),
        *flight("3c0001", "INV2", EDDH, EDDF, at("09:50"), at("10:50")),
        *flight("3c0003", "INV5", LSZH, EDDH, at("08:30"), at("09:40")),
        *flight("3c0003", "INV6", EDDH, EKCH, at("09:41"), at("10:20")),
        *flight("4b0002", "INV3", LSZH, EKCH, at("09:00"), at("10:30")),
    ]
    # What was heard last is repeated for five minutes.
    states += [
        states[3600] | {"time": time, "hour": time - time % 3600}
        for time in range(at("09:20") + 1, at("09:25"))
    ]
    flights = [
        in_list("3c0001", "INV1", "EDDF", "EDDH", at("08:20"), at("09:20")),
        in_list("3c0001", "INV2", "EDDH", "EDDF", at("09:50"), at("10:50")),
        in_list("3c0003", "INV5", "LSZH", "EDDH", at("08:30"), at("09:42")),
        in_list("3c0003", "INV6", "EDDH", "EKCH", at("09:39"), at("10:20")),
        in_list("4b0002", "INV3", "LSZH", "EKCH", at("09:00"), at("10:30")),
    ]
    return states, flights


class Clock:
    """In the place of the module ``time``. Whoever sleeps only moves its hand, and so does the work of the server."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    time = monotonic

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if seconds < 0.05:  # perhaps somebody waits for another thread, which needs real time
            real_time.sleep(min(seconds, 0.001))


@dataclass
class Load:
    """What a query costs, by the hours that it reads, the area and the rows."""

    clock: Clock = field(default_factory=Clock)
    #: Whether a shorter time inside an hour makes the server read less.
    shorter_reads_less: bool = True
    #: What happens to a query that runs for longer than ``most_s``. "gone": the server does not know it any more.
    kills_with: str = "EXCEEDED_TIME_LIMIT"
    most_s: float = 300.0
    #: For single queries: by their number among those for positions, after how many seconds and with what they end.
    ends: dict[int, tuple[float, str]] = field(default_factory=dict)
    #: How much slower than usual everything is.
    slowness: float = 1.0
    #: Seconds in the queue.
    waits_s: float = 0.0
    #: Between two answers.
    step_s: float = 5.0
    #: One entry per query that is over: the SQL, the seconds it ran, the bytes, and how it ended.
    log: list[tuple[str, float, float, str]] = field(default_factory=list)

    BYTES_OF_AN_HOUR = 1.5e9
    BYTES_PER_S = 0.4e9
    ROWS_PER_S = 15_000

    def of(self, sql: str) -> tuple[float, float, float]:
        """Seconds until the first row, seconds in all, and bytes."""
        begin, end = map(int, re.search(r"time >= (\d+) AND time < (\d+)", sql).groups())
        hours = (end - begin) / 3600
        touched = range(begin - begin % 3600, end, 3600)
        # At night there are fewer aircraft.
        read = sum(
            self.BYTES_OF_AN_HOUR * (1.0 if 5 <= hour % 86_400 // 3600 < 21 else 0.5) for hour in touched
        )
        if self.shorter_reads_less:
            read *= hours / len(touched)
        first = 2 + read / self.BYTES_PER_S * self.slowness
        return first, first + self.rows(sql, hours) / self.ROWS_PER_S * self.slowness, read

    def rows(self, sql: str, hours: float) -> float:
        if listed := re.search(r"icao24 IN \(([^)]*)\)", sql):
            rows = (listed[1].count(",") + 1) * 3600 * hours * 0.3
        else:
            south, north = map(float, re.search(r"lat BETWEEN (\S+) AND (\S+)", sql).groups())
            west, east = map(float, re.search(r"lon BETWEEN (\S+) AND (\S+)", sql).groups())
            area = (north - south) * (east - west)
            rows = area * hours * (16_000 if area < 4 else 8_000 if area < 400 else 4_000)
        if step := re.search(r"time % (\d+) = 0", sql):
            rows /= int(step[1])
        return rows


class InventedTrino(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.con = duckdb.connect()
        self.queries: list[str] = []
        #: What the server was asked to explain. These have no faults, and nothing of them is in ``queries``.
        self.explained: list[str] = []
        #: The bytes that it expects to read, or what else stands there.
        self.guess: Any = "NaN"
        #: The error with which it refuses to explain anything. "hangs": it never answers. "lost": the connection breaks.
        self.explains_not = ""
        self.load: Load | None = None
        #: All requests: method, path without the host.
        self.asked: list[tuple[str, str]] = []
        self.headers_seen: list[dict[str, str]] = []
        self.running: dict[str, dict[str, Any]] = {}
        #: Ids of queries that the client has ended.
        self.ended: list[str] = []
        #: The most that ever ran at the same time.
        self.at_once = 0
        self.page_rows = 2000
        #: One entry is used up per request of the statement protocol. None: nothing happens. See ``_fault``.
        self.faults: list[tuple[str, Any] | None] = []
        #: The same for what ends a query: a status, or 0 for a broken connection.
        self.delete_faults: list[int] = []
        #: Called with each request that is to end a query, before it is answered.
        self.at_delete: Callable[[], None] = lambda: None
        #: So many queries begin although the answer breaks off.
        self.loses = 0
        #: Seconds between the beginning of a query and the answer to it.
        self.thinks = 0.0
        self.begun = threading.Event()
        #: What happens to a token that has run out: "" (the user signs in again), "works" or "fails" (without the user).
        self.renewal = ""
        self.stalled, self.go_on = threading.Event(), threading.Event()
        self.tokens: set[str] = set()
        self.logins: dict[str, dict[str, Any]] = {}
        #: Polls that say "not yet" after which the invented user has signed in. None: only when the address is opened.
        self.signs_in_after: int | None = 1
        self.sign_in_answer: dict[str, Any] | None = None
        self.challenge = 'Bearer x_redirect_server="{user}", x_token_server="{us}"'
        self.needs_user = False
        self.count = itertools.count(1)
        self.fill(*usual_traffic())
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()

    def fill(self, states: Iterable[dict], flights: Iterable[dict]) -> None:
        for name, rows, columns in (
            ("state_vectors_data4", states, STATES),
            ("flights_data4", flights, FLIGHTS),
        ):
            table = pa.Table.from_pylist(list(rows), pa.schema(list(columns.items())))
            self.con.register("given", table)
            self.con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM given")
            self.con.unregister("given")

    def handle_error(self, request, client_address) -> None:
        """A client that hangs up in the middle is what some tests are about."""

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def hours_asked(self) -> list[int]:
        """Of the table with the positions, as hours of the day."""
        return [begin // 3600 for begin, _ in self.pieces()]

    def pieces(self) -> list[tuple[int, int]]:
        """What was asked for of the table with the positions, in seconds of the day."""
        found = [
            re.search(r"FROM state_vectors_data4 .*time >= (\d+) AND time < (\d+)", sql)
            for sql in self.queries
        ]
        return [(int(match[1]) - DAY, int(match[2]) - DAY) for match in found if match]

    def new_token(self) -> str:
        """Like a real one: three parts, the middle one with the name of the user."""
        facts = {"preferred_username": "Invented.User", "exp": 1, "number": next(self.count)}
        parts = ({"alg": "none"}, facts, {"signature": "x" * 20})
        token = ".".join(
            base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=") for part in parts
        )
        self.tokens.add(token)
        return token


class _Handler(BaseHTTPRequestHandler):
    server: InventedTrino
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        self._answer("POST")

    def do_GET(self) -> None:
        self._answer("GET")

    def do_DELETE(self) -> None:
        self._answer("DELETE")

    def _answer(self, method: str) -> None:
        server = self.server
        body = self.rfile.read(int(self.headers["Content-Length"] or 0))
        host, _, path = self.path.removeprefix("/").partition("/")
        server.asked.append((method, path))
        server.headers_seen.append({"path": path, **dict(self.headers)})
        if host != HOST:
            return self._send(404, {})
        if path.startswith("oauth2/token/"):
            return self._login(path)
        if not path.startswith("v1/statement"):
            return self._send(404, {})
        explains = body.startswith(b"EXPLAIN") or path.split("/")[-2].startswith("plan")
        if (not explains and self._fault(method)) or (method == "DELETE" and self._delete_fault()):
            return None
        token = (self.headers["Authorization"] or "").removeprefix("Bearer ")
        if token not in server.tokens:
            return self._ask_to_sign_in()
        if server.needs_user and self.headers["X-Trino-User"] != "invented.user":
            return self._send(400, b"X-Trino-User must be set")
        if method == "POST":
            return self._begin(body.decode())
        id, number = path.split("/")[-2:]
        if id not in server.running:
            return self._send(404, b"Query not found")
        if method == "DELETE":
            server.ended.append(id)
            query = server.running.pop(id)
            if server.load:
                self._over(query, "DELETE")
            return self._send(204, b"", {"Content-Encoding": "gzip"}, 20)
        self._page(id, int(number))

    # --- Faults -----------------------------------------------------------------------------------------------------

    def _fault(self, method: str) -> bool:
        server = self.server
        fault = server.faults.pop(0) if server.faults and method != "DELETE" else None
        if fault is None:
            return False
        kind, value = fault
        if kind == "expire":  # the token has run out
            server.tokens.clear()
            return False
        if kind == "forget":  # the query is gone, as after some minutes without a question
            server.running.clear()
            return False
        if kind == "status":
            self._send(value, b"upstream trouble")
        elif kind == "headers":
            status, headers = value
            self._send(status, b"", headers)
        elif kind == "answer":  # status 200, but with whatever the test says
            if "error" in value:
                server.running.clear()
            self._send(200, value)
        elif kind == "stall":  # nothing comes until the client has gone
            server.stalled.set()
            server.go_on.wait(value)
        elif kind == "break":  # the connection ends in the middle of the answer
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b'{"id":')
            self.close_connection = True
        return True

    def _delete_fault(self) -> bool:
        self.server.at_delete()
        if not self.server.delete_faults:
            return False
        if status := self.server.delete_faults.pop(0):
            self._send(status, b"upstream trouble")
        else:
            self.close_connection = True
        return True

    # --- Sign-in ----------------------------------------------------------------------------------------------------

    def _ask_to_sign_in(self) -> None:
        login = f"login{next(self.server.count):032x}"  # as long as a real one
        self.server.logins[login] = {"polls": 0, "done": False}
        challenge = self.server.challenge
        if self.server.renewal and self.headers["Authorization"]:
            self.server.logins[login] = {"polls": 0, "done": True, "fails": self.server.renewal == "fails"}
            challenge = 'Bearer x_token_server="{us}"'
        challenge = challenge.format(
            user=f"https://{HOST}/oauth2/token/initiate/{login}", us=f"https://{HOST}/oauth2/token/{login}"
        )
        self._send(401, b"Unauthorized", {"WWW-Authenticate": challenge})

    def _login(self, path: str) -> None:
        server, login = self.server, path.split("/")[2]
        if login == "initiate":  # the browser of the user
            server.logins[path.split("/")[3]]["done"] = True
            return self._send(200, b"You can close this page")
        state = server.logins[login]
        if state.get("fails"):
            return self._send(200, {"error": "the refresh token has run out"})
        if server.sign_in_answer is not None:
            return self._send(200, server.sign_in_answer)
        if state["done"] or (server.signs_in_after is not None and state["polls"] >= server.signs_in_after):
            return self._send(200, {"token": server.new_token()})
        state["polls"] += 1
        self._send(200, {"nextUri": f"https://{HOST}/oauth2/token/{login}/{state['polls']}"})

    # --- Queries ----------------------------------------------------------------------------------------------------

    def _explain(self, sql: str) -> None:
        server = self.server
        server.explained.append(sql)
        id = f"plan{next(server.count)}"
        if server.explains_not == "lost":
            self.close_connection = True
            return None
        if server.explains_not and server.explains_not != "hangs":
            error = {"errorName": server.explains_not, "message": "not this one"}
            return self._send(200, {"id": id, "error": error, "stats": {"state": "FAILED"}})
        estimate = {"outputRowCount": "NaN", "outputSizeInBytes": server.guess}
        plan = {"inputTableColumnInfos": [{"table": {}, "estimate": estimate}], "estimate": estimate}
        columns = [{"name": "Query Plan", "type": "varchar"}]
        server.running[id] = {"columns": columns, "rows": [(json.dumps(plan),)]}
        self._send(200, {"id": id, "nextUri": self._address(id, 0), "stats": {"state": "QUEUED"}})

    def _begin(self, sql: str) -> None:
        server = self.server
        if sql.startswith("EXPLAIN"):
            return self._explain(sql)
        server.queries.append(sql)
        id = f"q{next(server.count)}"
        partition = "hour" if "state_vectors" in sql else "day"
        if not re.search(rf"\b{partition} (=|>=) \d+", sql):
            return self._send(
                200, {"id": id, "error": {"errorName": "QUERY_REJECTED", "message": "Filter required"}}
            )
        cursor = server.con.cursor()
        result = cursor.execute(sql)
        columns = [{"name": name[0], "type": "whatever"} for name in result.description]
        server.running[id] = {
            "columns": columns,
            "rows": result.fetchall(),
            "sql": sql,
            "ran": 0.0,
            "sent": 0,
        }
        if server.load and partition == "hour":
            server.running[id]["cost"] = server.load.of(sql)
            server.running[id]["waits"] = server.load.waits_s
            usual = (server.load.most_s, server.load.kills_with)
            server.running[id]["ends"] = server.load.ends.get(len(server.pieces()) - 1, usual)
        server.at_once = max(server.at_once, len(server.running))
        server.begun.set()
        if server.loses:
            server.loses -= 1
            self.close_connection = True
            return None
        real_time.sleep(server.thinks)
        # As the real one: the first answer has neither columns nor rows.
        self._send(200, {"id": id, "nextUri": self._address(id, 0), "stats": {"state": "QUEUED"}})

    def _page(self, id: str, number: int) -> None:
        """Asking for the same page again gives the same page."""
        if self.server.explains_not == "hangs" and id.startswith("plan"):
            answer = {"id": id, "nextUri": self._address(id, number + 1), "stats": {"state": "RUNNING"}}
            return self._send(200, answer)
        if self.server.load and "cost" in self.server.running[id]:
            return self._page_after_some_time(id, number)
        query, size = self.server.running[id], self.server.page_rows
        rows = [
            [_encoded(value) for value in row] for row in query["rows"][number * size : (number + 1) * size]
        ]
        share = min((number + 1) * size / max(len(query["rows"]), 1), 1)
        answer = {
            "id": id,
            "columns": query["columns"],
            "stats": {
                "state": "RUNNING",
                "progressPercentage": 100 * share,
                "physicalInputBytes": 2_000_000_000,
            },
        }
        if rows:
            answer["data"] = rows
        if (number + 1) * size < len(query["rows"]):
            answer["nextUri"] = self._address(id, number + 1)
        else:
            del self.server.running[id]
        self._send(200, answer)

    def _over(self, query: dict[str, Any], how: str) -> None:
        self.server.load.log.append((query["sql"], query["ran"], query["cost"][2], how))

    def _page_after_some_time(self, id: str, number: int) -> None:
        server, load = self.server, self.server.load
        query = server.running[id]
        first, all_of_it, read = query["cost"]
        answer = {"id": id, "nextUri": self._address(id, number + 1), "columns": query["columns"]}
        if query["waits"] > 0:
            load.clock.now += load.step_s
            query["waits"] -= load.step_s
            return self._send(200, answer | {"stats": {"state": "QUEUED"}})
        most_s, kills_with = query["ends"]
        step = min(load.step_s, max(all_of_it - query["ran"], 0), max(most_s - query["ran"], 0))
        load.clock.now += step
        query["ran"] += step
        is_done = query["ran"] >= all_of_it
        if not is_done and query["ran"] >= most_s:
            self._over(server.running.pop(id), kills_with)
            if kills_with == "gone":
                return self._send(404, b"Query not found")
            error = {"errorName": kills_with, "message": "Query was ended"}
            return self._send(200, {"id": id, "error": error, "stats": {"state": "FAILED"}})
        share = max(query["ran"] - first, 0) / max(all_of_it - first, 1e-9)
        until = len(query["rows"]) if is_done else int(len(query["rows"]) * share)
        answer["data"] = [[_encoded(value) for value in row] for row in query["rows"][query["sent"] : until]]
        query["sent"] = until
        answer["stats"] = {
            "state": "RUNNING",
            "progressPercentage": 100 * query["ran"] / all_of_it,
            "physicalInputBytes": int(read * min(query["ran"] / first, 1)),
        }
        if is_done:
            del answer["nextUri"]
            self._over(server.running.pop(id), "")
        self._send(200, answer)

    def _address(self, id: str, number: int) -> str:
        return f"https://{HOST}/v1/statement/executing/{id}/{number}"

    def _send(
        self, status: int, content: Any, headers: dict[str, str] | None = None, length: int | None = None
    ) -> None:
        data = content if isinstance(content, bytes) else json.dumps(content).encode()
        headers = dict(headers or {})
        if "gzip" in (self.headers["Accept-Encoding"] or "") and len(data) > 1000:
            data, headers["Content-Encoding"] = gzip.compress(data, 1), "gzip"
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data) if length is None else length))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_) -> None:
        pass


def _encoded(value: Any) -> Any:
    """Trino has no other way to write these numbers in JSON."""
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity"
    return value
