"""Questions to OpenSky: sign-in, credits, patience, and answers that cannot be trusted."""

from __future__ import annotations

import time

import pytest
import visualizair as vz
from invented_opensky import CLIENT, SECRET
from visualizair import keys

from visualizair_downloads.opensky import rest
from visualizair_downloads.opensky.about import CLIENT_ID, CLIENT_SECRET, RestSource
from visualizair_downloads.opensky.rest import QuotaUsedUp, Rest, Stumble
from visualizair_downloads.transport import USER_AGENT, Refused

MANY = {"X-Rate-Limit-Retry-After-Seconds": "36000"}


@pytest.fixture
def said():
    return []


@pytest.fixture
def client(opensky, tmp_path, said) -> Rest:
    return Rest(vz.DownloadContext(tmp_path, variables=[CLIENT_ID, CLIENT_SECRET]), said.append)


def ask(client: Rest, **more):
    asked = {"time": int(time.time()) - 600, "lamin": 53, "lomin": 9, "lamax": 54, "lomax": 10}
    return client.get("/states/all", asked | more, lambda answer: answer["time"])


def test_one_token_for_many_questions(opensky, client):
    for _ in range(3):
        ask(client)
    assert len(opensky.all_tokens) == 1
    assert client.credits == 3997
    assert opensky.agents == {USER_AGENT}


def test_token_is_renewed_before_it_ends(opensky, client, monkeypatch):
    ask(client)
    now = time.monotonic()
    monkeypatch.setattr(rest.time, "monotonic", lambda: now + 1800 - 90)
    ask(client)
    assert len(opensky.all_tokens) == 1
    monkeypatch.setattr(rest.time, "monotonic", lambda: now + 1800 - 30)
    ask(client)
    assert len(opensky.all_tokens) == 2
    assert opensky.questions("/states/all") and len(opensky.asked) == 3  # no question was refused


@pytest.mark.parametrize("life", [None, "soon", -5, True, 1e300, 10])
def test_strange_life_of_a_token(opensky, client, life):
    opensky.expires_in = life
    ask(client)
    ask(client)
    assert len(opensky.asked) == 2


def test_token_that_ran_out_is_replaced_once(opensky, client):
    opensky.token_good_for = 2
    for _ in range(4):
        ask(client)
    assert len(opensky.all_tokens) == 2
    opensky.token_good_for = 0
    with pytest.raises(Refused, match=r"still refuses the download \(answer 401\)"):
        ask(client)
    assert len(opensky.all_tokens) == 3 + 0  # one more, not one after the other


@pytest.mark.parametrize("status", [400, 401])
def test_wrong_key(opensky, client, status):
    opensky.login_faults = [("status", status)]
    with pytest.raises(vz.DownloadError, match="does not accept your API client") as caught:
        ask(client)
    text = str(caught.value)
    assert "my-opensky/account" in text and "visualizair keys set opensky-area" in text
    assert "ends in" not in text
    assert opensky.asked == []


def test_name_of_the_account_instead_of_a_client(opensky, client, monkeypatch):
    monkeypatch.setenv(CLIENT_ID, "somebody")
    with pytest.raises(vz.DownloadError, match="ends in -api-client, and yours does not") as caught:
        ask(client)
    assert "somebody" not in str(caught.value)


@pytest.mark.parametrize(
    "answer",
    [
        b"<html>",
        [],
        {},
        {"access_token": None},
        {"access_token": ""},
        {"access_token": 5},
        {"access_token": "a\r\nX-Evil: 1"},
        {"access_token": "a b"},
        {"access_token": "x" * 20_000},
    ],
)
def test_sign_in_without_sense(opensky, client, answer):
    opensky.login_faults = [("answer", answer)]
    with pytest.raises(vz.DownloadError, match="makes no sense"):
        ask(client)
    assert opensky.asked == []


def test_trouble_at_the_sign_in(opensky, client):
    opensky.login_faults = [("status", 503), ("status", 502)]
    ask(client)
    opensky.tokens.clear()
    opensky.login_faults = [("status", 503)] * 9
    with pytest.raises(vz.DownloadError, match=r"has trouble at the moment \(answer 503\)"):
        ask(client)


def test_pause_that_the_server_wants(opensky, client, said):
    opensky.faults = [("headers", (429, {"X-Rate-Limit-Retry-After-Seconds": "1"}))]
    began = time.monotonic()
    ask(client)
    assert time.monotonic() - began >= 1
    assert "OpenSky asks for a pause, 1 s left" in said


def test_does_not_wait_forever(opensky, client, monkeypatch):
    waited = []
    monkeypatch.setattr(client, "_wait", waited.append)
    opensky.faults = [("headers", (429, {"X-Rate-Limit-Retry-After-Seconds": "0"}))] * 20
    with pytest.raises(QuotaUsedUp):
        ask(client)
    assert waited == [1.0] * 5


@pytest.mark.parametrize("seconds", ["61", "36000", "86400.5"])
def test_quota(opensky, client, seconds):
    opensky.faults = [("headers", (429, {"X-Rate-Limit-Retry-After-Seconds": seconds}))]
    with pytest.raises(QuotaUsedUp, match=r"There are new ones from \d{4}-\d\d-\d\d \d\d:\d\d UTC on\."):
        ask(client)
    assert len(opensky.asked) == 1


@pytest.mark.parametrize("seconds", [None, "", "soon", "-1", "nan", "inf", "1e300"])
def test_quota_without_a_time(opensky, client, seconds):
    headers = {} if seconds is None else {"X-Rate-Limit-Retry-After-Seconds": seconds}
    opensky.faults = [("headers", (429, headers))]
    with pytest.raises(QuotaUsedUp, match="does not say when"):
        ask(client)


def test_refused(opensky, client):
    opensky.faults = [("status", 403)]
    with pytest.raises(Refused, match="providers of rented servers"):
        ask(client)
    with pytest.raises(Refused, match="newer version"):
        client.get("/elsewhere", {"a": 1}, lambda answer: answer)
    assert len(opensky.asked) == 2


def test_404_can_stand_for_nothing(opensky, client):
    found = client.get("/flights/arrival", {"airport": "EGLL", "begin": 0, "end": 60}, len, nothing=0)
    assert found == 0


def test_broken_and_busy_are_tried_again(opensky, client):
    opensky.faults = [("status", 503), ("break", None)]
    ask(client)
    assert len(opensky.asked) == 3
    opensky.faults = [("break", None)] * 9
    with pytest.raises(vz.DownloadError, match="breaks again and again|cannot be reached"):
        ask(client)


def test_a_question_without_a_usable_answer(opensky, client):
    asked = {"time": 0}
    opensky.faults = [("answer", b"[1, 2"), ("answer", {"no": 1}), None, *[("answer", None)] * 3]
    good = {"time": int(time.time()) - 600, "lamin": 53, "lomin": 9, "lamax": 54, "lomax": 10}
    found = [
        client.try_get("/states/all", g, lambda a: a["time"]) for g in (asked, asked, good, asked, asked)
    ]
    assert [value is None for value in found] == [True, True, False, True, True]
    with pytest.raises(Stumble, match="makes no sense"):  # the third in a row
        client.try_get("/states/all", asked, lambda answer: answer["time"])


def test_pace(opensky, client, monkeypatch):
    monkeypatch.setattr(rest, "PACE_S", 0.1)
    for _ in range(4):
        ask(client)
    steps = [b - a for a, b in zip(opensky.moments, opensky.moments[1:], strict=False)]
    assert min(steps) > 0.08
    assert opensky.most_at_once == 1


def test_cancel_during_a_pause(opensky, tmp_path):
    def say(text: str) -> None:
        if "pause" in text:
            raise KeyboardInterrupt

    client = Rest(vz.DownloadContext(tmp_path, variables=[CLIENT_ID, CLIENT_SECRET]), say)
    opensky.faults = [("headers", (429, {"X-Rate-Limit-Retry-After-Seconds": "59"}))]
    with pytest.raises(KeyboardInterrupt):
        ask(client)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500])
def test_nothing_private_in_errors(opensky, client, said, status):
    """Not even before the mask of the engine: these texts never had it in them."""
    opensky.faults = [("echo", status)] * 9
    with pytest.raises(vz.DownloadError) as caught:
        ask(client)
    private = [CLIENT, SECRET, "Bearer", "lamin", *opensky.all_tokens]
    assert opensky.all_tokens
    texts = [str(caught.value), repr(caught.value), *said]
    assert not [text for text in texts for secret in private if secret in text]


def test_token_is_hidden_from_then_on(opensky, client):
    ask(client)
    assert keys.mask(f"x {opensky.all_tokens[0]} y") == "x *** y"


def test_keys_from_the_file_of_opensky():
    text = '{"clientId": "a-api-client", "clientSecret": "b"}'
    assert RestSource().keys_from_file(text) == {CLIENT_ID: "a-api-client", CLIENT_SECRET: "b"}
    assert [key.variable for key in RestSource.keys if not key.secret] == [CLIENT_ID]


@pytest.mark.parametrize("value", [None, True, "5", float("nan"), float("inf"), 10**400, -1, [5]])
def test_no_number(value):
    assert rest.number(value, 0, 360) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("DLH4AB  ", "DLH4AB"),
        ("        ", None),
        (None, None),
        (5, None),
        ("TOOLONG99", None),
        ("A\nB", None),
    ],
)
def test_callsign(value, expected):
    assert rest.callsign(value) == expected
