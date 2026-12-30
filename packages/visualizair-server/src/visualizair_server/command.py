"""``visualizair serve``: find the datasets, choose a port, print the address, open the browser."""

from __future__ import annotations

import argparse
import contextlib
import errno
import os
import re
import secrets
import signal
import socket
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn
from visualizair.sources.base import ReaderError

from .announce import announced
from .app import Settings, create_app
from .basemap import hosts_in
from .container import in_container
from .guard import is_only_here
from .imports import Imports
from .last import Last
from .library import Library
from .places import no_folder

PORT = 8765
#: How many further ports are tried if nobody asked for a certain one.
MORE_PORTS = 20
#: Sets the token instead of a random one, for development and for containers.
TOKEN_VARIABLE = "VISUALIZAIR_TOKEN"
MIN_TOKEN = 16

#: The second one is what Windows reports for a port that belongs to a server with other rights.
_PORT_TAKEN = (errno.EADDRINUSE, errno.EACCES)
_HOST = re.compile(r"(https?://)?(\*\.)?[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*(:\d{1,5})?")


def serve(parser: argparse.ArgumentParser) -> None:
    """Adds the arguments. The engine finds this function through the entry point ``visualizair.commands``."""
    parser.description = "Show datasets in the browser. Ctrl+C ends the server."
    parser.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="dataset, or folder with datasets [the current folder, or if it has none, the folders of last time]",
    )
    parser.add_argument("--port", type=_port, help=f"[{PORT}, or the next free one]")
    parser.add_argument(
        "--host", default="127.0.0.1", help="address to listen on [127.0.0.1: only this computer]"
    )
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    parser.add_argument(
        "--style", metavar="FILE", help="style file; default: the one in your configuration folder"
    )
    parser.add_argument(
        "--basemap",
        metavar="URL-or-FILE",
        help="MapLibre style (JSON) instead of the bundled map. An address needs a connection to the internet.",
    )
    parser.add_argument(
        "--allow-host",
        action="append",
        default=[],
        type=_host,
        metavar="HOST",
        help="another host from which --basemap may load tiles and fonts, such as '*.example.org'",
    )
    parser.add_argument(
        "--plugins",
        action="append",
        default=[],
        metavar="DIR",
        help="a plugin, or a folder of plugins, besides those in your configuration folder; can be repeated",
    )
    parser.add_argument(
        "--labels-from",
        action="append",
        default=[],
        metavar="DIR",
        help="a label set, or a folder of label sets, besides those in your data folder; new ones go there; can be repeated",
    )
    parser.add_argument(
        "--import-from",
        action="append",
        default=[],
        metavar="DIR",
        help="folder from which the page may import files; can be repeated [your home folder and PATH, if only this "
        "computer can reach the server]",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="never download flights or airspaces, even if the page asks for it; files can still be added",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="begin without the recording, filters and map position of last time, for when what was kept makes trouble",
    )
    parser.set_defaults(run=run)


def _port(text: str) -> int:
    if not (text.isdecimal() and 1 <= int(text) <= 65535):
        raise argparse.ArgumentTypeError("needs a number from 1 to 65535")
    return int(text)


def _host(text: str) -> str:
    if not _HOST.fullmatch(
        text
    ):  # it goes into a security rule, where a space or semicolon would add another one
        raise argparse.ArgumentTypeError("needs a host such as tiles.example.org or *.example.org")
    return text


def run(args: argparse.Namespace) -> int:
    token = os.environ.get(TOKEN_VARIABLE) or secrets.token_urlsafe(24)
    if len(token) < MIN_TOKEN or not re.fullmatch(r"[A-Za-z0-9_.~-]+", token):
        raise ReaderError(
            f"{TOKEN_VARIABLE} needs at least {MIN_TOKEN} characters, only letters, digits and _ . ~ -"
        )
    basemap, hosts = _basemap(args.basemap, args.allow_host)
    last = Last(fresh=args.fresh)
    library = Library(args.paths) if args.paths else _usual_library(last)
    plugins = tuple(_folder("--plugins", folder) for folder in args.plugins)
    only_here = is_only_here(args.host)
    imports = Imports.allowed(library.folder_for_new(), library.folders, only_here, args.import_from)
    listener = _listen(args.host, args.port)
    port = listener.getsockname()[1]
    settings = Settings(
        library=library,
        token=token,
        host=args.host,
        port=port,
        last=last,
        style=Path(args.style).expanduser().absolute() if args.style else None,
        basemap=basemap,
        hosts=hosts,
        plugins=plugins,
        labels=tuple(_folder_for_labels(folder) for folder in args.labels_from),
        imports=imports,
        offline=args.offline,
    )
    origin = f"http://{_shown_host(args.host)}:{port}"
    address = f"{origin}/?token={token}"
    if sys.platform == "win32" and threading.current_thread() is threading.main_thread():
        # Ctrl+Break does what Ctrl+C does. Otherwise it would end the process before anything is cleaned up.
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    try:
        _print_start(library, address, args.host, last.start().place is not None)
        if not args.no_open:
            # Some browsers block until their window is closed. The port is open already, so an early request waits.
            threading.Thread(target=webbrowser.open, args=(address,), daemon=True).start()
        with announced(origin, token, port):
            _run_server(settings, listener)
    except KeyboardInterrupt:  # the usual end, possible as soon as the address is printed
        pass
    print("\nStopped.", file=sys.stderr)
    return 0


def _usual_library(last: Last) -> Library:
    """For a start without a folder: the current one, or if there is no recording in it, those of last time."""
    here = Library(["."])
    if here.has_recordings or in_container():  # in there it is always the same folder
        return here
    there, gone = last.folders()
    last.missing = tuple(gone)
    if gone:
        print(f"Note: not there any more since last time: {_list(gone)}", file=sys.stderr)
    if not there or there == here.folders:
        return here
    print(
        f"Note: there is no recording in the current folder, so this shows the one of last time: {_list(there)}\n"
        "To choose another folder: visualizair serve FOLDER, or for the current one: visualizair serve .",
        file=sys.stderr,
    )
    return Library(there)


def _list(folders: list[Path]) -> str:
    return ", ".join(map(str, folders))


def _folder(option: str, given: str) -> Path:
    folder = Path(given).expanduser().absolute()
    if not folder.is_dir():
        raise ReaderError(f"{option}: {no_folder(folder)}")
    return folder


def _folder_for_labels(given: str) -> Path:
    """It may come later, for example with a cloud drive that is not connected yet."""
    folder = Path(given).expanduser().absolute()
    if not folder.is_dir():
        print(
            f"Note: --labels-from: {no_folder(folder)}. Label sets are found there as soon as it is one.",
            file=sys.stderr,
        )
    return folder


def _run_server(settings: Settings, listener: socket.socket) -> None:
    config = uvicorn.Config(
        create_app(settings),
        loop=_loop(),
        log_level="warning",
        access_log=False,  # it would show the token
        server_header=False,
        proxy_headers=False,
        ws_max_size=65536,
        timeout_graceful_shutdown=2,
    )
    uvicorn.Server(config).run(sockets=[listener])


def _loop() -> str:
    """On Windows, Python before 3.14.11 closes the port for good if a browser gives up a connection before it is accepted
    ("WinError 64"), which happens when the map is dragged. Its other event loop does not."""
    affected = sys.platform == "win32" and sys.version_info < (3, 14, 11)
    return "asyncio:SelectorEventLoop" if affected else "auto"


def _basemap(given: str | None, allowed: list[str]) -> tuple[str | Path | None, tuple[str, ...]]:
    """The style as an address or a file, and the hosts that the page may contact for it."""
    if given is None:
        if allowed:
            raise ReaderError("--allow-host is only useful together with --basemap")
        return None, ()
    if re.match(r"https?://", given):
        own = re.match(r"https?://[^/?#]+", given)[0]
        return given, (_checked_host(own), *allowed)
    file = Path(given).expanduser().absolute()
    try:
        needed = hosts_in(file)
    except (OSError, ValueError) as error:
        raise ReaderError(f"{file} cannot be used as a map style: {error}") from None
    known = {re.sub(r"https?://", "", host) for host in allowed}
    missing = [host for host in needed if not _is_allowed(host, known)]
    if missing:
        flags = " ".join(f"--allow-host {host}" for host in missing)
        print(f"Note: {file.name} loads data from the internet. To allow it, add: {flags}", file=sys.stderr)
    return file, tuple(allowed)


def _checked_host(host: str) -> str:
    if not _HOST.fullmatch(host):
        raise ReaderError(f"--basemap: {host} is not a usable address")
    return host


def _is_allowed(host: str, known: set[str]) -> bool:
    return host in known or any(name.startswith("*.") and host.endswith(name[1:]) for name in known)


def _listen(host: str, port: int | None) -> socket.socket:
    """An open port. Without a wish it is the first free one from ``PORT`` on."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    candidates = [port] if port else range(PORT, PORT + MORE_PORTS)
    for candidate in candidates:
        if sys.platform == "darwin" and _is_answered(family, candidate):
            continue
        listener = socket.socket(family, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":  # there the other option would allow two servers on one port
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if host == "::":  # also for IPv4, which is not usual on Windows: the printed address is 127.0.0.1
                listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            listener.bind((host, candidate))
            listener.listen(128)
            return listener
        except OSError as error:
            listener.close()
            if isinstance(error, socket.gaierror) or error.errno not in _PORT_TAKEN:
                raise ReaderError(f"Cannot listen on {host}, port {candidate}: {error.strerror}") from None
    if port:
        raise ReaderError(f"Port {port} is in use. Choose another one with --port, or leave the option out.")
    raise ReaderError(f"The ports {PORT} to {PORT + MORE_PORTS - 1} are in use. Choose one with --port.")


def _is_answered(family: socket.AddressFamily, port: int) -> bool:
    """Whether a server on this computer has the port. macOS gives 127.0.0.1 and 0.0.0.0 to two servers at the same port, and
    the address that one of them prints leads to the other. A closed port answers at once there."""
    for host in ("127.0.0.1", "::1") if family == socket.AF_INET6 else ("127.0.0.1",):
        with contextlib.suppress(OSError), socket.create_connection((host, port), timeout=0.5):
            return True
    return False


def _shown_host(host: str) -> str:
    """An address for the browser: a server that listens everywhere is reached on this computer."""
    if host in ("0.0.0.0", "::"):
        return "127.0.0.1"
    return f"[{host}]" if ":" in host else host


def _print_start(library: Library, address: str, host: str, goes_on: bool = False) -> None:
    for problem in library.problems:
        print(f"Note: {problem}", file=sys.stderr)
    names = [entry.id for entry in library.entries()]
    if names:
        print(f"Datasets: {', '.join(names)}")
    elif not library.problems:
        print("There is no dataset here yet. The page imports files, and names other ways to get one.")
    # In a container every server listens to all, and the options that started it decide who gets through.
    if not is_only_here(host) and not in_container():
        print(
            "Note: other computers can reach this server. The connection is not encrypted.", file=sys.stderr
        )
    if goes_on:
        print("The page goes on where you stopped. To begin without that, add --fresh.")
    print(f"Open {address}\nCtrl+C ends the server.", flush=True)
