"""Questions to OpenSky's live interface: the sign-in with the user's API client, credits, patience, and distrust.

    opensky = Rest(ctx, say)
    opensky.get("/states/all", {"time": 1767100000}, read)     # read(answer) takes the JSON apart

One question after the other and at most one per second. Written after
https://openskynetwork.github.io/opensky-api/rest.html, not after a client of somebody else.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import time
from collections.abc import Callable, Mapping
from typing import Any, TypeVar
from urllib.parse import urlencode

import visualizair as vz

from ..transport import Answer, NotThere, Refused, Transport, no_sense, no_sense_text
from .about import API_HOST, CLIENT_ENDING, CLIENT_ID, CLIENT_SECRET, LOGIN_HOST, NAME, RestSource

T = TypeVar("T")

_API = f"https://{API_HOST}/api"
_TOKEN = f"https://{LOGIN_HOST}/auth/realms/opensky-network/protocol/openid-connect/token"
#: From the beginning of one question to that of the next.
PACE_S = 1.0
#: So long a download waits for new credits. If it takes longer, the user has to know.
LONGEST_WAIT_S = 60.0
#: How often in a row it does so.
_WAITS = 5
#: How often a question is asked whose answer has broken off.
_TRIES = 5
#: A token holds for 30 minutes, says the documentation. It is replaced so much earlier.
_EARLY_S = 60.0
_USUAL_LIFE_S = 1800.0
_MAX_TOKEN = 16_384
#: So many questions in a row without a usable answer mean that the next ones will fare no better.
_STUMBLES = 3
_REMAINING = "X-Rate-Limit-Remaining"
_RETRY = "X-Rate-Limit-Retry-After-Seconds"


class QuotaUsedUp(vz.DownloadError):
    """No credits are left, and new ones are not near."""


class Stumble(vz.DownloadError):
    """This question got no usable answer. Others may."""


class Rest:
    """``say`` is called with a sentence whenever there is something to wait for. It is also where the user can cancel."""

    def __init__(self, ctx: vz.DownloadContext, say: Callable[[str], None]):
        self._ctx, self._say = ctx, say
        self._opensky = Transport(NAME, RestSource.hosts, _explain)
        #: Only here in the memory, and only for this download.
        self._token, self._token_ends = "", 0.0
        self._next = 0.0
        self._stumbles = 0
        #: What is left, for the kind of question that was asked last. None: the server has not said it.
        self.credits: int | None = None

    def try_get(
        self, path: str, parameters: Mapping[str, Any], read: Callable[[Any], T], nothing: T | None = None
    ) -> T | None:
        """The same as ``get``, but None if this one question cannot be answered. Several in a row are an error."""
        try:
            found = self.get(path, parameters, read, nothing)
        except Stumble:
            self._stumbles += 1
            if self._stumbles >= _STUMBLES:
                raise
            return None
        self._stumbles = 0
        return found

    def get(
        self, path: str, parameters: Mapping[str, Any], read: Callable[[Any], T], nothing: T | None = None
    ) -> T:
        """``read(answer)``. ``nothing``: what the answer 404 stands for. Without it, 404 is an error."""
        url, renewed, waits = f"{_API}{path}?{urlencode(parameters)}", False, 0
        while True:
            token = self._bearer()
            self._keep_pace()
            try:
                answer = self._whole(url, {"Authorization": f"Bearer {token}"})
            except Refused as error:
                refused = error
            else:
                left = _amount(answer.headers.get(_REMAINING))
                self.credits = None if left is None else int(left)
                return _taken_apart(answer, read)
            if isinstance(refused, NotThere) and nothing is not None:
                return nothing
            if refused.status == 401 and not renewed:
                self._token, renewed = "", True
            elif refused.status == 429:
                pause = _amount(refused.headers.get(_RETRY))
                if pause is None or pause > LONGEST_WAIT_S or waits == _WAITS:
                    raise QuotaUsedUp(_quota_text(pause))
                waits += 1
                self._wait(max(pause, 1.0))
            elif refused.status == 400 or refused.status >= 500:
                raise Stumble(str(refused))
            else:
                raise refused

    def _whole(
        self, url: str, headers: Mapping[str, str] | None = None, data: Mapping[str, str] | None = None
    ) -> Answer:
        """Python says nothing if a connection ends before the answer does, so the length is compared here."""
        for _ in range(_TRIES):
            answer = self._opensky.request(url, headers, data=data, again=True)
            length = answer.headers.get("Content-Length") or ""
            if not length.isdecimal() or len(answer.body) >= int(length):
                return answer
            self._say(f"The connection to {NAME} broke, trying again")
            self._keep_pace()
        raise vz.DownloadError(f"The connection to {NAME} breaks again and again. Is this computer online?")

    # --- Time -------------------------------------------------------------------------------------------------------

    def _keep_pace(self) -> None:
        if (pause := self._next - time.monotonic()) > 0:
            time.sleep(pause)
        self._next = time.monotonic() + PACE_S

    def _wait(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self._say(f"{NAME} asks for a pause, {math.ceil(left)} s left")
            time.sleep(min(left, 1.0))

    # --- Sign-in ----------------------------------------------------------------------------------------------------

    def _bearer(self) -> str:
        if self._token and time.monotonic() < self._token_ends:
            return self._token
        client = self._ctx.key(CLIENT_ID)
        form = {
            "grant_type": "client_credentials",
            "client_id": client,
            "client_secret": self._ctx.key(CLIENT_SECRET),
        }
        self._say(f"Signing in at {NAME}")
        try:
            answer = self._whole(_TOKEN, data=form)
        except Refused as error:
            refused = error
        else:
            self._token, life = _taken_apart(answer, _token_in)
            self._ctx.hide(self._token)
            self._token_ends = time.monotonic() + max(life - _EARLY_S, life / 2)
            return self._token
        if refused.status not in (400, 401, 403):
            raise refused
        raise vz.DownloadError(_wrong_client_text(client))


def _token_in(answer: Any) -> tuple[str, float]:
    token, life = answer["access_token"], number(answer.get("expires_in"), 1, 86_400)
    # It becomes a line of the request, where nothing else must get in.
    if not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]+", token) or len(token) > _MAX_TOKEN:
        raise ValueError("no token")
    return token, life or _USUAL_LIFE_S


def _taken_apart(answer: Answer, read: Callable[[Any], T]) -> T:
    try:
        with no_sense(NAME):
            return read(answer.json())
    except vz.DownloadError:  # the answer was no JSON, or something else than expected
        pass
    raise Stumble(no_sense_text(NAME))


# --- Texts ------------------------------------------------------------------------------------------------------------


def _explain(status: int, headers: Mapping[str, str]) -> str | None:
    if status == 400:
        return (
            f"{NAME} does not accept the question (answer 400). It gives out only a limited past, so check that date and time of"
            " this computer are right."
        )
    if status == 401:
        return f"{NAME} has signed you in and still refuses the download (answer 401). Try again later."
    if status == 403:
        return (
            f"{NAME} refuses the download (answer 403). Perhaps your account may not do this, or {NAME} blocks the network of"
            " this computer, as it does with some providers of rented servers."
        )
    if status == 404:
        return f"{NAME} does not know what was asked (answer 404). Perhaps a newer version of visualizair-downloads does."
    if status >= 500:
        return f"{NAME} has trouble at the moment (answer {status}). Try again in some minutes."
    return None


def _wrong_client_text(client: str) -> str:
    text = f"{NAME} does not accept your API client."
    if not client.endswith(CLIENT_ENDING):
        text += f" A client ID ends in {CLIENT_ENDING}, and yours does not. The name of your account does not work here."
    return (
        f"{text} Check the client ID and the client secret, or make a new API client at {RestSource.keys_url}. Then save both"
        " again, in the page or with: visualizair keys set opensky-area"
    )


def _quota_text(pause: float | None) -> str:
    text = f"Your credits at {NAME} for this kind of data are used up."
    if pause is None or pause > 366 * 86_400:
        return f"{text} {NAME} does not say when there are new ones, but usually it is within a day."
    then = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=pause + 59)
    return f"{text} There are new ones from {then:%Y-%m-%d %H:%M} UTC on."


# --- Values that a server has sent --------------------------------------------------------------------------------------


def _amount(header: str | None) -> float | None:
    """A header with a number that is not negative."""
    try:
        value = float(header or "")
    except ValueError:
        return None
    return value if math.isfinite(value) and value >= 0 else None


def number(value: Any, low: float = -math.inf, high: float = math.inf) -> float | None:
    """The number if it is one and lies between the limits."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if low <= value <= high and abs(value) < 1e15 else None


def text(value: Any, pattern: str) -> str | None:
    """Without the spaces around it, if it has the form that such a text has."""
    value = value.strip() if isinstance(value, str) else ""
    return value if re.fullmatch(pattern, value, re.ASCII) else None


def address(value: Any) -> str | None:
    return text(value.lower() if isinstance(value, str) else None, "[0-9a-f]{6}")


def callsign(value: Any) -> str | None:
    return text(value, "[A-Za-z0-9 _-]{1,8}")
