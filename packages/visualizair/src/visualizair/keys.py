"""Keys of the user for sources that ask for one: where they are found and kept, and how they stay out of every text.

A key comes from an environment variable or from a private file of the user. It is never a parameter, an option of a
command or an argument of a function, because those end up in histories, notebooks, manifests and saved views. ``mask``
is a safety net for what a careless program prints. It is no guarantee: a plugin runs with the rights of the user and
can do with a key what it likes.
"""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import json
import os
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, quote_plus

from . import patient
from .sources.base import ReaderError

#: The identity of a key is the name of its environment variable: two sources that name the same one share it.
VARIABLE = re.compile(r"[A-Z][A-Z0-9_]*")
MAX_LENGTH = 4096
#: Shorter ones would also be found in the middle of ordinary words.
MIN_MASKED = 6
STARS = "***"

_lock = threading.Lock()
#: Variables that somebody has asked for, so that ``mask`` knows which of the environment are keys.
_variables: set[str] = set()
#: Every secret that this process has had in its hands. One that was replaced meanwhile must not appear either.
_seen: set[str] = set()
#: Told of everything that ``hide`` gets. A worker passes it on, because its server shows what others have printed.
_told: list[Callable[[str], None]] = []
#: The rest of a line waits so long for its end, in characters. An endless one goes out in parts.
_LONGEST_LINE = 1_000_000


class KeyProblem(ReaderError):
    """A key that cannot be kept or read. The message is for the user and never holds the key."""


def file() -> Path:
    """Where the keys of the user are kept. In a container it is on the volume, so an update does not lose them."""
    from .plugins.folders import data_folder  # not above: plugins need this module

    return data_folder() / "keys" / "keys.json"


def find(variable: str) -> str | None:
    """The key: from the environment, or else from the private file. None if there is none."""
    _variables.add(_checked_name(variable))
    found = _of_environment(variable) or _stored().get(variable)
    if found:
        _seen.add(found)
    return found


def where(variable: str) -> Literal["environment", "file"] | None:
    """Where ``find`` would get it from. None: nobody has set it."""
    _variables.add(_checked_name(variable))
    if _of_environment(variable):
        return "environment"
    return "file" if variable in _stored() else None


def store(variable: str, value: str, expires: dt.datetime | None = None) -> None:
    """Keep a key in the private file. It holds from the next download on. A variable of the environment goes first.

    ``expires`` is for what a source got in exchange for a sign-in, such as a token. After that it counts as not set.
    """
    _checked_name(variable)
    value = value.strip() if isinstance(value, str) else ""
    if not value:
        raise KeyProblem(f"{variable} is empty. Nothing was saved.")
    hide(value)
    if len(value) > MAX_LENGTH:
        raise KeyProblem(f"{variable} can have at most {MAX_LENGTH:,} characters. Nothing was saved.")
    if not value.isprintable():
        raise KeyProblem(
            f"{variable} holds line breaks or control characters, so it is no key. Nothing was saved."
        )
    with _lock:
        # What cannot be read is lost anyway, and the user is just putting it right.
        known = _entries(damaged_is_empty=True)
        _write({**known, variable: (value, expires and expires.timestamp())})


def forget(variable: str) -> bool:
    """Delete a key from the private file. False if it was not there."""
    _checked_name(variable)
    with _lock:
        known = _entries()
        if variable not in known:
            return False
        value, expires = known.pop(variable)
        _seen.add(value)
        _write(known)
        return _holds(expires)


def stored() -> list[str]:
    """The variables in the private file, without their values."""
    return sorted(_stored())


def expires(variable: str) -> dt.datetime | None:
    """Until when the one in the private file holds. None: until it is deleted, or it is not there."""
    _, end = _entries().get(_checked_name(variable), ("", None))
    return dt.datetime.fromtimestamp(end, dt.UTC) if end and _holds(end) else None


def hide(secret: str) -> None:
    """From now on ``mask`` replaces this as well: for what somebody got in exchange for a key, such as a token."""
    if secret:
        _seen.add(secret)
        for tell in _told:
            tell(secret)


@contextmanager
def telling(tell: Callable[[str], None]) -> Iterator[None]:
    """Inside of it, ``tell`` gets every secret that ``hide`` gets."""
    _told.append(tell)
    try:
        yield
    finally:
        _told.remove(tell)


def mask(text: str) -> str:
    """The text with ``***`` in the place of every known key, also if it is encoded. Never raises."""
    known = _known()
    for form in _forms(known):
        if form in text:
            text = text.replace(form, STARS)
    if "\n" in text or "\\n" in text:
        for form in _broken_forms(known):
            text = form.sub(STARS, text)
    return text


def mask_all(value: Any) -> Any:
    """The same for every text in lists and dicts, such as an answer that becomes JSON."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {mask_all(name): mask_all(entry) for name, entry in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_all(entry) for entry in value]
    return value


@contextmanager
def masked_output() -> Iterator[None]:
    """Inside of it, everything that Python prints goes through ``mask``. What other programs print does not."""
    before = sys.stdout, sys.stderr
    # A program without a window has none, and print is silent there.
    masked = [_Masked(stream) if stream is not None else None for stream in before]
    sys.stdout, sys.stderr = masked
    try:
        yield
    finally:
        sys.stdout, sys.stderr = before
        for stream in filter(None, masked):
            stream.release()


class _Masked:
    """A stream that masks. All but writing is left to the real one.

    A key can be printed piece by piece. So the rest of a line waits here for its end, or until somebody wants to see it.
    """

    def __init__(self, stream: Any) -> None:
        self._stream = stream
        self._waiting: list[str] = []
        self._length = 0
        # The same thread can come back in the middle of ``write``: an interruption may print, too.
        self._lock = threading.RLock()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)

    def write(self, text: str) -> int:
        with self._lock:
            whole, end, rest = text.rpartition("\n")
            if end:
                before, self._waiting, self._length = "".join(self._waiting), [], 0
                self._stream.write(mask(before + whole + end))
            if rest:
                self._waiting.append(rest)
                self._length += len(rest)
                if self._length > _LONGEST_LINE:
                    self.release()
        return len(text)

    def writelines(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.write(line)

    def release(self) -> None:
        """Passes on what waits, without its end."""
        with self._lock:
            text, self._waiting, self._length = "".join(self._waiting), [], 0
            if text:
                self._stream.write(mask(text))

    def flush(self) -> None:
        self.release()
        self._stream.flush()


# --- The forms of a key -----------------------------------------------------------------------------------------


def _known() -> frozenset[str]:
    known = set(_seen)
    known.update(filter(None, map(_of_environment, _variables)))
    with contextlib.suppress(OSError, ReaderError):
        known.update(value for value, _ in _entries().values())  # also what has run out
    return frozenset(key for key in known if len(key) >= MIN_MASKED)


@lru_cache(maxsize=16)
def _forms(known: frozenset[str]) -> tuple[str, ...]:
    """The longest first: else the rest of a long one stays when a short one is a part of it."""
    forms: set[str] = set()
    for key in known:
        data = key.encode("utf-8", "surrogateescape")
        encoded = {quote(data, safe=""), quote(data), quote_plus(data)}
        forms |= encoded | {re.sub("%..", lambda found: found[0].lower(), form) for form in encoded}
        forms |= {key, json.dumps(key)[1:-1], json.dumps(key, ensure_ascii=False)[1:-1], repr(key)[1:-1]}
        # Bytes as Python shows them: b'schl\xc3\xbcssel'.
        forms |= {repr(data)[2:-1], data.hex(), data.hex().upper()}
        forms |= _in_base64(data)
    return tuple(sorted(forms, key=len, reverse=True))


@lru_cache(maxsize=16)
def _broken_forms(known: frozenset[str]) -> tuple[re.Pattern[str], ...]:
    """Base64 in lines of 76 letters, as in an e-mail, also if Python shows it as bytes."""
    forms = {form for key in known for form in _in_base64(key.encode("utf-8", "surrogateescape"))}
    between = r"(?:\s|\\r|\\n)*"
    return tuple(
        re.compile(between.join(map(re.escape, form))) for form in sorted(forms, key=len, reverse=True)
    )


def _in_base64(data: bytes) -> set[str]:
    """Base64 depends on what stands before, as in "id:secret". So there are three forms, each without the letters at its
    ends that also hold something of the neighbours."""
    forms = set()
    for before in range(3):
        whole = base64.b64encode(b"\0" * before + data).decode().rstrip("=")
        begin = -(-before * 4 // 3)
        end = (before + len(data)) * 8 // 6
        inner = whole[begin:end]
        if len(inner) >= MIN_MASKED:
            forms |= {inner, inner.replace("+", "-").replace("/", "_")}
        if before == 0:
            forms |= {whole, base64.b64encode(data).decode(), base64.urlsafe_b64encode(data).decode()}
    return forms


# --- Places -----------------------------------------------------------------------------------------------------


def _checked_name(variable: str) -> str:
    if not isinstance(variable, str) or not VARIABLE.fullmatch(variable):
        raise KeyProblem("The name of a key has capital letters, digits and _, such as EXAMPLE_API_KEY.")
    return variable


def _of_environment(variable: str) -> str | None:
    """An empty one counts as not set: that is what Compose makes of a variable that nobody has given."""
    return os.environ.get(variable, "").strip() or None


def _stored() -> dict[str, str]:
    return {variable: value for variable, (value, expires) in _entries().items() if _holds(expires)}


def _holds(expires: float | None) -> bool:
    return expires is None or time.time() < expires


def _entries(damaged_is_empty: bool = False) -> dict[str, tuple[str, float | None]]:
    """Every key in the file with its end in seconds since 1970, if it has one."""
    place = file()
    try:
        content = json.loads(patient.patiently(place.read_bytes))
        return {variable: _entry(given) for variable, given in content.items()}
    except FileNotFoundError:
        return {}
    except (
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        RecursionError,
    ):  # the message of the first could quote what is in the file
        pass
    except OSError as error:
        raise KeyProblem(f"The file with your keys, {place}, cannot be read: {error.strerror}.") from None
    if damaged_is_empty:
        return {}
    raise KeyProblem(f"The file with your keys, {place}, is damaged. Delete it and set the keys again.")


def _entry(given: Any) -> tuple[str, float | None]:
    """A text, or {"value": ..., "expires": ...} for one that ends."""
    value, expires = (given, None) if isinstance(given, str) else (given["value"], float(given["expires"]))
    if not isinstance(value, str):
        raise TypeError
    return value, expires


def _write(keys: dict[str, tuple[str, float | None]]) -> None:
    """Beside it first, so that a full disk destroys nothing. Only the user may read it, wherever the folder is.

    What has run out is not written again.
    """
    content = {
        variable: value if expires is None else {"value": value, "expires": expires}
        for variable, (value, expires) in keys.items()
        if _holds(expires)
    }
    place = file()
    new = place.with_name(f".keys-{secrets.token_hex(8)}.new")
    try:
        place.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(
            new, "x", encoding="ascii", opener=lambda name, flags: os.open(name, flags, 0o600)
        ) as stream:
            json.dump(content, stream, indent=2, sort_keys=True)
        patient.replace(new, place)
    except OSError as error:
        raise KeyProblem(f"The keys cannot be saved in {place}: {error.strerror or error}.") from None
    finally:
        with contextlib.suppress(OSError):
            new.unlink(missing_ok=True)
