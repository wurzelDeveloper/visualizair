"""Tells notebooks on this computer that a server runs, so that they can show a result in its pages."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager

from visualizair.plugins import servers_folder


@contextmanager
def announced(address: str, token: str, port: int) -> Iterator[None]:
    """Only the user can read the file: whoever has the token can use the server."""
    file = servers_folder() / f"{port}.json"
    content = json.dumps({"address": address, "token": token, "pid": os.getpid()})
    try:
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, new = tempfile.mkstemp(dir=file.parent)  # with the rights 600 from the beginning
        with os.fdopen(handle, "w") as stream:
            stream.write(content)
        os.replace(new, file)
    except OSError:  # a read-only home folder is no reason not to show the map
        yield
        return
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            if file.read_text() == content:
                file.unlink()
