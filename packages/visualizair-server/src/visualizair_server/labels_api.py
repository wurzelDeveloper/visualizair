"""The addresses for labels of flights."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Annotated, Any, TypeVar

import anyio
import anyio.to_thread
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi import Path as InPath
from visualizair import render

from .imports import Refused
from .labels import REPLACED, Labels
from .library import Entry, Library
from .models import (
    ChangedLabelColumn,
    FlightLabels,
    LabelChange,
    LabelPerson,
    LabelsAnswer,
    LabelSetInfo,
    LabelSetRequest,
    LabelSummary,
    NewLabel,
    NewLabelColumn,
)
from .plugin_api import ARROW

#: Requests about labels at the same time. They have places of their own, so that no label waits for a map that is dragged.
PARALLEL = 4
T = TypeVar("T")

FlightId = Annotated[int, InPath(ge=0, le=2**53)]


def label_routes(labels: Labels, library: Library) -> APIRouter:
    api = APIRouter()
    limiter = anyio.CapacityLimiter(PARALLEL)

    async def work(what: Callable[[], T]) -> T:
        return await anyio.to_thread.run_sync(what, limiter=limiter)

    async def answer(what: Callable[[], dict[str, Any]]) -> Response:
        """Not checked against the model, for speed; the tests do that. In ASCII, because the name of a folder can have
        bytes that are no letters."""
        content = await work(lambda: json.dumps(what(), allow_nan=False))
        return Response(content, media_type="application/json", headers={"cache-control": "no-store"})

    def recording(ds: str, version: str | None = None) -> Entry:
        found = library.get(ds)
        if found is None:
            raise HTTPException(404, f"There is no dataset {ds!r}")
        if version is not None and version != found.version:
            raise Refused(409, REPLACED, "version")
        return found

    @api.get("/api/labels", response_model=LabelsAnswer)
    async def label_sets() -> Response:
        """All label sets with their columns, and who labels."""
        return await answer(labels.overview)

    @api.post("/api/labels", response_model=LabelSetInfo)
    async def create_label_set(request: LabelSetRequest) -> Response:
        return await answer(lambda: labels.create(request.title, request.by))

    @api.put("/api/labels/me", response_model=LabelPerson)
    async def set_label_person(request: LabelPerson) -> Response:
        """The short name that new pages, commands and Python propose."""
        return await answer(lambda: labels.set_me(request.name))

    @api.post("/api/labels/{set}/columns", response_model=LabelSetInfo)
    async def add_label_column(set: str, request: NewLabelColumn) -> Response:
        return await answer(lambda: labels.add_column(set, request))

    @api.put("/api/labels/{set}/columns/{column}", response_model=LabelSetInfo)
    async def change_label_column(set: str, column: str, request: ChangedLabelColumn) -> Response:
        return await answer(lambda: labels.change_column(set, column, request))

    @api.get("/api/datasets/{ds}/labels/{set}/{column}.arrow", response_class=Response)
    async def label_table(ds: str, set: str, column: str, request: Request) -> Response:
        """What counts for each flight: one row per labelled flight, of ``choices`` one per value."""
        found = recording(ds)
        known = request.headers.get("if-none-match", "")

        def headers(version: str) -> dict[str, str]:
            return {
                "etag": f'"{found.version}-{version}-{hashlib.sha256(column.encode()).hexdigest()[:16]}"',
                "cache-control": "private, no-cache",
                "x-dataset-version": found.version,
                "x-labels-version": version,
            }

        def read() -> Response:
            now = headers(labels.version(set, column))
            if now["etag"] in known:
                return Response(status_code=304, headers=now)
            table = labels.table(set, column, found)
            content = memoryview(render.to_ipc(table.batch))
            return Response(content, media_type=ARROW, headers=headers(table.version))

        return await work(read)

    @api.post("/api/datasets/{ds}/labels/{set}", response_model=LabelChange)
    async def label_flights(ds: str, set: str, request: NewLabel) -> Response:
        """Says something about flights. When the answer comes, it is on the disk."""
        found = recording(ds, request.version)
        return await answer(lambda: labels.add(set, found, request))

    @api.get("/api/datasets/{ds}/labels/{set}/summary", response_model=LabelSummary)
    async def label_summary(ds: str, set: str) -> Response:
        """Which labels find no flight of this recording, or not for sure."""
        found = recording(ds)
        return await answer(lambda: labels.summary(set, found))

    @api.get("/api/datasets/{ds}/flights/{flight_id}/labels/{set}", response_model=FlightLabels)
    async def labels_of_flight(ds: str, flight_id: FlightId, set: str, version: str) -> Response:
        """Everything that was ever said about one flight. ``version`` is that of the recording."""
        found = recording(ds, version)
        return await answer(lambda: labels.history(set, found, flight_id))

    return api
