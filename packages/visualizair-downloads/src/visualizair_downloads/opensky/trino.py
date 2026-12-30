"""Queries to OpenSky's historical database, which is a Trino server, with the sign-in in the browser of the user.

    trino = Trino(ctx, say)
    trino.run("SELECT ...", schema, work, tell)     # work(batches) gets the rows piece by piece

Written after https://trino.io/docs/current/develop/client-protocol.html and, for the sign-in, after what the clients of
Trino call external authentication: the server refuses the first request and names an address for the user and one for the
program, which asks there until the user is done. No password comes near this program.

A query costs OpenSky much, and accounts with too many heavy ones are suspended. So there is one at a time, and one that
nobody waits for any more is ended at the server. So is one that takes too long. Whoever gets ``Ended`` must not send the same
one again, but can ask for less. If nobody can know whether a query still runs there, no other one is sent: that is
``MayRun``, and the user has to look.
"""

from __future__ import annotations

import base64
import datetime as dt
import email.utils
import http.client
import json
import math
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass
from email.message import Message
from functools import partial
from typing import Any, Generic, TypeVar
from urllib.parse import urlsplit

import pyarrow as pa
import visualizair as vz
from visualizair.secure import certificate_problem, https_handler

from ..transport import _BROKEN, USER_AGENT, Transport, _mirrored, _reason, no_sense
from .about import ACCESS, NAME

T = TypeVar("T")
#: Status, headers and content.
_Answer = tuple[int, Message, bytes]

HOST = "trino.opensky-network.org"
#: Where the user signs in.
LOGIN_HOST = "auth.opensky-network.org"

_STATEMENT = f"https://{HOST}/v1/statement"
_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Encoding": "gzip",
    "X-Trino-Source": "visualizair",
    "X-Trino-Catalog": "minio",
    "X-Trino-Schema": "osky",
}
#: Without any byte for so long, the connection counts as broken. The server answers after a second, also without rows.
SILENCE_S = 60.0
#: Before a broken connection or an answer such as 503 is tried again. The first ones are what the protocol asks for.
PAUSES_S = (0.1, 0.5, 2.0, 5.0, 15.0, 30.0)
#: Before a query is sent again that OpenSky had no place for: it takes two at a time from one account, and two that wait.
BUSY_PAUSES_S = (10.0, 20.0, 40.0, 60.0, 60.0, 60.0)
#: The user may have to look for the password. The server itself gives up after 15 minutes.
SIGN_IN_S = 600.0
#: Between two questions whether the user is done, for a server that answers at once.
ASK_AGAIN_S = 1.0
#: The user is not kept waiting for longer than this without being asked, if the server wants a pause.
MAX_PAUSE_S = 120.0
#: Before the server is asked once more for a page that it does not know. The answer can come from something between.
ONCE_MORE_S = 2.0
#: A query that runs for longer is ended here, without the time in which it waits for its turn. OpenSky ends it after 5 minutes.
LIMIT_S = 240.0
#: The same for a question that reads nothing.
QUICK_S = 30.0
#: A user who cancels waits for the end of the query. If it has just been sent, its address has to come first, and then there
#: are some tries to end it. The server of visualizAIR ends the process 15 seconds after a cancel, so both together are less.
ANSWER_S = 8.0
END_S = 4.0
END_PAUSES_S = (0.1, 0.3, 0.6, 1.0)
#: For a new token without the user.
RENEW_S = 60.0
#: Of one answer in the memory, unpacked.
_MAX_ANSWER = 256 << 20
_MAX_TOKEN = 65_536

#: Lives as long as the process, so that the next download does not ask again. It is never written anywhere.
_tokens: dict[str, str] = {}


class NoDatabase(vz.DownloadError):
    """The database cannot be asked at all, so another query would fail in the same way."""


class NoAccess(NoDatabase):
    """The account may not use the database."""


class MayRun(vz.DownloadError):
    """Nobody knows whether a query of ours still runs. No other one may be sent before the user has looked."""


class Ended(vz.DownloadError):
    """The query was over before it had an answer, because it was too heavy or somebody has ended it. It does not run any
    more. The same one would cost as much again, so nobody may be led to repeat it."""

    def __init__(self, why: str, rows: int = 0, seconds: float = 0.0, *, by_limit: bool = False):
        super().__init__(f"{NAME} has not answered the query, because {why}.", continues=False)
        #: Half a sentence for messages: "it took longer than ...".
        self.why = why
        #: That had arrived until then.
        self.rows = rows
        #: That it had run, without the wait for its turn.
        self.seconds = seconds
        #: A limit for time, memory or reading says that it was too much. Otherwise somebody has ended it, or it got lost, and
        #: nobody knows whether that has to do with the query.
        self.by_limit = by_limit


class ScanLimit(Ended):
    """It would have to read more than one query may."""


class _Denied(vz.DownloadError):
    """The server knows the account and refuses the statement."""


class _Busy(Exception):
    """There is no place for the query at the moment."""


class _Lost(Exception):
    """The server does not know the query any more, for example because the sign-in took too long."""


class _TooLong(Exception):
    """The time that we give to a query is over."""


@dataclass(frozen=True)
class Stats:
    """How far a query is."""

    #: 0 to 1, a guess of the server.
    fraction: float
    #: What the server has read for it so far.
    bytes: int
    #: That have arrived here.
    rows: int
    waiting: bool
    #: Since its turn has come.
    seconds: float


class Trino:
    """``say`` is called with a sentence as long as nothing happens. It is also where the user can cancel."""

    def __init__(self, ctx: vz.DownloadContext, say: Callable[[str], None]):
        self._ctx, self._say = ctx, say
        self._hosts = Transport(NAME, (HOST, LOGIN_HOST))
        # Only for the certificates: the statement protocol has no redirects, so none is followed.
        self._opener = urllib.request.build_opener(https_handler(), _NotFollowed)
        self._user = ""
        self._just_signed_in = self._just_renewed = False
        #: Seconds in which we have waited for the user, which is no time of a query.
        self.aside = 0.0
        #: The request that has sent a query, as long as nobody has read its answer.
        self.posting: _Aside[_Answer] | None = None

    def run(
        self,
        sql: str,
        schema: pa.Schema,
        work: Callable[[Iterator[pa.RecordBatch]], T],
        tell: Callable[[Stats], None] = lambda stats: None,
        limit: float | None = None,
    ) -> T:
        """What ``work`` makes of the rows. They are never in the memory all at once.

        ``work`` is called again from the beginning if there was no place for the query. ``schema`` names the columns that
        are needed. After ``limit`` seconds the query is ended (``LIMIT_S``). ``Ended`` says that this query is of no use.
        """
        try:
            return self._run(sql, schema, work, tell, limit)
        except _Denied:
            raise self.no_access() from None

    def _run(
        self,
        sql: str,
        schema: pa.Schema,
        work: Callable[[Iterator[pa.RecordBatch]], T],
        tell: Callable[[Stats], None] = lambda stats: None,
        limit: float | None = None,
    ) -> T:
        pauses = iter(BUSY_PAUSES_S)
        while True:
            # Twice, because a cancel can come in the moment in which the first __exit__ begins. The second does the rest.
            with _Query(self, sql, tell, limit or LIMIT_S) as query, query:
                try:
                    return work(query.batches(schema))
                except _Lost:
                    ended = Ended(f"{NAME} did not know it any more", query.rows, query.ran())
                except _TooLong:
                    ended = Ended(
                        f"it ran for {_duration(limit or LIMIT_S)}, after which visualizAIR ends it itself",
                        query.rows,
                        query.ran(),
                        by_limit=True,
                    )
                except Ended as error:
                    ended = error
                except _Busy:
                    query.forget()
                    if (pause := next(pauses, -1.0)) < 0:
                        raise NoDatabase(
                            f"{NAME} has no place for another query of your account, which may run two at a time. If you have"
                            f" others running, wait for them or end them at https://{HOST}/ui/. Then start the download"
                            " again."
                        ) from None
                    ended = None
                if ended:
                    if query.end():
                        raise ended from None
                    # Not one more, not even a smaller one. The end of ``with`` says why.
                    raise MayRun(str(ended)) from None
            self.wait(pause, f"{NAME} is busy with other queries, trying again")

    def guess(self, sql: str) -> float:
        """The bytes that the server expects to read for a query, 0 if it does not say. This reads nothing.

        It is only good to know, so nothing that the server refuses here matters. Whether the account has access shows the query
        itself. But if the question may still run, no query must follow.
        """
        schema = pa.schema([("query plan", pa.string())])
        try:
            table = self._run(
                f"EXPLAIN (TYPE IO, FORMAT JSON) {sql}",
                schema,
                lambda batches: pa.Table.from_batches(batches, schema),
                limit=QUICK_S,
            )
            tables = json.loads(table.column(0)[0].as_py())["inputTableColumnInfos"]
            return sum(_float(one["estimate"]["outputSizeInBytes"]) or 0.0 for one in tables)
        except (NoDatabase, MayRun):
            raise
        except (vz.DownloadError, ValueError, TypeError, LookupError, AttributeError, RecursionError):
            return 0.0

    def now(self) -> float:
        """A clock that stands still while the user signs in."""
        return time.monotonic() - self.aside

    # --- One request ------------------------------------------------------------------------------------------------

    def exchange(
        self, method: str, url: str, body: bytes | None = None, seconds: float = math.inf
    ) -> dict[str, Any]:
        """The JSON answer to a request of the statement protocol, after all that is needed to get one. ``_TooLong`` if there
        is none within ``seconds``, for which the user is not waited for."""
        pauses, waits, doubts, asked_again = iter(PAUSES_S), 0, 0, False
        began = self.now()
        while True:
            left = seconds - (self.now() - began)
            if left <= 0:
                raise _TooLong
            # Without a token the server refuses a query before it is one.
            begins = method == "POST" and HOST in _tokens
            send = partial(
                self._send, method, url, body, self._private_headers(), min(SILENCE_S, max(left, 1.0))
            )
            try:
                if begins:
                    self.posting = _Aside(send)
                    status, headers, content = self.posting.answer()
                else:
                    status, headers, content = send()
            except _BROKEN as error:
                # A URLError means that the request has not left this computer as a whole. After that the query can run.
                if begins and not isinstance(error, urllib.error.URLError):
                    raise MayRun(_doubt(_reason(error))) from None
                self._pause_or_give_up(error, pauses)
                continue
            if status == 200:
                self._just_signed_in = self._just_renewed = False
                return _json(content)
            if status in (502, 503, 504):
                # What stands before the server says that, so the server itself can have the query. The protocol asks to
                # try again even so, but not for more than one query too many.
                doubts += begins and status != 503
                if doubts > 1:
                    raise MayRun(_doubt(f"answer {status}"))
                self._pause_or_give_up(status, pauses)
            elif status == 429 and waits < len(PAUSES_S):
                waits += 1
                self.wait(self._asked_pause(headers), f"{NAME} asks for a pause")
            elif status in (400, 401, 403) and self._names_user(content):
                continue
            elif status == 401 and (addresses := _sign_in_addresses(headers)):
                for_user, for_us = addresses
                if for_user and not self._just_signed_in:
                    _tokens.pop(HOST, None)
                    self._sign_in(for_user, for_us)
                elif not for_user and _tokens.pop(HOST, None):
                    self._renew(for_us)
                else:
                    raise self.no_access()
            elif status in (401, 403):
                raise self.no_access()
            elif status in (404, 410) and method == "GET":
                if asked_again:
                    raise _Lost
                asked_again = True
                self.wait(ONCE_MORE_S, f"{NAME} does not know the query, asking once more")
            else:
                raise vz.DownloadError(f"{NAME} refuses the query (answer {status}). Try again later.")

    def _send(
        self,
        method: str,
        url: str,
        body: bytes | None,
        headers: Mapping[str, str],
        seconds: float | None = None,
    ) -> _Answer:
        self._hosts.check(url)
        headers = dict(headers) | ({"Content-Type": "text/plain; charset=utf-8"} if body else {})
        request = urllib.request.Request(_mirrored(url), body, headers, method=method)
        try:
            answer = self._opener.open(request, timeout=seconds or SILENCE_S)
        except urllib.error.HTTPError as error:
            answer = error
        with answer:
            # An answer 204 has no content, whatever length it states.
            return answer.status, answer.headers, b"" if answer.status == 204 else _content(answer)

    def _private_headers(self) -> dict[str, str]:
        """Only for the database itself. The addresses of the sign-in never see them."""
        headers = dict(_HEADERS)
        if token := _tokens.get(HOST):
            headers["Authorization"] = f"Bearer {token}"
        if self._user:
            headers["X-Trino-User"] = self._user
        return headers

    def _names_user(self, content: bytes) -> bool:
        """The token says who the user is, so the name is only sent to a server that asks for it. True: ask again."""
        if self._user or b"x-trino-user" not in content[:10_000].lower():
            return False
        self._user = _user_of(_tokens.get(HOST, ""))
        return bool(self._user)

    def _pause_or_give_up(self, problem: int | Exception, pauses: Iterator[float]) -> None:
        certificate = certificate_problem(problem, NAME) if isinstance(problem, Exception) else None
        if certificate or (pause := next(pauses, None)) is None:
            what = f"answer {problem}" if isinstance(problem, int) else _reason(problem)
            raise NoDatabase(
                certificate
                or f"The historical database of {NAME} cannot be reached ({what}). Try again later."
            )
        self.wait(pause, f"{NAME} does not answer, trying again")

    def _asked_pause(self, headers: Message) -> float:
        """What stands in ``Retry-After``: seconds or a moment."""
        text, pause = (headers["Retry-After"] or "").strip(), 10.0
        if text.isdecimal():
            pause = float(text[:9])
        elif text:
            with suppress(ValueError, TypeError, OverflowError):
                pause = email.utils.parsedate_to_datetime(text).timestamp() - time.time()
        if pause > MAX_PAUSE_S:
            again = dt.datetime.now().astimezone() + dt.timedelta(seconds=min(pause, 86_400 * 30))
            raise NoDatabase(
                f"{NAME} takes no more queries of your account at the moment. Start the download again after"
                f" {again:%H:%M on %Y-%m-%d}."
            )
        return max(pause, 1.0)

    def no_access(self) -> NoAccess:
        """Without the token, so that the user can sign in with another account the next time."""
        _tokens.pop(HOST, None)
        return NoAccess(
            f"{NAME} does not let this account use its historical database. Researchers of universities, public bodies and"
            f" aviation authorities can apply for access at {ACCESS}. If you have been given access, sign in with that"
            " account."
        )

    def wait(self, seconds: float, text: str) -> None:
        end = time.monotonic() + seconds
        self._say(text)
        while (left := end - time.monotonic()) > 0:
            time.sleep(min(left, 0.5))
            self._say(text)

    # --- Sign-in ----------------------------------------------------------------------------------------------------

    def _sign_in(self, for_user: str, for_us: str) -> None:
        """Sends the user to ``for_user`` and asks at ``for_us`` until there is a token."""
        for url in (for_user, for_us):  # before the user is sent anywhere
            self._hosts.check(url)
        self._ctx.sign_in(
            for_user,
            f"{NAME} asks you to sign in with your account. The download goes on by itself after that.",
        )
        began = time.monotonic()
        try:
            signed_in = self._get_token(for_us, SIGN_IN_S, "Waiting for your sign-in")
        finally:
            self._ctx.sign_in(None)
            self.aside += time.monotonic() - began
        if not signed_in:
            raise NoDatabase(
                f"Nobody has signed in at {NAME} within {SIGN_IN_S / 60:.0f} minutes. Start the download again when you"
                " are ready."
            )
        self._just_signed_in = True
        self._say(f"You are signed in. Waiting for {NAME}")

    def _renew(self, for_us: str) -> None:
        """The server renews a token that has run out by itself, if it has kept what is needed for it, and names only the
        address where the new one is. If that fails, the next request goes without one, so that the user is asked again."""
        self._hosts.check(for_us)
        if self._just_renewed:
            return
        self._just_renewed = True
        with suppress(vz.DownloadError):
            self._get_token(for_us, RENEW_S, f"Renewing the sign-in at {NAME}")

    def _get_token(self, url: str, seconds: float, text: str) -> bool:
        """Asks at ``url`` until there is a token. False: the time is over."""
        deadline, token = time.monotonic() + seconds, None
        while token is None:
            if time.monotonic() > deadline:
                return False
            began = time.monotonic()
            token, url = self._ask_for_token(url)
            if token is None:
                self.wait(max(ASK_AGAIN_S - (time.monotonic() - began), 0), text)
        self._ctx.hide(token)
        _tokens[HOST] = token
        return True

    def _ask_for_token(self, url: str) -> tuple[str | None, str]:
        """The token if the user is done, and the address to ask the next time."""
        try:
            status, _, content = self._send("GET", url, None, {"User-Agent": USER_AGENT})
        except _BROKEN as error:
            if problem := certificate_problem(error, NAME):
                raise NoDatabase(problem) from None
            return None, url
        if status == 429 or status >= 500:
            return None, url
        answer = _json(content) if status == 200 else {}
        token, further = answer.get("token"), answer.get("nextUri")
        if isinstance(token, str) and 0 < len(token) <= _MAX_TOKEN and re.fullmatch("[!-~]+", token):
            return token, url
        if isinstance(further, str) and answer.get("error") is None:
            self._hosts.check(further)
            return None, further
        raise NoDatabase(
            f"The sign-in at {NAME} did not work. Start the download again and sign in anew. If it fails every time, your"
            f" account may have no access to the historical database yet: {ACCESS}"
        )


class _Aside(Generic[T]):
    """Work in a thread of its own. A cancel interrupts whoever waits for it, but never the work.

    The waiting is a loop with short pauses, because a cancel can leave the locks of ``threading.Event`` closed.
    """

    def __init__(self, work: Callable[[], T]):
        self.result: T | None = None
        self.error: BaseException | None = None
        self.over = False
        self._work = work
        self._begun = threading.Lock()

    def _run(self) -> None:
        if not self._begun.acquire(blocking=False):
            return
        try:
            self.result = self._work()
        except BaseException as error:
            self.error = error
        self.over = True

    def _start(self) -> None:
        """Again if a cancel came while the first thread was made. Only one of them does the work."""
        if self._begun.locked():
            return
        try:
            threading.Thread(target=self._run, daemon=True).start()
        except RuntimeError:  # the system has no more threads, so it happens here
            self._run()

    def withdraw(self) -> bool:
        """True: it had not begun, and now it never will."""
        return self._begun.acquire(blocking=False)

    def answer(self) -> T:
        """What the work gives or raises. A cancel comes through at once."""
        self._start()
        while not self.over:
            time.sleep(0.01)
        if self.error:
            raise self.error
        return self.result  # type: ignore[return-value]

    def outlast(self, seconds: float) -> None:
        """Waits until it is over, for ``seconds`` at most. Every cancel meanwhile is held back until then."""
        cancel, deadline = None, time.monotonic() + seconds
        while not self.over and time.monotonic() < deadline:
            try:
                self._start()
                time.sleep(0.01)
            except BaseException as raised:
                cancel = cancel or raised
        if cancel:
            raise cancel


#: For errors after which a query of ours can still be there.
_MAY_RUN = (
    f"It may still run there, and a second one would count against your account. Look at https://{HOST}/ui/ and end it if it"
    " does, before you start the download again."
)


def _doubt(what: str) -> str:
    return f"A query was sent to {NAME}, but no answer to it arrived ({what}). {_MAY_RUN}"


class _Query:
    """One query, which is over at the end of ``with`` in any case. If that cannot be known, the user is told."""

    def __init__(self, trino: Trino, sql: str, tell: Callable[[Stats], None], limit: float):
        self._trino, self._sql, self._tell, self._limit = trino, sql, tell, limit
        #: That have arrived.
        self.rows = 0
        #: Seconds since its turn has come, until the last answer.
        self._ran = 0.0
        self._answered = trino.now()
        self._waiting = True
        #: Where the rest is. None: there is none, and nothing to end.
        self._next: str | None = None
        self._ending: _Aside[bool] | None = None
        self._told = False
        trino.posting = None

    def __enter__(self) -> _Query:
        return self

    def __exit__(self, kind: object, error: BaseException | None, trace: object) -> None:
        if self._told:
            return
        cancel = None
        try:
            self.end()
        except BaseException as raised:
            cancel = raised
        if self._ending and not self._ending.result:
            self._told = True
            if isinstance(error, vz.DownloadError) and not cancel:
                if _MAY_RUN not in str(error):
                    text = f"{error} The query could not be ended. {_MAY_RUN}"
                    raise MayRun(text, error.field, continues=error.continues) from None
            else:  # a cancel shows no message
                print(f"\nThe query at {NAME} could not be ended. {_MAY_RUN}", file=sys.stderr, flush=True)
        if cancel:
            raise cancel

    def end(self) -> bool:
        """Without this the server would work on for some minutes before it notices that nobody is there.

        False: nobody knows whether it still does. No cancel shortens this, and it is raised only afterwards.
        """
        if self._next is None and self._trino.posting is None:
            return True
        if self._ending is None:
            self._ending = _Aside(self._delete)
        self._ending.outlast(ANSWER_S + END_S + 1)
        return bool(self._ending.result)

    def _delete(self) -> bool:
        address = self._next
        if address is None:
            is_known, address = self._begun()
            if address is None:
                return is_known
        deadline = time.monotonic() + END_S
        for pause in (0.0, *END_PAUSES_S):
            time.sleep(pause)
            if (left := deadline - time.monotonic()) <= 0:
                break
            try:
                headers = self._trino._private_headers()
                status, _, _ = self._trino._send("DELETE", address, None, headers, min(left, 2.0))
            except _BROKEN:
                continue
            except vz.DownloadError:
                break
            if 200 <= status < 300 or status in (404, 410):
                return True
            if status not in (429, 502, 503, 504):
                break
        return False

    def _begun(self) -> tuple[bool, str | None]:
        """What became of a query whose answer nobody has read: whether that is known, and its address if it runs."""
        posting = self._trino.posting
        if posting is None or posting.withdraw():
            return True, None
        deadline = time.monotonic() + ANSWER_S
        while not posting.over and time.monotonic() < deadline:
            time.sleep(0.01)
        if isinstance(posting.error, urllib.error.URLError):
            return True, None  # it has not left this computer
        if posting.result is None:
            return False, None
        status, _, content = posting.result
        if status != 200:
            return status not in (502, 504), None  # see ``exchange``
        try:
            if (address := _json(content).get("nextUri")) is not None:
                self._check(address)
            return True, address
        except (vz.DownloadError, ValueError, TypeError, AttributeError):
            return False, None

    def ran(self) -> float:
        """Seconds since its turn has come."""
        return self._ran + (0.0 if self._waiting else self._trino.now() - self._answered)

    def forget(self) -> None:
        """The server has not taken it."""
        self._next = self._trino.posting = None

    def batches(self, schema: pa.Schema) -> Iterator[pa.RecordBatch]:
        columns: list[str] = []
        self._answered = self._trino.now()
        answer = self._trino.exchange("POST", _STATEMENT, self._sql.encode())
        while True:
            began = time.monotonic()
            batch = None
            with no_sense(NAME):
                further = answer.get("nextUri")
                if further is not None:
                    self._check(further)
                self._next, self._trino.posting = further, None
                if error := answer.get("error"):
                    raise self._problem(error)
                if answer.get("columns"):
                    columns = [str(column["name"]).lower() for column in answer["columns"]]
                if data := answer.get("data"):
                    batch = _batch(data, columns, schema)
                    self.rows += batch.num_rows
                self._waiting = _is_waiting(answer.get("stats"))
                # The time before this answer counts if it runs now.
                self._ran, self._answered = self.ran(), self._trino.now()
                stats = _stats(answer.get("stats"), self.rows, self._waiting, self._ran)
            self._tell(stats)
            if batch is not None:
                yield batch
            if further is None:
                return
            # What is done with a batch counts as well, because it makes the server wait.
            left = math.inf if self._waiting else self._limit - self.ran()
            answer = self._trino.exchange("GET", further, seconds=left)
            if batch is None and (left := 0.1 - (time.monotonic() - began)) > 0:
                time.sleep(left)  # a server that does not wait itself is not asked without a pause

    def _check(self, address: Any) -> None:
        """The token goes there, so it must be the database itself."""
        self._trino._hosts.check(address)
        parts = urlsplit(address)
        if parts.hostname != HOST or not parts.path.startswith("/v1/statement/"):
            raise ValueError

    def _problem(self, error: Mapping[str, Any]) -> Exception:
        """A query fails with the status 200 and this in the answer."""
        name, text = str(error.get("errorName") or "unknown"), str(error.get("message") or "")
        if name in ("QUERY_QUEUE_FULL", "SERVER_STARTING_UP"):
            return _Busy()
        if name == "EXCEEDED_SCAN_LIMIT" or "scan limit" in text.lower():
            why = "it would read more than the 100 GB that one query may read"
            return ScanLimit(why, self.rows, self.ran(), by_limit=True)
        if name == "PERMISSION_DENIED":
            return _Denied(f"{NAME} refuses the query.")
        if name in _ENDED:
            return Ended(_ENDED[name], self.rows, self.ran(), by_limit=name in _LIMITS)
        said = " ".join("".join(c if c.isprintable() else " " for c in text[:300]).split())
        return vz.DownloadError(
            f"{NAME} could not answer the query ({name[:60]}). It says: {said or 'nothing'}"
        )


_MEMORY = "it needed more memory than there was for it"
_SOMEBODY = f"it was ended there, by the people who run it or by you on the page https://{HOST}/ui/"
#: What to say of a query that OpenSky has ended, by the name of the error.
_ENDED = {
    "EXCEEDED_TIME_LIMIT": "it took longer than it may there",
    "EXCEEDED_CPU_LIMIT": "it needed more computing time than it may",
    "EXCEEDED_GLOBAL_MEMORY_LIMIT": _MEMORY,
    "EXCEEDED_LOCAL_MEMORY_LIMIT": _MEMORY,
    "CLUSTER_OUT_OF_MEMORY": _MEMORY,
    "USER_CANCELED": _SOMEBODY,
    "ADMINISTRATIVELY_KILLED": _SOMEBODY,
    "ADMINISTRATIVELY_PREEMPTED": "it had to make room for other queries",
    "ABANDONED_QUERY": f"{NAME} thought that nobody waited for it any more",
}
#: Those of them that say that the query was too much.
_LIMITS = {name for name in _ENDED if name.startswith("EXCEEDED_")} | {"CLUSTER_OUT_OF_MEMORY"}


def _duration(seconds: float) -> str:
    return f"{seconds / 60:.0f} minutes" if seconds >= 120 else f"{seconds:.0f} seconds"


class _NotFollowed(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: Any) -> None:
        return None


def _content(answer: Any) -> bytes:
    data = answer.read(_MAX_ANSWER + 1)
    length = answer.headers["Content-Length"] or ""
    if length.isdecimal() and len(data) < int(
        length
    ):  # Python says nothing if it was asked for a number of bytes
        raise http.client.IncompleteRead(b"", int(length) - len(data))
    if (answer.headers["Content-Encoding"] or "").lower() == "gzip":
        try:
            data = zlib.decompressobj(31).decompress(data, _MAX_ANSWER + 1)
        except zlib.error:
            raise http.client.IncompleteRead(b"") from None
    if len(data) > _MAX_ANSWER:
        raise vz.DownloadError(f"{NAME} sent more than expected. Try again later.")
    return data


def _json(content: bytes) -> dict[str, Any]:
    with no_sense(NAME):
        try:
            # NaN and Infinity are no JSON, but Python would take them.
            found = json.loads(content, parse_constant=lambda name: None)
        except RecursionError:
            raise ValueError from None
        if not isinstance(found, dict):
            raise TypeError
        return found


def _sign_in_addresses(headers: Message) -> tuple[str | None, str] | None:
    """For the user and for us, from ``WWW-Authenticate``, which can stand there several times. Without the first one the
    user has nothing to do."""
    text = ", ".join(headers.get_all("WWW-Authenticate") or [])
    # No spaces or control characters: the first one is shown to the user, in a terminal perhaps.
    pairs = re.findall(r'\b(x_redirect_server|x_token_server)\s*=\s*"([!#-~]+)"', text, re.IGNORECASE)
    found = {name.lower(): address for name, address in pairs}
    return (found.get("x_redirect_server"), found["x_token_server"]) if "x_token_server" in found else None


def _user_of(token: str) -> str:
    """The name in the token, in the way that OpenSky wants it. It is only read to repeat it to the one who wrote it."""
    try:
        part = token.split(".")[1]
        name = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["preferred_username"]
        return name.lower() if re.fullmatch(r"[\w.@+-]{1,100}", name, re.ASCII) else ""
    except (IndexError, KeyError, TypeError, ValueError, RecursionError):
        return ""


# --- Values -----------------------------------------------------------------------------------------------------------


def _is_waiting(found: Any) -> bool:
    return isinstance(found, dict) and found.get("state") in ("QUEUED", "WAITING_FOR_RESOURCES")


def _stats(found: Any, rows: int, waiting: bool, seconds: float) -> Stats:
    found = found if isinstance(found, dict) else {}

    def number(*names: str) -> float:
        values = (_float(found.get(name)) for name in names)
        return max(next((value for value in values if value), 0.0), 0.0)

    fraction = min(number("progressPercentage") / 100, 1.0)
    read = int(number("physicalInputBytes", "processedBytes"))
    return Stats(fraction, read, rows, waiting, seconds)


def _batch(data: list[Any], columns: list[str], schema: pa.Schema) -> pa.RecordBatch:
    """Rows as lists become columns. A value of the wrong type becomes null, but a row of the wrong length is no table."""
    if any(type(row) is not list or len(row) != len(columns) for row in data):
        raise ValueError
    by_name = dict(zip(columns, zip(*data, strict=True), strict=True))
    return pa.record_batch(
        [_array(by_name[field.name], field.type) for field in schema],
        schema=schema,
    )


def _array(values: tuple[Any, ...], type_: pa.DataType) -> pa.Array:
    try:
        return pa.array(values, type_)
    except (pa.ArrowException, TypeError, ValueError, OverflowError):
        return pa.array(list(map(_CLEAN[type_], values)), type_)


def _float(value: Any) -> float | None:
    """Trino writes NaN, Infinity and exact decimals as text."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _int(value: Any) -> int | None:
    number = _float(value)
    return int(number) if number is not None and number.is_integer() and abs(number) < 2**53 else None


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.encode("utf-8", "ignore").decode()  # JSON can hold halves of characters


_CLEAN: dict[pa.DataType, Callable[[Any], Any]] = {
    pa.float64(): _float,
    pa.int64(): _int,
    pa.string(): _text,
    pa.bool_(): lambda value: value if isinstance(value, bool) else None,
}
