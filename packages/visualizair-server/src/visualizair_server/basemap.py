"""The bundled background map: compressed files made by ``scripts/build_basemap.py``."""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response

FOLDER = Path(__file__).parent / "basemap"
_TYPES = {".geojson": "application/geo+json", ".pbf": "application/x-protobuf"}


class Basemap:
    def __init__(self, folder: Path = FOLDER):
        #: Address -> file. Only these can be asked for, whatever the address looks like.
        self._files = {
            file.relative_to(folder).as_posix().removesuffix(".gz"): file for file in folder.rglob("*.gz")
        }

    async def answer(self, request: Request) -> Response:
        path = request.path_params["path"]
        file = self._files.get(path)
        if file is None:
            raise HTTPException(404, f"The bundled map has no file {path}")
        info = file.stat()
        etag = f'"{info.st_mtime_ns:x}-{info.st_size:x}"'
        headers = {"etag": etag, "cache-control": "no-cache", "vary": "Accept-Encoding"}
        if etag in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        content = file.read_bytes()
        if "gzip" in request.headers.get("accept-encoding", ""):
            headers["content-encoding"] = "gzip"
        else:
            content = gzip.decompress(content)
        return Response(content, headers=headers, media_type=_TYPES[Path(path).suffix])


def hosts_in(style: Path) -> list[str]:
    """The hosts from which a MapLibre style loads data. Raises ``ValueError`` if it is not one."""
    content = json.loads(style.read_bytes())
    if not isinstance(content, dict) or not isinstance(content.get("layers"), list):
        raise ValueError("it is not a MapLibre style")
    texts = []
    left = [content]
    while left:
        value = left.pop()
        if isinstance(value, str):
            texts.append(value)
        elif isinstance(value, dict | list):
            left += value.values() if isinstance(value, dict) else value
    hosts = {match[1] for text in texts if (match := re.match(r"https?://([^/?#{}]+)", text))}
    return sorted(hosts)
