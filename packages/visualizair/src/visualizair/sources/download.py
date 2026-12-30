"""What a source of recordings is that visualizAIR can download from, for those who write one.

A source is part of a plugin. It fetches files into a folder and says how to read them; everything else is the work of
the engine: the choices of the user, keys, free space, continuing after a break, the import and the note in the manifest
where a recording is from. The engine itself brings no source and knows no address of one. ``visualizair.ingest.download``
runs them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel

from .. import keys
from .base import Area, Licence, ReaderError

#: ``area`` of a source: whether the user must, may or cannot choose one.
AREAS = ("required", "optional", "none")
#: Arguments of ``vz.download``, which could not be told apart from an option of the same name.
RESERVED = ("source", "out", "area", "overwrite", "keep", "accept_terms", "progress")
#: Degrees. A wider one is a mistake, see ``_area_for``.
MAX_WIDTH_ACROSS_180 = 180
_ID = re.compile(r"[a-z][a-z0-9_-]{0,49}")
_HOST = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
#: Of a folder, on every system.
_NAME = re.compile(r"[^\W_][\w .+-]{0,99}")
#: Parts of an address of a sign-in that are so long can be what makes it personal.
_PERSONAL = 16
_NEEDED = ("id", "title", "note", "licence", "url", "hosts", "area", "Options", "estimate", "fetch")
_USUAL: dict[str, Any] = {"keys": (), "keys_url": "", "terms": ""}


class DownloadError(ReaderError):
    """Something cannot be downloaded. The message is for the user and says what to do.

    ``field`` names the option that is wrong, or "area", so that the page can show the message beside it. After an error
    in ``fetch``, the engine adds that the same download continues with what is there. ``continues=False`` leaves that
    out, for a message that advises something else.
    """

    def __init__(self, message: str, field: str | None = None, *, continues: bool = True):
        super().__init__(message)
        self.field = field
        self.continues = continues
        #: The traceback, if the source itself has failed.
        self.detail: str | None = None


class MissingKey(DownloadError):
    """The source needs keys that the user has not set. ``variables`` names them."""

    def __init__(self, message: str, variables: Sequence[str]):
        super().__init__(message)
        self.variables = tuple(variables)


class TermsNotAccepted(DownloadError):
    """The user has to agree to ``terms`` first."""

    def __init__(self, message: str, terms: str):
        super().__init__(message)
        self.terms = terms


@dataclass(frozen=True)
class Key:
    """Something only the user has, and nobody else may see. Its value is never here, only what it is called."""

    #: The environment variable, and the identity of the key: two sources with the same variable share it.
    variable: str
    title: str
    #: What helps to find the right one: "Ends in -api-client."
    hint: str = ""
    #: False: the page may show what is typed, as for the name of an account. It is kept like a secret all the same.
    secret: bool = True


@dataclass(frozen=True)
class Estimate:
    """What a download will cost, before anything is asked of anybody."""

    #: A sentence or two: "About 95 MB from GitHub."
    text: str
    #: Bytes on the disk while it runs, if that is known.
    size: int | None = None
    #: For the folder of the recording: "example-2026-12-29-09h". Empty: the id of the source.
    name: str = ""


@dataclass(frozen=True)
class Download:
    """What ``fetch`` has brought."""

    #: Files that a reader or a table profile knows. Usually in ``ctx.folder``.
    files: Sequence[Path]
    #: For the import, as the fields of ``ImportOptions``: profile, units, start, end, source_name.
    options: Mapping[str, Any] = field(default_factory=dict)
    #: What the user has to know: "The half hour 14:30 is missing at the source." They are kept with the recording.
    notes: Sequence[str] = ()


class DownloadContext:
    """What a source gets to work with. The engine makes it."""

    def __init__(
        self,
        folder: Path,
        area: Area | None = None,
        *,
        progress: Callable[[float, str], None] | None = None,
        variables: Sequence[str] = (),
        need: Callable[[int], None] | None = None,
        sign_in: Callable[[str | None, str], None] | None = None,
        hosts: Sequence[str] = (),
    ):
        #: Where to put the files. After a break the same choices find it as it was, so continue what is there.
        self.folder = folder
        #: The box that the user has chosen. The import cuts to it in any case; use it to download less.
        self.area = area
        self._progress = progress or (lambda fraction, text: None)
        self._variables = tuple(variables)
        self._need = need or (lambda size: None)
        self._show_sign_in = sign_in
        self._hosts = tuple(hosts)
        self._signing_in = False

    def progress(self, fraction: float, text: str = "") -> None:
        """How much is done, from 0 to 1. Call it often: this is also where the user can stop the download."""
        self._progress(min(max(float(fraction), 0.0), 1.0), keys.mask(str(text)))

    def key(self, variable: str) -> str:
        """The key of the user. Ask for it when it is needed, and put it nowhere but into the request to its owner."""
        if variable not in self._variables:
            from ..plugins.errors import PluginError

            raise PluginError(f"{variable!r} is not among the keys that the source has declared in `keys`")
        if (found := keys.find(variable)) is None:
            raise MissingKey(f"{variable} is not set any more.", [variable])
        return found

    def hide(self, secret: str) -> None:
        """Keep something else out of all messages, too, such as a token that the server gave for the key."""
        keys.hide(secret)

    def sign_in(self, url: str | None, text: str = "") -> None:
        """Ask the user to open ``url`` in the browser and to sign in there. Returns at once: ask the server yourself, again and
        again, whether it has happened, and call ``progress`` meanwhile. ``sign_in(None)`` takes the request away again.

        Such an address is for one person and a short time. Hence it is shown to the user and nowhere else.
        """
        if url is None:
            if self._signing_in and self._show_sign_in:
                self._signing_in = False
                self._show_sign_in(None, "")
            return
        keys.hide(url)
        for part in re.split(r"[/?&=#;]", url.partition("://")[2]):
            if len(part) >= _PERSONAL and part not in self._hosts:
                keys.hide(part)
                keys.hide(unquote(part))
        if problem := _wrong_address(url, self._hosts):
            raise DownloadError(f"The source wants to send you to an address to sign in, but {problem}.")
        if self._show_sign_in is None:
            raise DownloadError("The source asks you to sign in in the browser, which is not possible here.")
        self._signing_in = True
        self._show_sign_in(url, keys.mask(str(text)).strip() or "Sign in in your browser to go on.")

    def need(self, size: int) -> None:
        """Stop with a clear message if the disk has less than ``size`` bytes free. For sources that learn only from the
        server how much is still to come."""
        self._need(size)


def _wrong_address(url: str, hosts: Sequence[str]) -> str | None:
    """It becomes a link that the user trusts, so it leads to a server of the source. The answer does not repeat it."""
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        return "it is no address"
    if parts.scheme != "https" or not url.isprintable() or " " in url or "\\" in url:
        return "it does not begin with https:// or has characters that no address has"
    if host not in hosts or parts.username is not None:
        return f"it is not at {' or '.join(hosts)}"
    return None


@runtime_checkable
class TrajectorySource(Protocol):
    """Somebody from whom recordings can be downloaded.

    A class that is made without arguments. ``keys``, ``keys_url`` and ``terms`` may be left out. A source whose keys come
    in a file may also have ``keys_from_file(text) -> dict``, which finds the keys in the text by their variables.
    """

    id: str
    title: str
    #: One sentence on what comes from there.
    note: str
    licence: Licence
    #: Page of the source, for people.
    url: str
    #: The servers that are asked, also for a sign-in. The user sees them. Only ``ctx.sign_in`` enforces them.
    hosts: tuple[str, ...]
    #: What the user can choose besides the area: a Pydantic model with a default for every field, as in an analysis.
    Options: type[BaseModel]
    area: Literal["required", "optional", "none"]
    keys: tuple[Key, ...]
    #: Where the user gets the keys. Without keys: where one applies for access.
    keys_url: str
    #: What the user has to agree to before each download.
    terms: str

    def estimate(self, options: Any, area: Area | None) -> Estimate:
        """Quick and without the network. Raise ``vz.DownloadError(text, field)`` for choices that cannot work."""
        ...

    def fetch(self, ctx: DownloadContext, options: Any) -> Download:
        """Bring the files into ``ctx.folder``."""
        ...


def as_trajectory_source(source: Any) -> TrajectorySource:
    """The object of a class, checked and with all optional names. ``TypeError`` says what is wrong."""
    label = getattr(source, "__name__", repr(source))
    try:
        made = source() if isinstance(source, type) else source
    except TypeError as error:
        raise TypeError(f"{label} must be a class that can be made without arguments: {error}") from error
    if missing := [name for name in _NEEDED if not hasattr(made, name)]:
        raise TypeError(f"{label} is not a source of recordings: it has no {', '.join(missing)}")
    for name, value in _USUAL.items():
        if not hasattr(made, name):
            setattr(made, name, value)
    if problem := _problem(made):
        raise TypeError(f"{label}: {problem}")
    _check_options(made)
    return made


def _problem(made: Any) -> str | None:
    """What an author would otherwise find out from the page, or from an error far away."""
    if not isinstance(made.id, str) or not _ID.fullmatch(made.id):
        return f"{made.id!r} cannot be its id: use small letters, digits, - and _, and begin with a letter"
    for name in ("title", "note", "url", "keys_url", "terms"):
        if not isinstance(getattr(made, name), str):
            return f"{name} must be a text, not {getattr(made, name)!r}"
    if not made.title.strip():
        return "title must not be empty"
    for name in ("url", "keys_url"):  # they become links in the page
        address = getattr(made, name)
        if not address.startswith("https://") and (address or name == "url"):
            return f"{name} must begin with https://, not be {address!r}"
    if not isinstance(made.licence, Licence):
        return "licence must be a vz.Licence"
    if isinstance(made.hosts, str) or not made.hosts or not all(map(_is_host, made.hosts)):
        return 'hosts must be a list of the names of servers, such as ("data.example.org",)'
    if made.area not in AREAS:
        return f"area must be one of {', '.join(map(repr, AREAS))}, not {made.area!r}"
    if isinstance(made.keys, (str, Key)) or not all(isinstance(key, Key) for key in made.keys):
        return "keys must be a list of vz.Key, such as (vz.Key('EXAMPLE_API_KEY', 'API key'),)"
    for key in made.keys:
        if not isinstance(key.variable, str) or not keys.VARIABLE.fullmatch(key.variable):
            return f"the variable of a key must have capital letters, digits and _, not {key.variable!r}"
    if len({key.variable for key in made.keys}) < len(made.keys):
        return "two of its keys have the same variable"
    functions = ("estimate", "fetch", *(("keys_from_file",) if hasattr(made, "keys_from_file") else ()))
    if wrong := [name for name in functions if not callable(getattr(made, name))]:
        return f"{', '.join(wrong)} must be a function"
    if not (isinstance(made.Options, type) and issubclass(made.Options, BaseModel)):
        return "Options must be a Pydantic model: class Options(pydantic.BaseModel)"
    return None


def _is_host(name: Any) -> bool:
    return isinstance(name, str) and _HOST.fullmatch(name) is not None


def _check_options(made: TrajectorySource) -> None:
    from ..plugins.parameters import check_model, schema_of  # not above: plugins need this module

    check_model(made.Options, RESERVED, "vz.download", "download")
    for name, given in schema_of(made.Options)["properties"].items():
        if given.get("format") == "password":
            raise TypeError(
                f"{made.id}: {name} is a secret, but options are written into the recording. Declare it in `keys`:"
                " vz.Key('EXAMPLE_API_KEY', 'API key')"
            )


# --- What the user has chosen -----------------------------------------------------------------------------------


def chosen(
    source: TrajectorySource, given: Mapping[str, Any], area: Any = None
) -> tuple[BaseModel, Area | None]:
    """The options and the area, checked. ``DownloadError`` names the ``field`` that is wrong."""
    from ..plugins.errors import ParameterError
    from ..plugins.parameters import check_parameters

    try:
        options = check_parameters(source.Options, given, "option", f"The source {source.id}")
    except ParameterError as error:
        raise DownloadError(str(error), error.field) from None
    assert options is not None
    return options, _area_for(source, area)


def estimate_of(source: TrajectorySource, given: Mapping[str, Any], area: Any = None) -> Estimate:
    """What the source says about these choices. No network, and no key is needed."""
    from ..plugins.errors import PluginError

    found = source.estimate(*chosen(source, given, area))
    if not isinstance(found, Estimate) or not isinstance(found.text, str) or not found.text.strip():
        raise PluginError(f"estimate of the source {source.id} must return a vz.Estimate with a text")
    if not (found.size is None or (isinstance(found.size, int) and found.size >= 0)):
        raise PluginError(f"size in the estimate of the source {source.id} must be a number of bytes or None")
    name = found.name or source.id
    if not isinstance(name, str) or not _NAME.fullmatch(name) or name.endswith("."):
        raise PluginError(
            f"{name!r} in the estimate of the source {source.id} cannot be the name of a folder on every system."
            " Use letters, digits, - and _"
        )
    return Estimate(found.text.strip(), found.size, name)


def _area_for(source: TrajectorySource, area: Any) -> Area | None:
    if area is None:
        if source.area == "required":
            raise DownloadError(f"{source.title} needs an area: west, south, east, north in degrees.", "area")
        return None
    if source.area == "none":
        raise DownloadError(f"{source.title} takes no area. Leave it out.", "area")
    if not isinstance(area, Area):
        area = _area_of(area)
    # West and east are easily mixed up, and the box is then all the rest of the world.
    if area.west > area.east and (width := area.east - area.west + 360) > MAX_WIDTH_ACROSS_180:
        raise DownloadError(
            f"This area crosses 180 degrees and is {width:.4g} degrees wide. Should west be smaller than east? An area"
            f" across 180 degrees can be at most {MAX_WIDTH_ACROSS_180} degrees wide.",
            "area",
        )
    return area


def _area_of(given: Any) -> Area:
    sides = ("west", "south", "east", "north")
    try:
        return Area(**(given if isinstance(given, Mapping) else dict(zip(sides, given, strict=True))))
    except (TypeError, ValueError):
        raise DownloadError(
            "The area needs four numbers in degrees: west, south, east, north, such as 9.3,53.2,10.7,54.0."
            " South must be below north.",
            "area",
        ) from None


def source_answer(source: TrajectorySource, plugin: str = "") -> dict[str, Any]:
    """What a page needs to show the source and make its form, plain JSON. The keys are only named: whether they are set
    can change at any time, so ask ``keys.where`` for that."""
    from ..plugins.parameters import schema_of

    licence = source.licence
    return {
        "id": source.id,
        "title": source.title,
        "note": source.note,
        "licence": {"name": licence.name, "attribution": licence.attribution, "url": licence.url},
        "url": source.url,
        "hosts": list(source.hosts),
        "area": source.area,
        "terms": source.terms,
        "keys": [
            {"variable": key.variable, "title": key.title, "hint": key.hint, "secret": key.secret}
            for key in source.keys
        ],
        "keys_url": source.keys_url,
        "schema": schema_of(source.Options),
        "plugin": plugin,
    }
