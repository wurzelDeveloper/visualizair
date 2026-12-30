"""Keeps other people and other websites out. Every request passes here first.

Any website that is open in the same browser can send requests to this server, and a website can even give its own
name the address 127.0.0.1. So three things are checked: the name under which the server is addressed (``Host``), a
secret token, and for everything that is more than reading where the request comes from (``Origin``).
"""

from __future__ import annotations

import hmac
import ipaddress
import json
from collections.abc import Callable
from urllib.parse import parse_qsl, urlencode

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .pages import LOCKED_PAGE

_PAGE = ("/", "/index.html")


class Guard:
    def __init__(
        self,
        app: ASGIApp,
        token: str,
        host: str,
        port: int,
        hosts: tuple[str, ...] = (),
        inline_scripts: Callable[[], tuple[str, ...]] = tuple,
    ):
        """``host`` is the address the server listens on; ``hosts`` are those the page may load map data from.

        ``inline_scripts`` gives the hashes of the scripts inside the page that may run.
        """
        self._app = app
        self._token = token.encode()
        self._port = port
        self._names = {"localhost", host.lower()} - {"0.0.0.0", "::"}
        self._only_here = is_only_here(host)
        self._hosts = hosts
        self._inline_scripts = inline_scripts
        self._headers = {
            "content-security-policy": _content_rules(hosts),
            "x-content-type-options": "nosniff",
            "referrer-policy": "no-referrer",
            "cross-origin-resource-policy": "same-origin",
            "cross-origin-opener-policy": "same-origin",
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        refusal = self._refusal(scope)
        if scope["type"] == "websocket":
            if refusal:
                await receive()
                await send(
                    {"type": "websocket.close", "code": 1008}
                )  # before accepting: the browser sees 403
            else:
                await self._app(scope, receive, send)
            return

        async def send_with_rules(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._headers.items():
                    headers[name] = value
                if scope["path"] in _PAGE:
                    headers["content-security-policy"] = _content_rules(self._hosts, self._inline_scripts())
            await send(message)

        if refusal:
            await refusal(scope, receive, send_with_rules)
        else:
            await self._app(scope, receive, send_with_rules)

    def _refusal(self, scope: Scope) -> Response | None:
        """The answer to a request that must not go further. For a WebSocket only its presence matters."""
        headers = Headers(scope=scope)
        host = headers.get("host", "")
        if not self._is_own_name(host):
            return _problem(403, "This server does not answer under this name. Use the address it printed.")
        bearer = self._is_token(headers.get("authorization", "").removeprefix("Bearer "))
        reads_only = scope["type"] == "http" and scope["method"] in ("GET", "HEAD")
        origin = headers.get("origin")
        # Browsers always send an origin here. Programs do not, but they have to show the token itself.
        if not reads_only and not (bearer if origin is None else origin.lower() == f"http://{host.lower()}"):
            return _problem(403, "This request comes from another website and was refused.")
        known = bearer or self._is_token(self._cookie_value(headers, self._cookie(host)))
        path = scope["path"]
        if path in _PAGE:
            query = parse_qsl(scope["query_string"].decode("latin-1"), keep_blank_values=True)
            given = [value for name, value in query if name == "token"]
            if given and self._is_token(given[0]):
                return self._welcome([pair for pair in query if pair[0] != "token"], self._cookie(host))
            return None if known else HTMLResponse(LOCKED_PAGE, 401)
        # The program files of the page and the bundled map are the same for everyone. Data is below /api only.
        if known or not (path == "/api" or path.startswith("/api/")):
            return None
        return _problem(401, "Not signed in. Open the address that 'visualizair serve' printed.")

    def _cookie(self, host: str) -> str:
        """Browsers do not tell ports apart, so the name of the cookie does: of the port that the browser uses, because
        two containers can both have 8765 inside."""
        port = host.rpartition(":")[2]
        return f"visualizair-{port if port.isdecimal() else self._port}"

    def _welcome(self, query: list[tuple[str, str]], cookie: str) -> Response:
        """Exchange the token in the address for a cookie, so that it does not stay in the address bar."""
        response = RedirectResponse("/" + (f"?{urlencode(query)}" if query else ""), 303)
        response.set_cookie(cookie, self._token.decode(), httponly=True, samesite="strict", path="/")
        response.headers["cache-control"] = "no-store"
        return response

    def _is_own_name(self, host: str) -> bool:
        """An address in numbers is safe: only names can be pointed at this computer by someone else."""
        name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        name = name.lower().removeprefix("[").removesuffix("]")
        if name in self._names:
            return True
        try:
            address = ipaddress.ip_address(name)
        except ValueError:
            return False
        return address.is_loopback or not self._only_here

    def _is_token(self, value: str) -> bool:
        return hmac.compare_digest(value.encode("utf-8", "replace"), self._token)

    @staticmethod
    def _cookie_value(headers: Headers, wanted: str) -> str:
        """Read by hand: ``http.cookies`` gives up at the first cookie it does not understand, and the cookies of all
        programs on this computer arrive here, because browsers do not tell ports apart."""
        for cookie in headers.get("cookie", "").split(";"):
            name, _, value = cookie.strip().partition("=")
            if name == wanted:
                return value
        return ""


def is_only_here(host: str) -> bool:
    """Whether a server that listens to this address can be reached from this computer only."""
    return host in ("localhost", "127.0.0.1", "::1")


def _content_rules(hosts: tuple[str, ...], inline_scripts: tuple[str, ...] = ()) -> str:
    """What the page may load. Only map data can come from elsewhere, and only from hosts the user has named."""
    others = "".join(f" {host if '://' in host else f'https://{host}'}" for host in hosts)
    return "; ".join(
        [
            "default-src 'none'",
            " ".join(["script-src 'self'", *(f"'{hash}'" for hash in inline_scripts)]),
            "worker-src 'self' blob:",  # MapLibre
            "style-src 'self'",
            "font-src 'self'",
            f"img-src 'self' data: blob:{others}",
            f"connect-src 'self'{others}",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        ]
    )


def _problem(status: int, detail: str) -> Response:
    return Response(json.dumps({"detail": detail}), status, media_type="application/json")
