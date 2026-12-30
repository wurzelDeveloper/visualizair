"""Requests to the servers of one source: only to them, with checks, repeated and continued where they stopped.

    github = Transport("GitHub", ("api.github.com", "github.com"))
    github.ask("https://api.github.com/...")                          # JSON
    github.request(url, {"Authorization": f"Bearer {token}"}).headers # with headers, or a form in ``data``
    github.read(url, first=512, length=512)                           # some bytes of a file
    github.fetch(RemoteFile("day.tar", url, size), folder, progress)  # a large file, or a part of it

Every problem is a ``DownloadError`` with a sentence for the user. It names the server but never an address, because
what is behind the ``?`` can be private, and it never quotes what a server has answered.
"""

from __future__ import annotations

import errno
import hashlib
import http.client
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from visualizair import DownloadError, patient
from visualizair.secure import certificate_problem, https_handler

from . import __version__

Progress = Callable[[float, str], None]

#: Who asks. Nothing about the user is in it.
USER_AGENT = f"visualizair/{__version__}"
#: Without any byte for so long, the connection counts as broken.
SILENCE_S = 30.0
#: Pauses before a broken connection is tried again. Each received piece begins the list anew.
PAUSES_S = (1.0, 3.0, 10.0, 30.0)
#: What is kept in memory at once. Files go to the disk with ``fetch``.
MAX_ANSWER = 100 << 20
_PIECE = 1 << 20
#: What must not reach another server than the one it is meant for.
_PRIVATE = ("Authorization", "Cookie")
#: For tests: take everything from this address on the same computer, as the downloads of the engine do.
_MIRROR = "VISUALIZAIR_TEST_DOWNLOADS"


class Refused(DownloadError):
    """The server has answered with an error. ``status`` is its number, ``headers`` say more, such as when to try again."""

    def __init__(self, message: str, status: int, headers: Mapping[str, str]):
        super().__init__(message)
        self.status = status
        self.headers = headers


class NotThere(Refused):
    """The server does not have it: 404."""


@dataclass(frozen=True)
class RemoteFile:
    """A file on a server, or a part of one."""

    #: Of the file on this computer.
    name: str
    url: str
    #: Bytes that are wanted.
    size: int
    sha256: str | None = None
    #: Where they begin in the file on the server. None: it is wanted as a whole.
    first: int | None = None


@dataclass(frozen=True)
class Answer:
    status: int
    #: Their names can be written in any way: ``headers.get("x-rate-limit-remaining")``.
    headers: Mapping[str, str]
    body: bytes
    #: Of the server, for messages.
    name: str

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except (ValueError, RecursionError):  # ValueError also stands for text that is no UTF-8
            raise DownloadError(no_sense_text(self.name)) from None


@contextmanager
def no_sense(name: str) -> Iterator[None]:
    """Around code that takes an answer of ``name`` apart, which can hold anything."""
    try:
        yield
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError) as error:
        if isinstance(error, DownloadError):  # a ValueError, too, but one that has been thought about
            raise
        problem = DownloadError(no_sense_text(name))
    else:
        return
    raise problem


def no_sense_text(name: str) -> str:
    return f"{name} sent an answer that makes no sense. Try again later."


class Transport:
    """``name`` is for messages, ``hosts`` are the only servers that are asked, also after a redirect.

    ``explain`` gets status and headers of an answer that is an error, and returns a better sentence than the usual one, or
    None.
    """

    def __init__(
        self,
        name: str,
        hosts: Sequence[str],
        explain: Callable[[int, Mapping[str, str]], str | None] = lambda status, headers: None,
    ):
        self.name = name
        self.hosts = tuple(hosts)
        self._explain = explain
        self._opener = urllib.request.build_opener(https_handler(), _Followed(self))

    # --- Answers that fit into the memory ---------------------------------------------------------------------------

    def ask(self, url: str, headers: Mapping[str, str] | None = None) -> Any:
        """A JSON answer. Tried once, for questions with somebody waiting."""
        return self.request(url, headers).json()

    def request(
        self,
        url: str,
        headers: Mapping[str, str] | None = None,
        *,
        data: Mapping[str, str] | None = None,
        again: bool = False,
    ) -> Answer:
        """One answer. ``data`` is sent as a form. ``again``: a broken connection and answers from 500 on are tried again
        after ``PAUSES_S``. Raises ``Refused`` for an answer that is an error."""
        form = None if data is None else urlencode(data).encode()

        def once() -> Answer:
            with self._open(url, headers, form) as answer:
                body = answer.read(MAX_ANSWER + 1)
                if len(body) > MAX_ANSWER:
                    raise DownloadError(f"{self.name} sent more than expected. Try again later.")
                if answer.length:  # Python says nothing if the connection breaks in the middle
                    raise http.client.IncompleteRead(b"", answer.length)
                return Answer(answer.status, answer.headers, body, self.name)

        return self._patiently(once, again)

    def read(self, url: str, first: int, length: int) -> bytes:
        """``length`` bytes from ``first`` on. Broken connections are tried again. For what goes to the disk use ``fetch``."""

        def once() -> bytes:
            with self._open(url, {"Range": f"bytes={first}-{first + length - 1}"}) as answer:
                self._check_part(answer, first)
                body = answer.read(length + 1)
            if len(body) < length:
                raise http.client.IncompleteRead(b"", length - len(body))
            if len(body) > length:
                raise DownloadError(f"{self.name} sent more than was asked for. Try again later.")
            return body

        return self._patiently(once, True)

    def _patiently(self, once: Callable[[], Any], again: bool) -> Any:
        pauses = iter(PAUSES_S if again else ())
        while True:
            try:
                return once()
            except urllib.error.HTTPError as error:
                problem = self._refused(error)
                pause = next(pauses, None) if error.code >= 500 else None
            except _BROKEN as error:
                certificate = certificate_problem(error, self.name)
                problem = DownloadError(
                    certificate
                    or f"{self.name} cannot be reached ({_reason(error)}). Is this computer online?"
                )
                pause = None if certificate else next(pauses, None)
            if pause is None:
                raise problem
            time.sleep(pause)

    # --- Files ------------------------------------------------------------------------------------------------------

    def fetch(self, file: RemoteFile, folder: Path, progress: Progress) -> Path:
        """Download ``file`` into ``folder``, or only what is missing of it. Its name appears when it is complete."""
        target = folder / file.name
        if target.exists():
            if target.stat().st_size == file.size:
                return target
            raise DownloadError(f"{target} is not the file that is needed. Move or delete it.")
        part = folder / f"{file.name}.part"
        have = part.stat().st_size if part.exists() else 0
        if have > file.size:
            patient.unlink(part)
            have = 0
        pauses = iter(PAUSES_S)
        while have < file.size:
            try:
                self._continue(file, part, have, progress)
            except urllib.error.HTTPError as error:
                problem = self._refused(error)
                if error.code < 500 or (pause := next(pauses, None)) is None:
                    raise problem from None
                time.sleep(pause)
            except _BROKEN as error:
                size = part.stat().st_size if part.exists() else 0
                if isinstance(error, OSError) and error.errno == errno.ENOSPC:
                    raise _disk_full(folder, file.size - size) from None
                if certificate := certificate_problem(error, self.name):
                    raise DownloadError(certificate) from None
                if size > have:
                    pauses = iter(PAUSES_S)
                elif (pause := next(pauses, None)) is None:
                    raise DownloadError(
                        f"The connection to {self.name} broke ({_reason(error)}). {size / 1e6:,.0f} of"
                        f" {file.size / 1e6:,.0f} MB of {file.name} are downloaded."
                    ) from None
                else:
                    progress(size / file.size, f"Connection broken, trying again in {pause:.0f} s")
                    time.sleep(pause)
            have = part.stat().st_size if part.exists() else 0
        if file.sha256:
            progress(1.0, f"Checking {file.name}")
            if _sha256(part) != file.sha256:
                patient.unlink(part)
                raise DownloadError(
                    f"{file.name} was damaged on its way and has been deleted. Start the download again."
                )
        patient.replace(part, target)
        return target

    def _continue(self, file: RemoteFile, part: Path, have: int, progress: Progress) -> None:
        """One connection: append to ``part`` until the end, or until something breaks."""
        is_part, begin = file.first is not None, (file.first or 0) + have
        end = file.first + file.size - 1 if file.first is not None else ""
        with self._open(file.url, {"Range": f"bytes={begin}-{end}"} if begin or is_part else {}) as answer:
            if is_part or answer.status == 206:
                self._check_part(answer, begin)
            else:  # as a whole, or the server does not continue
                have = 0
            length = answer.headers["Content-Length"] or ""
            if length.isdecimal() and have + int(length) != file.size:
                raise DownloadError(
                    f"{file.name} has {have + int(length):,} bytes on the server, but {file.size:,} were announced. "
                    "Try again later."
                )
            with part.open("ab" if have else "wb") as target:
                began, start = time.monotonic(), have
                while piece := answer.read1(_PIECE):
                    target.write(piece)
                    have += len(piece)
                    if have > file.size:
                        raise DownloadError(f"{file.name} is longer than announced. Try again later.")
                    rate = (have - start) / max(time.monotonic() - began, 0.1)
                    progress(
                        have / file.size,
                        f"Downloading {file.name}: {have / 1e6:,.0f} of {file.size / 1e6:,.0f} MB, {rate / 1e6:.1f} MB/s",
                    )
        if have < file.size:
            raise http.client.IncompleteRead(b"", file.size - have)

    def _check_part(self, answer: http.client.HTTPResponse, first: int) -> None:
        sent = answer.headers["Content-Range"] or ""
        if answer.status != 206 or not sent.startswith(f"bytes {first}-"):
            raise DownloadError(
                f"{self.name} sent another part of a file than was asked for. Try again later."
            )

    # --- One request ------------------------------------------------------------------------------------------------

    def _open(
        self, url: str, headers: Mapping[str, str] | None = None, data: bytes | None = None
    ) -> http.client.HTTPResponse:
        self.check(url)
        given = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity", **(headers or {})}
        request = urllib.request.Request(_mirrored(url), data, given)
        return self._opener.open(request, timeout=SILENCE_S)

    def check(self, url: str) -> None:
        """Only https, and only the servers of this source."""
        try:
            parts = urlsplit(url)
            fits = parts.scheme == "https" and parts.hostname in self.hosts and parts.port in (None, 443)
            host = parts.hostname
        except ValueError:
            fits, host = False, None
        if not fits:
            raise DownloadError(f"{self.name} sends the download to {host}, which is not followed.")

    def _refused(self, error: urllib.error.HTTPError) -> Refused:
        with error:
            status, headers = error.code, error.headers
        text = self._explain(status, headers)
        if status == 404:
            return NotThere(text or f"{self.name} does not have this file.", status, headers)
        text = text or f"{self.name} refuses the download (answer {status}). Try again later."
        return Refused(text, status, headers)


#: What a bad connection looks like. ``HTTPError`` is one of them and has to be caught before.
_BROKEN = (OSError, http.client.HTTPException)


class _Followed(urllib.request.HTTPRedirectHandler):
    """Python follows a redirect to anywhere and takes all headers along, also those with a key in them."""

    def __init__(self, transport: Transport):
        self._transport = transport

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        before, after = _original(req.full_url), _original(newurl)
        self._transport.check(after)
        # The message of the answer can hold its address, and it would become that of an error.
        followed = super().redirect_request(req, fp, code, "Redirect", headers, _mirrored(after))
        if followed is not None and urlsplit(after).netloc != urlsplit(before).netloc:
            for name in _PRIVATE:
                followed.remove_header(name)
        return followed


def _mirrored(url: str) -> str:
    mirror = _mirror()
    return f"{mirror}/{url.removeprefix('https://')}" if mirror else url


def _original(url: str) -> str:
    """The other way round: what the test server would be in reality."""
    mirror = _mirror()
    return f"https://{url.removeprefix(f'{mirror}/')}" if mirror and url.startswith(f"{mirror}/") else url


def _mirror() -> str | None:
    mirror = os.environ.get(_MIRROR)
    if not mirror:
        return None
    if urlsplit(mirror).scheme != "http" or urlsplit(mirror).hostname != "127.0.0.1":
        raise DownloadError(f"{_MIRROR} is only for tests and must begin with http://127.0.0.1:")
    return mirror.rstrip("/")


def _disk_full(folder: Path, missing: int) -> DownloadError:
    return DownloadError(
        f"The disk with {folder.parent} is full. {missing / 1e9:.1f} GB more are needed. Make room and start the download"
        " again."
    )


def _reason(error: BaseException) -> str:
    reason = getattr(error, "reason", None) or error
    if isinstance(reason, TimeoutError):
        return "no answer"
    if isinstance(reason, http.client.IncompleteRead):
        return "it ended too early"
    if isinstance(reason, http.client.HTTPException) and not isinstance(reason, ConnectionError):
        return type(reason).__name__  # its text quotes the address, or what the server has sent
    return getattr(reason, "strerror", None) or str(reason) or type(reason).__name__


def _sha256(file: Path) -> str:
    with file.open("rb") as opened:
        return hashlib.file_digest(opened, "sha256").hexdigest()
