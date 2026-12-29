"""The only way from here to the internet, and only when the user asks for a download.

A source says which servers it needs. Nothing else is asked, no other server is followed to, and nothing about the user
is sent: no key, no address, no name.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import queue
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from .. import patient
from ..secure import certificate_problem, https_handler
from .model import AeroError, AeroSource, Document, Progress
from .store import unfinished_name

if TYPE_CHECKING:
    from ..plugins import Cancel

USER_AGENT = "visualizair"
#: The largest country of openAIP has 30 MB.
MAX_BYTES = 300 << 20
#: Without any byte for so long, a server counts as gone.
SILENCE_S = 30.0
#: For one file, however slowly it comes.
TOTAL_S = 600.0
_CHUNK = 1 << 16
#: For tests: take everything from this address on the same computer instead, "http://127.0.0.1:9000". A file is then
#: asked for as /<host>/<path>.
_MIRROR = "VISUALIZAIR_TEST_DOWNLOADS"


class DownloadError(AeroError):
    """A file could not be downloaded."""


class NoSuchFile(DownloadError):
    """The server does not have it."""


class Downloads:
    """``FetchContext`` for one country of one source."""

    def __init__(self, source: AeroSource, folder: Path, progress: Progress, cancel: Cancel | None = None):
        self.source = source
        self._folder = folder  # keeps the files between downloads
        self._progress = progress
        self._cancel = cancel

    def get(self, url: str, *, optional: bool = False) -> Document | None:
        self._check_address(url)
        name = Path(urlsplit(url).path).name or "data"
        file = self._folder / f"{hashlib.sha256(url.encode()).hexdigest()[:12]}-{name}"
        try:
            facts = self._download(url, name, file)
        except NoSuchFile:
            if optional:
                return None
            raise
        return Document(
            file,
            name,
            url=url,
            retrieved=dt.datetime.fromisoformat(facts["retrieved"]),
            licence=self.source.licence,
            publisher=self.source.title,
        )

    def _check_address(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.port not in (None, 443):
            raise DownloadError(f"{url} is not used: files are only downloaded with https.")
        if parts.hostname not in {host.lower() for host in self.source.hosts}:
            raise DownloadError(
                f"{self.source.title} asks for a file from {parts.hostname}, which is not one of its servers"
                f" ({', '.join(self.source.hosts)}). Nothing was downloaded."
            )

    def _download(self, url: str, name: str, file: Path) -> dict[str, Any]:
        """Fills ``file`` unless it is still the same on the server. Returns what is kept beside it."""
        self._folder.mkdir(parents=True, exist_ok=True)
        beside = file.with_name(f"{file.name}.json")
        known = _known(file, beside)
        part = file.with_name(f"{file.name}-{unfinished_name()}.part")
        transfer = _Transfer(_mirrored(url), known, part)
        try:
            headers = self._follow(transfer, name)
            if headers is None:  # not changed
                facts = known
            else:
                facts = {
                    "etag": headers["ETag"],
                    "modified": headers["Last-Modified"],
                    "sha256": transfer.sha256,
                }
                patient.replace(part, file)
            facts = {**facts, "retrieved": dt.datetime.now(dt.UTC).isoformat(timespec="seconds")}
            beside.write_text(json.dumps(facts), encoding="utf-8")
            return facts
        finally:
            transfer.stop()
            with contextlib.suppress(
                PermissionError
            ):  # Windows, while the thread still has it open: it will do this
                part.unlink(missing_ok=True)

    def _follow(self, transfer: _Transfer, name: str) -> Message | None:
        """Waits for the transfer, and in between looks whether the user has cancelled or it takes too long."""
        host = self.source.hosts[0] if len(self.source.hosts) == 1 else self.source.title
        began = time.monotonic()
        transfer.start()
        while True:
            if self._cancel:
                self._cancel.check()
            if time.monotonic() - began > TOTAL_S:
                raise DownloadError(
                    f"{name} was not complete after {TOTAL_S / 60:.0f} minutes. Try again later."
                )
            try:
                outcome = transfer.outcome.get(timeout=0.1)
            except queue.Empty:
                size, total = transfer.size, transfer.total
                share = size / total if total else 0.0
                self._progress(share, f"Downloading {name}" + (f", {size / 1e6:.1f} MB" if size else ""))
                continue
            if isinstance(outcome, BaseException):
                raise _explained(outcome, name, host) from outcome
            return outcome


class _Transfer:
    """One request in a thread of its own, because a read from a silent server cannot be interrupted."""

    def __init__(self, url: str, known: dict[str, Any], target: Path):
        self.outcome: queue.Queue[Message | None | BaseException] = queue.Queue()
        self.size = 0
        self.total: int | None = None
        self.sha256 = ""
        self._url, self._known, self._target = url, known, target
        self._stopped = False

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self) -> None:
        self._stopped = True

    def _run(self) -> None:
        try:
            outcome = self._transfer()
        except BaseException as error:
            outcome = error
        if self._stopped:  # nobody waits any more, and the file may already be asked for again
            with contextlib.suppress(OSError):
                patient.unlink(self._target)
        self.outcome.put(outcome)

    def _transfer(self) -> Message | None:
        request = urllib.request.Request(
            self._url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
        )
        if self._known.get("etag"):
            request.add_header("If-None-Match", self._known["etag"])
        if self._known.get("modified"):
            request.add_header("If-Modified-Since", self._known["modified"])
        try:
            answer = _OPENER.open(request, timeout=SILENCE_S)
        except urllib.error.HTTPError as error:
            with error:
                if error.code == 304 and self._known:
                    return None
            raise
        with answer:
            if answer.status != 200:
                raise DownloadError(f"the server answered with {answer.status}")
            length = answer.headers["Content-Length"]
            self.total = int(length) if length and length.isdigit() else None
            if (self.total or 0) > MAX_BYTES:
                raise _TooLarge
            digest = hashlib.sha256()
            with self._target.open("wb") as file:
                while piece := answer.read1(_CHUNK):
                    if self._stopped:
                        break
                    self.size += len(piece)
                    if self.size > MAX_BYTES:
                        raise _TooLarge
                    digest.update(piece)
                    file.write(piece)
            if not self._stopped and self.total is not None and self.size != self.total:
                raise _CutOff
            self.sha256 = digest.hexdigest()
            return answer.headers


class _TooLarge(Exception):
    pass


class _CutOff(Exception):
    pass


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect could lead to another server, so none is followed. The file addresses of sources are the final ones."""

    def redirect_request(self, *_: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(https_handler(), _NoRedirects)


def _mirrored(url: str) -> str:
    mirror = os.environ.get(_MIRROR)
    if not mirror:
        return url
    if urlsplit(mirror).scheme != "http" or urlsplit(mirror).hostname != "127.0.0.1":
        raise DownloadError(f"{_MIRROR} is only for tests and must begin with http://127.0.0.1:")
    parts = urlsplit(url)
    return f"{mirror.rstrip('/')}/{parts.hostname}{parts.path}" + (f"?{parts.query}" if parts.query else "")


def _known(file: Path, beside: Path) -> dict[str, Any]:
    """What is kept about the file of last time. Empty if it is gone or not what was downloaded then."""
    try:
        facts = json.loads(beside.read_bytes())
        if hashlib.sha256(file.read_bytes()).hexdigest() == facts["sha256"]:
            return facts
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def _explained(error: BaseException, name: str, host: str) -> BaseException:
    """What happened, in words for somebody who only wanted the airspaces of a country."""
    if isinstance(error, DownloadError):
        return DownloadError(f"{name} could not be downloaded from {host}: {error}.")
    if isinstance(error, urllib.error.HTTPError):
        # The storage of openAIP answers 403 for files that do not exist if it does not allow to list them.
        if error.code in (403, 404, 410):
            return NoSuchFile(f"{host} has no file {name}.")
        if 300 <= error.code < 400:
            place = error.headers.get("Location", "another address")
            return DownloadError(f"{host} sends {name} to {place:.200}, which is not followed.")
        if error.code == 429 or error.code >= 500:
            return DownloadError(f"{host} cannot send {name} now (answer {error.code}). Try again later.")
        return DownloadError(f"{host} refuses to send {name} (answer {error.code}).")
    if isinstance(error, _TooLarge):
        return DownloadError(f"{name} is larger than {MAX_BYTES >> 20} MB, so the download was stopped.")
    if isinstance(error, _CutOff):
        return DownloadError(f"The download of {name} ended too early. Try again.")
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if problem := certificate_problem(error, host):
        return DownloadError(problem)
    if isinstance(reason, ssl.SSLError):
        why = getattr(reason, "reason", None) or reason
        return DownloadError(f"The connection to {host} is not safe ({why}). Nothing was downloaded.")
    if isinstance(reason, socket.gaierror):
        return DownloadError(f"{host} cannot be found. Is this computer online?")
    if isinstance(reason, TimeoutError):
        return DownloadError(f"{host} does not answer. Try again later.")
    if isinstance(reason, OSError):
        return DownloadError(f"{name} could not be downloaded from {host}: {reason}.")
    if isinstance(error, Exception):  # http.client has errors of its own for answers that make no sense
        return DownloadError(
            f"The answer of {host} for {name} is damaged ({type(error).__name__}). Try again."
        )
    return error
