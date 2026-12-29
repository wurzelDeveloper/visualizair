"""The addresses for aeronautical data."""

from __future__ import annotations

import asyncio
from typing import Annotated, Literal

import anyio
import anyio.to_thread
from fastapi import APIRouter, Request, Response
from fastapi import Path as InPath
from visualizair.aero import PageTable

from .aeronautics import Aeronautics
from .models import (
    AeroAnswer,
    AeroFetchRequest,
    AeroImportRequest,
    AeroInspection,
    AeroInspectRequest,
    AeroIssue,
    Job,
)
from .plugin_api import ARROW, FIXED

#: Of an id such as "openaip/DE/2026-12-28".
Part = Annotated[str, InPath(pattern="^[A-Za-z0-9_-][A-Za-z0-9_.-]*$", max_length=200)]


def aero_routes(aeronautics: Aeronautics) -> APIRouter:
    api = APIRouter()
    # Not one of the queries: the tracks must not wait for it.
    packing = anyio.CapacityLimiter(1)

    @api.get("/api/aero")
    async def aero() -> AeroAnswer:
        """Who offers data for download, and what is on this computer."""
        return await aeronautics.answer()

    @api.post("/api/aero/fetch")
    async def fetch_aero(request: AeroFetchRequest) -> Job:
        """Downloads countries. One that fails does not stop the others: the job has failed then, and says which."""
        return (await aeronautics.fetch(request)).answer()

    @api.post("/api/aero/inspect")
    async def inspect_aero(request: AeroInspectRequest, http: Request) -> AeroInspection:
        """What the files are, and what only the user can know. Nothing is stored."""
        return AeroInspection(**await aeronautics.inspect(request, http.is_disconnected))

    @api.post("/api/aero/import")
    async def import_aero(request: AeroImportRequest) -> Job:
        """Stores files of the user as a set."""
        return (await aeronautics.add(request)).answer()

    @api.delete("/api/aero/sets/{source}/{country}/{date}", status_code=204)
    async def remove_aero(source: Part, country: Part, date: Part) -> None:
        await aeronautics.remove(f"{source}/{country}/{date}")

    @api.get("/api/aero/sets/{source}/{country}/{date}/issues")
    async def aero_issues(source: Part, country: Part, date: Part) -> list[AeroIssue]:
        """What the import could not use, or had to change."""
        return await asyncio.to_thread(aeronautics.issues, f"{source}/{country}/{date}")

    @api.get("/api/aero/sets/{source}/{country}/{date}/{table}.arrow", response_class=Response)
    async def aero_table(
        source: Part,
        country: Part,
        date: Part,
        table: PageTable,
        request: Request,
        v: str | None = None,
    ) -> Response:
        """A table for the map. With the version of the set as ``v`` the browser can keep it."""
        found = await asyncio.to_thread(aeronautics.find, f"{source}/{country}/{date}")
        version = found.answer()["version"]
        headers = {"etag": f'"{version}-{table}"', "cache-control": "private, no-cache"}
        if v == version:
            headers["cache-control"] = FIXED
        return await _arrow(request, headers, lambda: aeronautics.table(found, table))

    @api.get("/api/aero/{places}.arrow", response_class=Response)
    async def aero_places(places: Literal["airports", "runways"], request: Request) -> Response:
        """The lists of the world that come with the program."""
        version = await asyncio.to_thread(aeronautics.places_version, places)
        headers = {"etag": f'"{version}-{places}"', "cache-control": "private, no-cache"}
        return await _arrow(request, headers, lambda: aeronautics.places(places, version))

    async def _arrow(request: Request, headers: dict[str, str], work) -> Response:
        if headers["etag"] in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        content = await anyio.to_thread.run_sync(work, limiter=packing)
        return Response(memoryview(content), media_type=ARROW, headers=headers)

    return api
