"""The built page, and two plain ones for when it cannot be shown."""

from __future__ import annotations

from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import HTMLResponse, Response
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
and changes with every start of the server.</p>
<p>If you have just followed a link here, reload this page once.</p>""",
)
MISSING_PAGE = _page(
    "The page is not built",
    """<p>The server works, but this copy of it does not contain the page. In the source folder, run:</p>
<pre>npm install\nnpm run build</pre>
<p>Then reload. The data is available already, for example at <a href="/api/datasets">/api/datasets</a>.</p>""",
)


class Page(StaticFiles):
    def __init__(self, folder: Path = STATIC):
        super().__init__(directory=folder, html=True, check_dir=False)
        self._index = folder / "index.html"

    async def check_config(self) -> None:
        """Nothing: the page may be built while the server runs."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if not self._index.is_file():
            if path in (".", "index.html"):
                return HTMLResponse(MISSING_PAGE)
            raise HTTPException(404)
        response = await super().get_response(path, scope)
        # The build gives these files a new name whenever they change.
        fixed = path.startswith("assets/")
        response.headers["cache-control"] = "public, max-age=31536000, immutable" if fixed else "no-cache"
        return response
