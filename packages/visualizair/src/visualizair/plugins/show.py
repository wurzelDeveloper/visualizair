"""``result.show()``: hand a result to a page that is open on this computer."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .errors import PluginError
from .folders import results_folder, servers_folder

if TYPE_CHECKING:
    from .result import Result

_START = "Start one with: visualizair serve FOLDER"


def show(result: Result) -> None:
    dataset = result.origin.get("path")
    if not dataset:
        raise PluginError("Only a result of vz.run can be shown, because the page has to know its dataset.")
    servers = running_servers()
    if not servers:
        raise PluginError(f"No visualizair server is running on this computer. {_START}")
    id = uuid.uuid4().hex
    result.save(results_folder() / id, {"id": id, "dataset": Path(dataset).name})
    refusals = []
    for server in servers:
        try:
            _ask(server, f"/api/results/{id}/show", {"dataset": dataset})
            return
        except HTTPError as error:
            refusals.append(_reason(error))
        except (URLError, OSError, ValueError):  # it was killed and could not remove its file
            continue
    if refusals:
        raise PluginError(f"The server cannot show this result: {refusals[0]}")
    raise PluginError(f"No visualizair server answers on this computer. {_START}")


def running_servers() -> list[dict[str, Any]]:
    """Address and token of each server, the one started last first."""
    found = []
    for file in servers_folder().glob("*.json"):
        try:
            server = json.loads(file.read_text(encoding="utf-8"))
            found.append((file.stat().st_mtime, {"address": server["address"], "token": server["token"]}))
        except (OSError, ValueError, KeyError, TypeError):  # it is just being written or removed
            continue
    return [server for _, server in sorted(found, key=lambda entry: -entry[0])]


def _ask(server: dict[str, Any], path: str, body: dict[str, Any]) -> None:
    request = Request(
        server["address"].rstrip("/") + path,
        json.dumps(body).encode(),
        {"authorization": f"Bearer {server['token']}", "content-type": "application/json"},
        method="POST",
    )
    # Without the proxy of the system, which cannot reach this computer and must not get the token.
    with build_opener(ProxyHandler({})).open(request, timeout=10) as answer:
        answer.read()


def _reason(error: HTTPError) -> str:
    try:
        return str(json.loads(error.read())["detail"])
    except (OSError, ValueError, KeyError, TypeError):
        return f"it answered {error.code}"
