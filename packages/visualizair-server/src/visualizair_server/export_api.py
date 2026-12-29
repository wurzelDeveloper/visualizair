"""The addresses for exports of recordings."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi import Path as InPath
from fastapi.responses import FileResponse

from .exports import Exports
from .models import ExportPreview, ExportRequest, Job
from .plugin_api import MAX_REQUEST

ExportId = Annotated[str, InPath(pattern="^[0-9a-f]{32}$")]


def export_routes(exports: Exports) -> APIRouter:
    api = APIRouter()

    @api.post("/api/datasets/{ds}/exports/preview", max_body_size=MAX_REQUEST)
    async def preview_export(ds: str, request: ExportRequest, http: Request) -> ExportPreview:
        """How much an export would contain, and what may be done with it. Nothing is written."""
        return await exports.preview(ds, request, http.is_disconnected)

    @api.post("/api/datasets/{ds}/exports", max_body_size=MAX_REQUEST)
    async def export(ds: str, request: ExportRequest) -> Job:
        """Puts the flights and positions that pass the filters into files. The result is the id of a zip file."""
        return (await exports.start(ds, request)).answer()

    @api.get("/api/exports/{id}.zip", response_class=FileResponse)
    async def export_file(id: ExportId) -> Response:
        """The finished file. It is kept for a day at most, and not longer than the server runs."""
        found = await asyncio.to_thread(exports.find, id)
        if found is None:
            raise HTTPException(404, "This export is no longer stored. Export it again.")
        headers = {"cache-control": "no-store"}
        return FileResponse(found.path, media_type="application/zip", filename=found.name, headers=headers)

    # The page asks for the size, and whether the file is still there, before it lets the browser fetch it.
    api.add_api_route("/api/exports/{id}.zip", export_file, methods=["HEAD"], include_in_schema=False)
    return api
