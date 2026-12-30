"""The addresses for sources of recordings, and for the keys that some of them need."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Request
from fastapi import Path as InPath

from . import models
from .downloads import Downloads
from .models import DownloadRequest, EstimateRequest, Job, SourceEstimate, SourcesAnswer

SourceId = Annotated[str, InPath(pattern="^[a-z][a-z0-9_-]*$", max_length=50)]
_WRONG = {422: {"model": models.WrongChoice}}
#: Written by hand, because the body is read by hand.
_KEYS = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "description": "values by the variables of the keys; null deletes one",
                    "additionalProperties": {"type": ["string", "null"]},
                }
            }
        },
    }
}


def download_routes(downloads: Downloads) -> APIRouter:
    api = APIRouter()

    @api.get("/api/sources")
    async def sources(http: Request) -> SourcesAnswer:
        """Who offers recordings, and which keys are set. Their values are never shown."""
        return await downloads.answer(_client(http))

    @api.post("/api/sources/{id}/estimate", responses=_WRONG)
    async def estimate_download(id: SourceId, request: EstimateRequest, http: Request) -> SourceEstimate:
        """What a download would cost. Nothing is sent to anybody."""
        return await downloads.estimate(id, request, http.is_disconnected)

    @api.post("/api/sources/{id}/download", responses=_WRONG)
    async def download(id: SourceId, request: DownloadRequest, http: Request) -> Job:
        """Downloads a recording and imports it. The result is the id of the dataset."""
        return (await downloads.start(id, request, http.is_disconnected)).answer()

    @api.put("/api/keys", status_code=204, openapi_extra=_KEYS)
    async def save_keys(http: Request) -> None:
        """Saves keys on this computer, or deletes them. Only for a page on the computer of the server."""
        await downloads.save_keys(await http.body(), _client(http))

    return api


def _client(http: Request) -> str | None:
    return http.client.host if http.client else None
