"""Large files from GitHub: only from there, with checks, and continued where they stopped."""

from __future__ import annotations

import datetime as dt
import errno
import hashlib
import http.client
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from visualizair import ReaderError, patient
from visualizair.secure import certificate_problem, https_handler

if os.name == "nt":
    import msvcrt

    def _lock(file: int) -> None:
        msvcrt.locking(file, msvcrt.LK_NBLCK, 1)

else:
    import fcntl

    def _lock(file: int) -> None:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


Progress = Callable[[float, str], None]

USER_AGENT = "visualizair"
#: GitHub sends downloads on to its storage. No other server is followed to.
HOSTS = (
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)
#: Without any byte for so long, the connection counts as broken.
SILENCE_S = 30.0
#: Pauses before a broken connection is tried again. Each received piece begins the list anew.
PAUSES_S = (1.0, 3.0, 10.0, 30.0)
#: An answer about releases is much smaller.
_MAX_JSON = 20 << 20
_PIECE = 1 << 20
#: For tests: take everything from this address on the same computer, as the downloads of the engine do.
_MIRROR = "VISUALIZAIR_TEST_DOWNLOADS"
_NO_SENSE = "GitHub sent an answer that makes no sense. Try again later."


class DownloadError(ReaderError):
    """Something could not be downloaded, with a message for the user."""


class NotThere(DownloadError):
    """The server does not have it."""


@dataclass(frozen=True)
class RemoteFile:
    name: str
    url: str
    size: int
    sha256: str | None = None  # older files have none


def ask(url: str) -> Any:
    """A JSON answer of GitHub."""
    try:
        with _open(url) as answer:
            return json.loads(answer.read(_MAX_JSON))
    except urllib.error.HTTPError as error:
        raise _refused(error) from None
    except _BROKEN as error:
        raise DownloadError(
            certificate_problem(error, "GitHub")
            or f"GitHub cannot be reached ({_reason(error)}). Is this computer online?"
        ) from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise DownloadError(_NO_SENSE) from None


@contextmanager
def no_sense() -> Iterator[None]:
    """Around code that takes an answer apart, which can hold anything."""
    try:
        yield
    except (AttributeError, KeyError, TypeError, ValueError):
        raise DownloadError(_NO_SENSE) from None


@contextmanager
def alone(folder: Path) -> Iterator[None]:
    """Make the folder and keep other runs out of it. Afterwards it goes if nothing is in it.

    The system itself takes a lock away from a program that was killed.
    """
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "in-use.lock"
    opened = file.open("wb")
    try:
        _lock(opened.fileno())
    except (BlockingIOError, PermissionError):
        opened.close()
        raise DownloadError(
            f"Another download of this day is using {folder}. Wait until it is finished, or give this one another folder"
            " with --download-to."
        ) from None
    except OSError:  # some network disks know no locks
        pass
    try:
        yield
    finally:
        opened.close()
        with suppress(OSError):  # what stays does no harm
            patient.unlink(file)
            if not any(folder.iterdir()):
                patient.patiently(folder.rmdir)


def fetch(file: RemoteFile, folder: Path, progress: Progress) -> Path:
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
            _continue(file, part, have, progress)
        except urllib.error.HTTPError as error:
            if error.code < 500 or (pause := next(pauses, None)) is None:
                raise _refused(error) from None
            time.sleep(pause)
        except _BROKEN as error:
            if isinstance(error, OSError) and error.errno == errno.ENOSPC:
                raise _disk_full(folder, file.size - part.stat().st_size) from None
            if problem := certificate_problem(error, "GitHub"):
                raise DownloadError(problem) from None
            size = part.stat().st_size if part.exists() else 0
            if size > have:
                pauses = iter(PAUSES_S)
            elif (pause := next(pauses, None)) is None:
                raise DownloadError(
                    f"The connection to GitHub broke ({_reason(error)}). {size / 1e6:,.0f} of {file.size / 1e6:,.0f} MB of "
                    f"{file.name} are downloaded. Run the same command again to continue."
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
                f"{file.name} was damaged on its way and has been deleted. Run the same command again."
            )
    patient.replace(part, target)
    return target


def _continue(file: RemoteFile, part: Path, have: int, progress: Progress) -> None:
    """One connection: append to ``part`` until the end, or until something breaks."""
    with _open(file.url, {"Range": f"bytes={have}-"} if have else {}) as answer:
        if answer.status == 200 and have:  # the server does not continue, so from the beginning
            have = 0
        elif answer.status == 206 and not (answer.headers["Content-Range"] or "").startswith(
            f"bytes {have}-"
        ):
            raise DownloadError(
                f"GitHub sent another part of {file.name} than was asked for. Try again later."
            )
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


#: What a bad connection looks like. ``HTTPError`` is one of them and has to be caught before.
_BROKEN = (OSError, http.client.HTTPException)


class _Followed(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(https_handler(), _Followed)


def _open(url: str, headers: dict[str, str] | None = None) -> http.client.HTTPResponse:
    _check(url)
    request = urllib.request.Request(
        _mirrored(url), headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity", **(headers or {})}
    )
    return _OPENER.open(request, timeout=SILENCE_S)


def _check(url: str) -> None:
    parts = urlsplit(url)
    mirror = os.environ.get(_MIRROR)
    if mirror and url.startswith(mirror):
        return
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        raise DownloadError(f"GitHub sends the download to {parts.hostname}, which is not followed.")


def _mirrored(url: str) -> str:
    mirror = os.environ.get(_MIRROR)
    if not mirror:
        return url
    if urlsplit(mirror).scheme != "http" or urlsplit(mirror).hostname != "127.0.0.1":
        raise DownloadError(f"{_MIRROR} is only for tests and must begin with http://127.0.0.1:")
    return f"{mirror.rstrip('/')}/{url.removeprefix('https://')}"


def _refused(error: urllib.error.HTTPError) -> DownloadError:
    with error:
        if error.code == 404:
            return NotThere("GitHub does not have this file.")
        if error.code in (403, 429) and error.headers.get("X-RateLimit-Remaining") == "0":
            moment = error.headers.get("X-RateLimit-Reset", "")
            again = (
                f"after {dt.datetime.fromtimestamp(int(moment)):%H:%M}" if moment.isdigit() else "in an hour"
            )
            return DownloadError(
                f"GitHub answers only 60 questions per hour without an account, and they are used up. Try again {again}."
            )
        return DownloadError(f"GitHub refuses the download (answer {error.code}). Try again later.")


def _disk_full(folder: Path, missing: int) -> DownloadError:
    return DownloadError(
        f"The disk with {folder} is full. {missing / 1e9:.1f} GB more are needed. Make room and run the same command again "
        "to continue."
    )


def _reason(error: BaseException) -> str:
    reason = getattr(error, "reason", None) or error
    if isinstance(reason, TimeoutError):
        return "no answer"
    if isinstance(reason, http.client.IncompleteRead):
        return "it ended too early"
    return getattr(reason, "strerror", None) or str(reason) or type(reason).__name__


def _sha256(file: Path) -> str:
    with file.open("rb") as opened:
        return hashlib.file_digest(opened, "sha256").hexdigest()
