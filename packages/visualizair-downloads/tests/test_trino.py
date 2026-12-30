"""The protocol of Trino: sign-in, pages, and everything that can go wrong."""

from __future__ import annotations

import _thread
import base64
import json
import math
import signal
import threading
import time
import urllib.error
from types import SimpleNamespace

import pyarrow as pa
import pytest
import visualizair as vz
from invented_trino import DAY, HOST, Load, at
from visualizair import keys

from visualizair_downloads.opensky import trino as client
from visualizair_downloads.opensky.trino import Ended, MayRun, NoAccess, NoDatabase, ScanLimit, Trino

SCHEMA = pa.schema([("icao24", pa.string()), ("time", pa.int64()), ("velocity", pa.float64())])
SQL = (
    f"SELECT time, velocity, icao24 FROM state_vectors_data4 WHERE hour = {at('09:00')} ORDER BY icao24, time"
)
# From 9 to 10, one per second: INV1 until 9:20 and what is repeated of it, INV2 from 9:50, INV5 until 9:40, INV6 from
# 9:41, and INV3.
ROWS = 1201 + 299 + 600 + 2401 + 1140 + 3600


class Context:
    """What the engine gives to a source, as far as it matters here."""

    def __init__(self) -> None:
        self.signs: list[tuple[str | None, str]] = []
        self.hidden: list[str] = []

    def sign_in(self, url: str | None, text: str = "") -> None:
        self.signs.append((url, text))

    def hide(self, secret: str) -> None:
        self.hidden.append(secret)


@pytest.fixture
def ctx() -> Context:
    return Context()


@pytest.fixture
def said() -> list[str]:
    return []


@pytest.fixture
def run(trino, ctx, said):
    """The table that a query gives."""

    def ask(sql: str = SQL, schema: pa.Schema = SCHEMA, **more) -> pa.Table:
        return Trino(ctx, said.append).run(
            sql, schema, lambda batches: pa.Table.from_batches(batches, schema), **more
        )

    return ask


def test_all_pages_after_the_sign_in(trino, ctx, run):
    steps = []
    table = run(tell=steps.append)
    assert table.schema == SCHEMA  # by name, whatever the order in the answer is
    assert table.num_rows == ROWS == trino.con.sql(SQL).to_arrow_table().num_rows
    assert table.to_pydict() == trino.con.sql(SQL).to_arrow_table().select(SCHEMA.names).to_pydict()
    assert len(trino.queries) == 1  # the one without a token was refused before it was a query
    # The user was sent to the address, and the request was taken back.
    (url, text), end = ctx.signs
    assert url.startswith(f"https://{HOST}/oauth2/token/initiate/")
    assert "sign in" in text
    assert end == (None, "")
    assert ctx.hidden == list(trino.tokens)
    assert (steps[0].waiting, steps[-1].waiting) == (True, False)
    assert (steps[-1].rows, steps[-1].bytes, steps[-1].fraction) == (ROWS, 2_000_000_000, 1.0)
    assert not trino.running
    assert trino.ended == []


def test_what_is_sent(trino, run):
    run()
    statements = [seen for seen in trino.headers_seen if seen["path"].startswith("v1/")]
    logins = [seen for seen in trino.headers_seen if seen["path"].startswith("oauth2/")]
    assert statements
    assert logins
    for seen in statements:
        assert seen["X-Trino-Source"] == "visualizair"
        assert (seen["X-Trino-Catalog"], seen["X-Trino-Schema"]) == ("minio", "osky")
        assert seen["User-Agent"].startswith("visualizair/")
        assert "X-Trino-User" not in seen  # nobody has asked for it
    assert not any("Authorization" in seen for seen in logins)
    assert "Authorization" not in statements[0]


def test_one_sign_in_for_several_queries(trino, ctx, run):
    run()
    run()
    assert len(ctx.signs) == 2  # there and away again, once
    assert trino.at_once == 1


def test_token_runs_out_in_the_middle(trino, ctx, run):
    run()
    trino.faults = [None, None, ("expire", None)]
    assert run().num_rows == ROWS
    assert len(trino.queries) == 2  # the query itself went on
    assert [url is None for url, _ in ctx.signs] == [False, True, False, True]
    assert len(set(ctx.hidden)) == 2


def test_query_that_was_forgotten_is_not_sent_again(trino, run):
    """Whoever wants to go on has to ask for less."""
    run()
    trino.faults = [None, None, ("forget", None)]
    with pytest.raises(Ended, match="because OpenSky did not know it any more") as caught:
        run()
    assert caught.value.rows == 2000  # one page had arrived
    assert not caught.value.continues
    assert len(trino.queries) == 2


@pytest.mark.parametrize("status", [404, 410])
def test_page_is_asked_for_once_more_before_the_query_counts_as_lost(trino, run, status):
    """Something between us and the database can say that as well, and the query would still run."""
    run()
    trino.faults = [None, None, ("status", status)]
    assert run().num_rows == ROWS
    assert len(trino.queries) == 2


def test_lost_query_is_ended(trino, run):
    """It may run although the server says that it does not know it."""
    run()
    trino.faults = [None, None, ("status", 404), ("status", 404)]
    with pytest.raises(Ended):
        run()
    assert len(trino.queries) == 2
    assert len(trino.ended) == 1
    assert not trino.running


def test_lost_query_that_cannot_be_ended(trino, run):
    run()
    trino.faults = [None, None, ("status", 404), ("status", 404)]
    trino.delete_faults = [503] * 9
    with pytest.raises(
        vz.DownloadError,
        match="did not know it any more. The query could not be ended. It may still run there.*/ui/",
    ) as caught:
        run()
    assert not isinstance(caught.value, Ended)  # so nobody sends another one
    assert len(trino.queries) == 2


@pytest.mark.parametrize("fault", [("status", 502), ("status", 503), ("status", 504), ("break", 0)])
def test_short_troubles(trino, run, said, fault):
    trino.faults = [fault, None, None, fault, None, fault, fault]
    assert run().num_rows == ROWS
    assert len(trino.queries) == 1
    assert "OpenSky does not answer, trying again" in said


def test_query_whose_answer_was_lost_is_not_sent_again(trino, run):
    """It can run although nobody knows its address."""
    run()
    trino.loses = 9
    with pytest.raises(vz.DownloadError, match="no answer to it arrived.* may still run there.*/ui/"):
        run()
    assert len(trino.queries) == 2


@pytest.mark.parametrize(("status", "times"), [(502, 1), (504, 1), (503, 3)])
def test_query_that_something_before_the_server_refuses(trino, run, status, times):
    """503 says that it was not taken. The others leave that open, so there is one more try."""
    run()
    trino.faults = [("status", status)] * times
    assert run().num_rows == ROWS
    trino.asked.clear()
    trino.faults = [("status", status)] * 9
    with pytest.raises(
        vz.DownloadError, match="cannot be reached" if status == 503 else "may still run there"
    ):
        run()
    assert len(trino.asked) == times + 1


def test_query_that_never_left_is_sent_again(trino, run, monkeypatch):
    run()
    send, broken = Trino._send, [ConnectionRefusedError(), TimeoutError()]

    def refuse(self, method, *rest):
        if method == "POST" and broken:
            raise urllib.error.URLError(broken.pop())
        return send(self, method, *rest)

    monkeypatch.setattr(Trino, "_send", refuse)
    assert run().num_rows == ROWS
    assert len(trino.queries) == 2


def test_long_trouble(trino, run):
    run()
    trino.faults = [None, None, *[("status", 503)] * 9]
    with pytest.raises(vz.DownloadError, match=r"cannot be reached \(answer 503\). Try again later."):
        run()
    assert len(trino.ended) == 1


def test_asks_for_a_pause(trino, run, said, monkeypatch):
    waits = []
    monkeypatch.setattr(client.time, "sleep", waits.append)
    clock = iter(range(10_000))
    monkeypatch.setattr(client.time, "monotonic", lambda: next(clock))
    run()
    trino.faults = [None, ("headers", (429, {"Retry-After": "30"}))]
    waits.clear()
    assert run().num_rows == ROWS
    assert len(waits) >= 25
    assert "OpenSky asks for a pause" in said
    trino.faults = [("headers", (429, {"Retry-After": "7200"}))]
    with pytest.raises(vz.DownloadError, match=r"no more queries .* again after \d\d:\d\d on 20"):
        run()


def failed(name: str, message: str = "", kind: str = "USER_ERROR") -> tuple[str, dict]:
    error = {"errorName": name, "message": message, "errorType": kind, "errorCode": 1}
    return "answer", {"id": "q", "error": error}


def test_no_place_for_the_query(trino, run, said):
    run()
    trino.faults = [failed("QUERY_QUEUE_FULL"), None, failed("QUERY_QUEUE_FULL")]
    assert run().num_rows == ROWS
    assert said.count("OpenSky is busy with other queries, trying again") >= 2
    trino.faults = [failed("QUERY_QUEUE_FULL")] * 9
    with pytest.raises(vz.DownloadError, match="two at a time"):
        run()
    assert len(trino.faults) == 5  # four tries


@pytest.mark.parametrize(
    ("name", "message", "text"),
    [
        ("INTERNAL_ERROR", "bad\x1b[31m\nthing", r"\(INTERNAL_ERROR\). It says: bad \[31m thing"),
        ("SYNTAX_ERROR", "", "It says: nothing"),
    ],
)
def test_query_fails_with_status_200(trino, run, name, message, text):
    run()
    trino.faults = [None, None, failed(name, message)]
    with pytest.raises(vz.DownloadError, match=text):
        run()
    assert len(trino.queries) == 2  # not repeated


@pytest.mark.parametrize(
    "fault",
    [
        failed("EXCEEDED_SCAN_LIMIT", "whatever"),
        failed("ADMINISTRATIVELY_KILLED", "Exceeded scan limit of 100GB"),
    ],
)
def test_too_much_to_read_is_never_repeated(trino, run, fault):
    run()
    trino.faults = [None, fault]
    with pytest.raises(ScanLimit, match="more than the 100 GB"):
        run()
    assert len(trino.queries) == 2


@pytest.mark.parametrize(
    ("name", "text", "by_limit"),
    [
        ("EXCEEDED_TIME_LIMIT", "longer than it may", True),
        ("EXCEEDED_CPU_LIMIT", "more computing time", True),
        ("EXCEEDED_GLOBAL_MEMORY_LIMIT", "more memory", True),
        ("EXCEEDED_LOCAL_MEMORY_LIMIT", "more memory", True),
        ("CLUSTER_OUT_OF_MEMORY", "more memory", True),
        ("USER_CANCELED", "ended there, by the people who run it or by you", False),
        ("ADMINISTRATIVELY_KILLED", "ended there, by the people who run it or by you", False),
        ("ADMINISTRATIVELY_PREEMPTED", "make room for other queries", False),
        ("ABANDONED_QUERY", "nobody waited for it", False),
    ],
)
def test_query_that_was_ended_is_never_repeated(trino, run, name, text, by_limit):
    run()
    trino.faults = [None, None, failed(name, "limit")]
    with pytest.raises(Ended, match=text) as caught:
        run()
    assert caught.value.by_limit is by_limit
    assert not caught.value.continues
    assert len(trino.queries) == 2


@pytest.mark.parametrize("fault", [("status", 403), failed("PERMISSION_DENIED", "Access Denied")])
def test_no_access_yet(trino, ctx, run, fault):
    run()
    trino.faults = [fault]
    with pytest.raises(NoAccess, match="https://opensky-network.org/my-opensky/request-data"):
        run()
    run()  # with another account perhaps
    assert len(ctx.signs) == 4


def test_token_that_is_not_accepted(trino, ctx, run, monkeypatch):
    monkeypatch.setattr(trino, "new_token", lambda: "refused")
    with pytest.raises(NoAccess):
        run()
    assert len(ctx.signs) == 2  # the user is not sent there again and again


def test_server_that_wants_the_name(trino, run):
    trino.needs_user = True
    assert run().num_rows == ROWS
    assert {seen.get("X-Trino-User") for seen in trino.headers_seen[-3:]} == {"invented.user"}


@pytest.mark.parametrize("token", ["", "a", "a.b.c", "a.!!.c", "a.W10.c"])
def test_name_from_a_strange_token(token):
    assert client._user_of(token) == ""


def test_name_with_something_else_in_it():
    part = base64.urlsafe_b64encode(json.dumps({"preferred_username": "a\r\nX: y"}).encode()).decode()
    assert client._user_of(f"a.{part}.c") == ""


# --- Time -------------------------------------------------------------------------------------------------------------


@pytest.fixture
def load(trino, monkeypatch):
    """Queries that take time, on a clock of their own."""
    trino.load = Load(most_s=math.inf)
    trino.load.of = lambda sql: (100.0, 300.0, 10**9)
    monkeypatch.setattr(client, "time", trino.load.clock)
    return trino.load


TIMED = f"{SQL.split(' ORDER')[0]} AND time >= {at('09:00')} AND time < {at('10:00')}"


def test_query_that_takes_too_long_is_ended_by_us(trino, run, load):
    steps = []
    with pytest.raises(Ended, match="ran for 4 minutes, after which visualizAIR ends it itself") as caught:
        run(TIMED, tell=steps.append)
    assert len(trino.ended) == 1
    assert not trino.running
    ((_, ran, _, how),) = load.log
    assert how == "DELETE"
    assert ran == pytest.approx(240, abs=5)
    assert 0 < caught.value.rows < ROWS
    assert [step.seconds for step in steps][:3] == pytest.approx([0, 5, 10], abs=0.5)


def test_no_smaller_query_if_the_long_one_may_still_run(trino, run, load):
    trino.delete_faults = [503] * 99
    with pytest.raises(vz.DownloadError, match="4 minutes.* could not be ended. It may still run") as caught:
        run(TIMED)
    assert not isinstance(caught.value, Ended)


def test_wait_for_the_turn_and_for_the_user_is_no_time_of_the_query(trino, run, load, monkeypatch):
    load.of = lambda sql: (100.0, 200.0, 10**9)
    load.waits_s = 600
    trino.signs_in_after = 300
    monkeypatch.setattr(client, "ASK_AGAIN_S", 1.0)
    trino.faults = [None] * 130 + [("expire", None)]  # in the middle
    steps = []
    assert run(TIMED, tell=steps.append).num_rows == ROWS
    assert len(trino.logins) == 2
    assert load.clock.now > 1000 + 600 + 200 + 2 * 300
    assert steps[100].waiting
    assert steps[100].seconds == 0
    assert steps[-1].seconds == pytest.approx(200, abs=5)


def test_silent_server_cannot_make_it_longer(trino, run, monkeypatch):
    """The time also passes while no answer comes."""
    run()
    trino.faults = [None, None, ("stall", 60)]
    began = time.monotonic()
    with pytest.raises(Ended, match="ran for 1 seconds"):
        run(limit=1.0)
    assert time.monotonic() - began < 5
    assert len(trino.ended) == 1


# --- What the server expects ------------------------------------------------------------------------------------------


def test_guess(trino, ctx, run):
    run()
    trino.guess = 7.5e9
    ask = Trino(ctx, lambda text: None)
    assert ask.guess(SQL) == 7.5e9
    assert trino.explained == [f"EXPLAIN (TYPE IO, FORMAT JSON) {SQL}"]
    for nothing in ("NaN", None, "much", {}, [1]):
        trino.guess = nothing
        assert ask.guess(SQL) == 0
    trino.explains_not = "SYNTAX_ERROR"
    assert ask.guess(SQL) == 0
    assert len(trino.queries) == 1


def test_guess_that_is_refused_says_nothing_about_the_account(trino, ctx, run):
    """The query itself can work all the same, and the user stays signed in."""
    trino.explains_not = "PERMISSION_DENIED"
    assert Trino(ctx, lambda text: None).guess(SQL) == 0
    assert run().num_rows == ROWS
    assert len(ctx.signs) == 2  # there and away again, once


def test_guess_without_access(trino, ctx):
    trino.new_token()
    trino.challenge = "Basic"
    with pytest.raises(NoAccess):
        Trino(ctx, lambda text: None).guess(SQL)


def test_guess_that_takes_too_long(trino, ctx, monkeypatch):
    monkeypatch.setattr(client, "QUICK_S", 0.3)
    trino.explains_not = "hangs"
    assert Trino(ctx, lambda text: None).guess(SQL) == 0
    assert not trino.running


@pytest.mark.parametrize(("fault", "text"), [("hangs", "could not be ended"), ("lost", "no answer to it")])
def test_guess_that_may_still_run(trino, ctx, monkeypatch, fault, text):
    """The next query would be the second one at a time."""
    monkeypatch.setattr(client, "QUICK_S", 0.3)
    trino.explains_not, trino.delete_faults = fault, [500] * 9
    with pytest.raises(MayRun, match=f"{text}.* may still run there") as caught:
        Trino(ctx, lambda text: None).guess(SQL)
    assert str(caught.value).count("may still run there") == 1


def test_guess_if_nobody_signs_in(trino, ctx, monkeypatch):
    """The user is not asked for another ten minutes."""
    monkeypatch.setattr(client, "SIGN_IN_S", 0.1)
    trino.signs_in_after = None
    with pytest.raises(NoDatabase, match="Nobody has signed in"):
        Trino(ctx, lambda text: None).guess(SQL)


# --- A new token without the user -----------------------------------------------------------------------------------


@pytest.mark.parametrize("before", [0, 2])
def test_token_is_renewed_without_the_user(trino, ctx, run, before):
    """The server names only the address for the program, before a query or in the middle of it."""
    run()
    trino.renewal = "works"
    trino.faults = [*[None] * before, ("expire", None)]
    assert run().num_rows == ROWS
    assert len(trino.queries) == 2
    assert len(ctx.signs) == 2  # only at the first query
    assert len(ctx.hidden) == 2
    logins = [seen for seen in trino.headers_seen if seen["path"].startswith("oauth2/")]
    assert not any("Authorization" in seen for seen in logins)


def test_renewal_fails_and_the_user_signs_in(trino, ctx, run):
    run()
    trino.renewal = "fails"
    trino.faults = [("expire", None)]
    assert run().num_rows == ROWS
    assert len(trino.queries) == 2
    assert [url is None for url, _ in ctx.signs] == [False, True, False, True]


def test_renewed_token_that_is_not_accepted(trino, ctx, run, monkeypatch):
    run()
    monkeypatch.setattr(trino, "new_token", lambda: "refused")
    trino.renewal = "works"
    trino.faults = [("expire", None)]
    with pytest.raises(NoAccess):
        run()
    assert len(ctx.signs) == 4
    assert len(trino.asked) < 40


def test_renewal_only_at_opensky(trino, ctx, run):
    run()
    trino.faults = [
        ("headers", (401, {"WWW-Authenticate": 'Bearer x_token_server="https://evil.example/t"'}))
    ]
    with pytest.raises(vz.DownloadError, match="evil.example, which is not followed"):
        run()


# --- Sign-in ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "https://evil.example/login",
        "http://trino.opensky-network.org/login",
        "https://trino.opensky-network.org:8443/login",
        "https://trino.opensky-network.org@evil.example/login",
        "javascript:alert(1)",
    ],
)
def test_addresses_of_others_are_refused(trino, ctx, run, bad):
    ours = f"https://{HOST}/oauth2/token/x"
    for user, us in ((bad, ours), (ours, bad)):
        trino.challenge = f'Bearer x_redirect_server="{user}", x_token_server="{us}"'
        with pytest.raises(vz.DownloadError, match="not followed"):
            run()
    assert ctx.signs == []
    assert not trino.tokens


def test_login_server_of_opensky_is_allowed(trino, ctx, run):
    trino.challenge = 'Basic realm="x", Bearer x_token_server="{us}", x_redirect_server="https://auth.opensky-network.org/x"'
    run()
    assert ctx.signs[0][0] == "https://auth.opensky-network.org/x"


@pytest.mark.parametrize(
    "challenge",
    [
        'bearer X_Token_Server="{us}", X_Redirect_Server="{user}"',
        'Bearer x_redirect_server = "{user}" , x_token_server= "{us}"',
    ],
)
def test_other_ways_to_write_the_challenge(trino, ctx, run, challenge):
    trino.challenge = challenge
    assert run().num_rows == ROWS
    assert ctx.signs[0][0].startswith(f"https://{HOST}/oauth2/token/initiate/")


def test_answer_with_empty_fields_means_not_yet(trino, ctx, said, run):
    trino.sign_in_answer = {"token": None, "nextUri": f"https://{HOST}/oauth2/token/later", "error": None}
    login = trino.logins.setdefault("later", {"polls": 5, "done": True})
    asked = []

    def say(text: str) -> None:
        asked.append(text)
        if asked.count("Waiting for your sign-in") == 2:
            trino.sign_in_answer = None

    table = Trino(ctx, say).run(SQL, SCHEMA, lambda batches: pa.Table.from_batches(batches, SCHEMA))
    assert table.num_rows == ROWS
    assert login["done"]


def test_nobody_signs_in(trino, ctx, run, said, monkeypatch):
    monkeypatch.setattr(client, "SIGN_IN_S", 0.2)
    trino.signs_in_after = None
    with pytest.raises(vz.DownloadError, match="Nobody has signed in"):
        run()
    assert ctx.signs[-1] == (None, "")
    assert "Waiting for your sign-in" in said


@pytest.mark.parametrize(
    "answer", [{"error": "denied by <somebody>"}, {}, {"token": 5}, {"token": "a\r\nb"}, {"nextUri": 5}]
)
def test_sign_in_fails(trino, ctx, run, answer):
    trino.sign_in_answer = answer
    with pytest.raises(vz.DownloadError, match="sign-in at OpenSky did not work") as caught:
        run()
    assert "somebody" not in str(caught.value)
    assert ctx.signs[-1] == (None, "")


def test_waits_elsewhere_only_at_opensky(trino, run):
    trino.sign_in_answer = {"nextUri": "https://evil.example/token"}
    with pytest.raises(vz.DownloadError, match="evil.example, which is not followed"):
        run()


# --- Answers that make no sense, and the end ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        {"nextUri": "https://evil.example/v1/statement/1"},
        {"nextUri": f"https://{HOST}/oauth2/token/x"},
        {"nextUri": 5},
        {"error": "text"},
        {"columns": [{"name": "icao24"}], "data": [["3c0001", 1]]},
        {"columns": [{"name": "icao24"}], "data": [["3c0001"]]},
        {"columns": 7, "data": [[1]]},
        {"data": [[1]]},
        {"data": 7, "columns": []},
        [],
    ],
)
def test_no_sense(trino, run, answer):
    run()
    trino.faults = [("answer", answer)]
    with pytest.raises(vz.DownloadError):
        run()
    assert all(seen["path"].startswith(("v1/", "oauth2/")) for seen in trino.headers_seen)


def test_values_of_all_kinds(trino, run):
    run()
    names = ["time", "icao24", "velocity"]
    good = [at("09:00"), "3c0001", 7.5]
    rows = [
        good,
        [None, None, None],
        [str(DAY), "x", "NaN"],
        [float(DAY), 5, "-Infinity"],
        ["text", ["a"], "12.5"],
        [2**70, "\ud800a", True],
        [{"a": 1}, "\u00e4", 10**400],
    ]
    trino.faults = [("answer", {"columns": [{"name": name} for name in names], "data": rows})]
    table = run()
    assert table.column("time").to_pylist() == [at("09:00"), None, DAY, DAY, None, None, None]
    assert table.column("icao24").to_pylist() == ["3c0001", None, "x", None, None, "a", "\u00e4"]
    assert table.column("velocity").to_pylist() == [7.5, None, None, None, 12.5, None, None]


def test_statistics_that_are_none(trino, run):
    run()
    steps = []
    stats = {"progressPercentage": "much", "physicalInputBytes": -5, "state": []}
    for value in (stats, None, 5):
        trino.faults = [("answer", {"stats": value})]
        run(tell=steps.append)
    assert {(step.fraction, step.bytes) for step in steps} == {(0.0, 0)}


@pytest.mark.parametrize("error", [KeyboardInterrupt, vz.DownloadError("disk"), RuntimeError])
def test_abandoned_query_is_ended(trino, ctx, run, error):
    run()

    def work(batches):
        next(batches)
        raise error

    with pytest.raises(error if isinstance(error, type) else type(error)):
        Trino(ctx, lambda text: None).run(SQL, SCHEMA, work)
    assert len(trino.ended) == 1
    assert not trino.running


@pytest.mark.parametrize("faults", [[503], [0], [429, 502, 504], [0, 503, 0]])
def test_query_is_ended_in_spite_of_trouble(trino, ctx, run, faults):
    run()
    trino.delete_faults = list(faults)
    with pytest.raises(KeyboardInterrupt):
        Trino(ctx, lambda text: None).run(SQL, SCHEMA, stop_at_the_first)
    assert len(trino.ended) == 1
    assert not trino.running
    assert sum(method == "DELETE" for method, _ in trino.asked) == len(faults) + 1


def stop_at_the_first(batches):
    next(batches)
    raise KeyboardInterrupt


def test_end_of_a_query_is_not_tried_for_long(trino, ctx, run):
    run()
    trino.delete_faults = [503] * 99

    def work(batches):
        next(batches)
        raise vz.DownloadError("The disk is full.")

    began = time.monotonic()
    with pytest.raises(
        vz.DownloadError, match="The disk is full. The query could not be ended. It may still"
    ):
        Trino(ctx, lambda text: None).run(SQL, SCHEMA, work)
    assert time.monotonic() - began < client.END_S + 1
    assert 3 <= sum(method == "DELETE" for method, _ in trino.asked) <= 6


class Impatient:
    """A user with real Ctrl+C, which can interrupt every line of code. Only during ``stops``, not in the test around it."""

    def __init__(self) -> None:
        self._waits = False
        self.fingers: list[threading.Thread] = []

    def heard(self, *_) -> None:
        if self._waits:
            raise KeyboardInterrupt

    def press(self, times: int = 1) -> None:
        def press() -> None:
            for _ in range(times):
                _thread.interrupt_main()
                time.sleep(0.03)

        self.fingers.append(threading.Thread(target=press))
        self.fingers[-1].start()

    def press_when(self, event: threading.Event, times: int = 1) -> None:
        event.clear()
        self.fingers.append(threading.Thread(target=lambda: event.wait(5) and self.press(times)))
        self.fingers[-1].start()

    def stops(self, work) -> None:
        with pytest.raises(KeyboardInterrupt):
            self._waits = True
            try:
                work()
                time.sleep(1)
            finally:
                self._waits = False


@pytest.fixture
def user():
    user = Impatient()
    before = signal.signal(signal.SIGINT, user.heard)
    yield user
    for finger in user.fingers:  # those that press later are added meanwhile
        finger.join()
    signal.signal(signal.SIGINT, before)


@pytest.mark.parametrize("thinks", [0.3, 3.5])
@pytest.mark.parametrize("times", [1, 5])
def test_cancel_before_the_address_of_the_query_is_known(trino, run, user, capsys, thinks, times):
    run()
    trino.thinks = thinks
    user.press_when(trino.begun, times)
    user.stops(run)
    assert len(trino.queries) == 2
    assert len(trino.ended) == 1
    assert not trino.running
    assert "could not be ended" not in capsys.readouterr().err


def test_cancel_and_the_address_never_comes(trino, run, user, capsys, monkeypatch):
    """Nobody can end the query then, so the user has to know."""
    run()
    monkeypatch.setattr(client, "ANSWER_S", 0.2)
    trino.thinks = 1.5
    user.press_when(trino.begun)
    user.stops(run)
    assert capsys.readouterr().err.count("could not be ended. It may still run there") == 1


def test_cancel_after_an_answer_that_says_nothing(trino, run, capsys, monkeypatch):
    """What stands before the server has answered, so the server itself may have the query."""
    run()
    monkeypatch.setattr(client, "PAUSES_S", (60.0,))
    trino.faults = [("status", 502)]

    def say(text: str) -> None:
        if "trying again" in text:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        Trino(Context(), say).run(SQL, SCHEMA, list)
    assert "It may still run there" in capsys.readouterr().err


def test_cancel_before_the_query_is_sent(trino, run, capsys, monkeypatch):
    run()

    def interrupted(aside):
        raise KeyboardInterrupt

    monkeypatch.setattr(client._Aside, "answer", interrupted)
    began = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        run()
    assert time.monotonic() - began < 2
    assert len(trino.queries) == 1
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("why", ["lost", "error", "cancel"])
@pytest.mark.parametrize("times", [1, 20])
def test_cancel_while_the_query_is_ended(trino, ctx, run, user, capsys, why, times):
    """The first try to end it fails, and in this moment the user cancels, perhaps not for the first time."""
    run()
    trino.delete_faults = [503]

    def at_delete() -> None:
        trino.at_delete = lambda: None
        user.press(times)

    trino.at_delete = at_delete

    def work(batches):
        next(batches)
        if why == "lost":
            trino.faults = [("status", 404), ("status", 404)]
            next(batches)
        raise vz.DownloadError("The disk is full.") if why == "error" else KeyboardInterrupt

    user.stops(lambda: Trino(ctx, lambda text: None).run(SQL, SCHEMA, work))
    assert len(trino.queries) == 2
    assert len(trino.ended) == 1
    assert not trino.running
    assert capsys.readouterr().err == ""


def test_user_is_told_if_a_cancelled_query_cannot_be_ended(trino, ctx, run, capsys):
    run()
    trino.delete_faults = [503] * 99
    with pytest.raises(KeyboardInterrupt):
        Trino(ctx, lambda text: None).run(SQL, SCHEMA, stop_at_the_first)
    said = capsys.readouterr().err
    assert said.count("The query at OpenSky could not be ended. It may still run there") == 1
    assert f"https://{HOST}/ui/" in said


def test_cancel_at_the_first_step_of_the_end(trino, ctx, run, monkeypatch):
    """No line of code is safe from Ctrl+C, so there is a second end behind the first."""
    run()
    leave, calls = client._Query.__exit__, []

    def interrupted(query, *error):
        calls.append(error)
        if len(calls) == 1:
            raise KeyboardInterrupt
        leave(query, *error)

    monkeypatch.setattr(client._Query, "__exit__", interrupted)
    with pytest.raises(KeyboardInterrupt):
        Trino(ctx, lambda text: None).run(SQL, SCHEMA, stop_at_the_first)
    assert len(trino.ended) == 1
    assert not trino.running


def test_query_is_ended_without_another_thread(trino, ctx, run, monkeypatch):
    """The system may have no more of them."""
    run()

    class NoThread:
        def __init__(self, **_) -> None:
            pass

        def start(self) -> None:
            raise RuntimeError("can't start new thread")

    # Not in the module itself, because the invented server needs threads.
    monkeypatch.setattr(client, "threading", SimpleNamespace(Lock=threading.Lock, Thread=NoThread))
    with pytest.raises(KeyboardInterrupt):
        Trino(ctx, lambda text: None).run(SQL, SCHEMA, stop_at_the_first)
    assert len(trino.ended) == 1


def test_server_of_visualizair_waits_long_enough():
    """It ends the process of a cancelled download after 15 seconds."""
    assert client.ANSWER_S + client.END_S + 1 < 15


def test_cancel_while_it_waits(trino, ctx, monkeypatch):
    """The text during a pause is also the place where a cancel arrives."""
    monkeypatch.setattr(client, "BUSY_PAUSES_S", (60.0,))
    trino.signs_in_after = 0
    trino.faults = [None, failed("QUERY_QUEUE_FULL")]
    said = []

    def say(text: str) -> None:
        said.append(text)
        if len(said) == 3:
            raise KeyboardInterrupt

    began = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        Trino(ctx, say).run(SQL, SCHEMA, list)
    assert time.monotonic() - began < 10


def test_token_is_in_no_text(trino, run):
    run()
    (token,) = trino.tokens
    keys.hide(token)
    trino.faults = [failed("INTERNAL_ERROR", f"your token {token}")]
    with pytest.raises(vz.DownloadError) as caught:
        run()
    assert token not in keys.mask(str(caught.value))
