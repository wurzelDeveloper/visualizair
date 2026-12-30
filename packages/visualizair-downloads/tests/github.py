"""A small GitHub on this computer, with invented recordings and all the faults that a download can have."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote


def archive(day_start: int, aircraft: int = 3, source: str = "adsb_icao") -> bytes:
    """A day as readsb writes it: invented aircraft that fly eastwards from 10 degrees east, 1 degree apart."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for number in range(aircraft):
            address = f"d{number:05x}"
            trace = [
                [
                    36_000 + 10 * i,
                    50 + number,
                    10 + 0.02 * i,
                    30_000,
                    420,
                    90,
                    0,
                    0,
                    None,
                    source,
                    30_500,
                ]
                + [None, None, None]
                for i in range(60)
            ]
            text = json.dumps({"icao": address, "timestamp": day_start, "trace": trace})
            data = gzip.compress(text.encode(), 1)
            info = tarfile.TarInfo(f"./traces/{address[-2:]}/trace_full_{address}.json")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class GitHub(ThreadingHTTPServer):
    """Paths begin with the name of the real server. ``asked`` collects them, with the first byte that was asked for."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.files: dict[str, bytes] = {}
        self.asked: list[tuple[str, int]] = []
        self.agents: set[str | None] = set()
        #: One entry is used up per answer to a download: a status, or the number of bytes after which it breaks.
        self.faults: list[tuple[str, int]] = []
        self.continues = True
        self.limited = False
        self.redirect: str | None = None
        #: Headers of downloads that are others than they should be. None: the header is missing.
        self.headers: dict[str, str | None] = {}
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()

    def handle_error(self, request, client_address) -> None:
        """A client that hangs up in the middle is what some tests are about."""

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def release(self, tag: str, *parts: bytes, repository: str = "", digest: bool = True) -> None:
        """Publish a day, in one or more files."""
        repository = f"adsblol/globe_history_{repository or tag[1:5]}"
        assets = []
        for i, data in enumerate(parts):
            name = f"{tag}.tar" if len(parts) == 1 else f"{tag}.tar.a{chr(97 + i)}"
            path = f"github.com/{repository}/releases/download/{tag}/{name}"
            self.files[path] = data
            sha256 = f"sha256:{hashlib.sha256(data).hexdigest()}" if digest else None
            assets.append(
                {"name": name, "size": len(data), "digest": sha256, "browser_download_url": f"https://{path}"}
            )
        assets.append(
            {"name": "notes.txt", "size": 1, "digest": None, "browser_download_url": "https://github.com/x"}
        )
        api = f"api.github.com/repos/{repository}"
        self.files[f"{api}/releases/tags/{tag}"] = json.dumps({"assets": assets}).encode()
        prefix = f"{api}/git/matching-refs/tags/{tag[:11]}-"
        tags = json.loads(self.files.get(prefix, b"[]"))
        self.files[prefix] = json.dumps([*tags, {"ref": f"refs/tags/{tag}"}]).encode()

    def downloads(self) -> list[int]:
        """The first byte of every download that was asked for."""
        return [first for path, first in self.asked if "/releases/download/" in path]


class _Handler(BaseHTTPRequestHandler):
    server: GitHub

    def do_GET(self) -> None:
        server, path = self.server, self.path.removeprefix("/")
        begin, _, end = (self.headers["Range"] or "bytes=0-").removeprefix("bytes=").partition("-")
        first, part = int(begin), "Range" in self.headers
        server.asked.append((path, first))
        server.agents.add(self.headers["User-Agent"])
        if server.limited:
            return self._send(403, b"{}", {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"})
        if path not in server.files:
            # Like GitHub: a repository without such a tag answers with an empty list.
            if "matching-refs" in path and any(
                key.startswith(path.split("/git/")[0]) for key in server.files
            ):
                return self._send(200, b"[]")
            return self._send(404, b"{}")
        data = server.files[path]
        if "/releases/download/" not in path:
            return self._send(200, data)
        if server.redirect:
            return self._send(302, b"", {"Location": server.redirect.format(path=quote(path))})
        kind, value = server.faults.pop(0) if server.faults else ("", 0)
        if kind == "status":
            return self._send(value, b"")
        if part and server.continues:
            last = min(int(end), len(data) - 1) if end else len(data) - 1
            headers = {"Content-Range": f"bytes {first}-{last}/{len(data)}"} | server.headers
            return self._send(206, data[first : last + 1], headers, value if kind == "break" else None)
        self._send(200, data, {}, value if kind == "break" else None)

    def _send(self, status: int, data: bytes, headers: dict | None = None, broken: int | None = None) -> None:
        self.send_response(status)
        for name, value in {"Content-Length": str(len(data)), **(headers or {})}.items():
            if value is not None:
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data[:broken])

    def log_message(self, *_) -> None:
        pass
