"""The built page, and two plain ones for when it cannot be shown."""

from __future__ import annotations

import base64
import hashlib
import mimetypes
import re
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, HTMLResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

#: Where ``npm run build`` puts the page.
STATIC = Path(__file__).parent / "static"


def _page(title: str, text: str) -> str:
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{title} - visualizAIR</title><h1>{title}</h1>{text}</html>
"""


LOCKED_PAGE = _page(
    "This address needs a token",
    """<p>Open the complete address that <code>visualizair serve</code> printed. It ends with <code>?token=...</code>
and changes with every start of the server. For a container, <code>docker logs</code> shows it.</p>
<p>If you have just followed a link here, reload this page once.</p>""",
)
MISSING_PAGE = _page(
    "The page is not built",
    """<p>The server works, but this copy of it does not contain the page. In the source folder, run:</p>
<pre>npm ci\nnpm run build</pre>
<p>Then reload. The data is available already, for example at <a href="/api/datasets">/api/datasets</a>.</p>""",
)


#: Only what Python itself brings, and what a page needs besides. On Windows other programs can change what
#: ``mimetypes.guess_type`` says, and a browser refuses a script that is called a text.
_TYPES = mimetypes.MimeTypes()
for _ending, _type in {
    **{".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json"},
    **{".map": "application/json", ".wasm": "application/wasm", ".svg": "image/svg+xml"},
    **{".webp": "image/webp", ".avif": "image/avif", ".ico": "image/x-icon"},
    **{".woff": "font/woff", ".woff2": "font/woff2", ".geojson": "application/geo+json", ".ts": "text/plain"},
}.items():
    _TYPES.add_type(_type, _ending)


def content_type(name: str) -> str:
    """Of a file of the page or of a plugin."""
    found = _TYPES.guess_type(name)[0] or "application/octet-stream"
    return f"{found}; charset=utf-8" if found.startswith("text/") else found


#: The only script inside the page: where the shared modules are that the page and all plugins use.
_IMPORT_MAP = re.compile(rb"""<script[^>]*\btype=["']?importmap["']?[^>]*>(.*?)</script>""", re.DOTALL)


class Page(StaticFiles):
    def __init__(self, folder: Path = STATIC):
        super().__init__(directory=folder, html=True, check_dir=False)
        self._index = folder / "index.html"
        self._hashes: tuple[object, tuple[str, ...]] = (None, ())

    def inline_scripts(self) -> tuple[str, ...]:
        """The hash of the import map as the security rules of a page name it; empty if there is none."""
        try:
            info = self._index.stat()
            state = (info.st_mtime_ns, info.st_size, info.st_ino)
            if self._hashes[0] != state:  # the page may be built again while the server runs
                texts = _IMPORT_MAP.findall(self._index.read_bytes())
                self._hashes = state, tuple(_hash(text) for text in texts)
        except OSError:
            return ()
        return self._hashes[1]

    async def check_config(self) -> None:
        """Nothing: the page may be built while the server runs."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if not self._index.is_file():
            if path in (".", "index.html"):
                return HTMLResponse(MISSING_PAGE)
            raise HTTPException(404)
        response = await super().get_response(path, scope)
        if isinstance(response, FileResponse):
            response.headers["content-type"] = content_type(Path(response.path).name)
        # The build gives these files a new name whenever they change.
        fixed = Path(path).parts[:1] == ("assets",)  # on Windows it comes with backslashes
        response.headers["cache-control"] = "public, max-age=31536000, immutable" if fixed else "no-cache"
        return response


def _hash(script: bytes) -> str:
    text = script.replace(b"\r\n", b"\n")  # as the browser reads it
    return f"sha256-{base64.b64encode(hashlib.sha256(text).digest()).decode()}"
