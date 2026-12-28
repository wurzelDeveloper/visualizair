"""The addresses for plugins, analyses, attributes of flights, results and imports."""

from __future__ import annotations

import asyncio
import mimetypes
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
import anyio.to_thread
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi import Path as InPath
from fastapi.responses import FileResponse

from .catalog import Catalog
from .imports import Imports
from .jobs import Jobs, Question
from .library import Library
from .models import (
    AnalysisRequest,
    AttributesRequest,
    FolderAnswer,
    ImportRequest,
    InspectionAnswer,
    Job,
    PluginsAnswer,
    ResultInfo,
    ShowRequest,
)
from .results import Results

ARROW = "application/vnd.apache.arrow.stream"
#: One bit per flight, as text: enough for 18 million flights.
MAX_REQUEST = 4 * 1024 * 1024
_TYPES = {"arrow": ARROW, "csv": "text/csv; charset=utf-8", "parquet": "application/vnd.apache.parquet"}
FIXED = "private, max-age=31536000, immutable"

ResultId = Annotated[str, InPath(pattern="^([0-9a-f]{32}|[0-9a-f]{64})$")]


def plugin_routes(
    library: Library,
    catalog: Catalog,
    jobs: Jobs,
    results: Results,
    imports: Imports,
    tell: Callable[[dict[str, Any]], None],
) -> APIRouter:
    api = APIRouter()
    exports = anyio.CapacityLimiter(1)

    @api.get("/api/plugins")
    async def plugins() -> PluginsAnswer:
        """All plugins, and what is wrong with those that cannot be used."""
        found = await catalog.current()
        return PluginsAnswer(plugins=found["plugins"], problems=found["problems"])

    @api.get("/api/plugins/{plugin}/web/{version}/{path:path}", response_class=Response)
    async def plugin_file(plugin: str, version: str, path: str) -> Response:
        """A file from the folder ``web`` of a plugin. The version is part of the address, so the page can keep it."""
        found = await catalog.file(plugin, version, path)
        if found is None:
            raise HTTPException(404, f"The plugin {plugin!r} has no file {path!r} in this version")
        file, is_this_version = found
        content = await asyncio.to_thread(file.read_bytes)
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if file.suffix in (".js", ".mjs"):  # on Windows, other programs can change what mimetypes says
            kind = "text/javascript"
        headers = {"cache-control": FIXED if is_this_version else "no-store"}
        return Response(content, media_type=kind, headers=headers)

    @api.post("/api/analyses/{plugin}/{analysis}", max_body_size=MAX_REQUEST)
    async def analyse(plugin: str, analysis: str, request: AnalysisRequest) -> Job:
        """Starts an analysis. If its result is stored, the job is done at once."""
        name = f"{plugin}.{analysis}"
        question = Question("analysis", name, request.dataset, request.params, request.scope)
        return (await jobs.calculate(question)).answer()

    @api.post("/api/attributes/{plugin}/{attributes}")
    async def calculate_attributes(plugin: str, attributes: str, request: AttributesRequest) -> Job:
        """Calculates values of flights to filter by. The result has one table, and it is complete for the page too."""
        question = Question("attributes", f"{plugin}.{attributes}", request.dataset)
        return (await jobs.calculate(question)).answer()

    @api.get("/api/jobs")
    async def all_jobs() -> list[Job]:
        """The newest first."""
        return [job.answer() for job in jobs.all()]

    @api.get("/api/jobs/{id}")
    async def job(id: str) -> Job:
        return jobs.get(id).answer()

    @api.delete("/api/jobs/{id}")
    async def cancel_job(id: str) -> Job:
        """Asks the job to stop. When it has stopped, its state is "cancelled"."""
        found = jobs.get(id)
        jobs.cancel(found)
        return found.answer()

    async def result_info(id: str) -> ResultInfo:
        info = await asyncio.to_thread(results.find, id)
        if info is None:
            raise HTTPException(404, "This result is no longer stored. Run the analysis again.")
        return info

    @api.get("/api/results/{id}")
    async def result(id: ResultId) -> ResultInfo:
        return await result_info(id)

    @api.get("/api/results/{id}/tables/{table}.{kind}", response_class=FileResponse)
    async def result_table(id: ResultId, table: str, kind: Literal["arrow", "csv", "parquet"]) -> Response:
        """A table: Arrow with at most 2,000,000 rows for the page; CSV and Parquet are complete."""
        info = await result_info(id)
        file = await anyio.to_thread.run_sync(lambda: results.table(id, table, kind), limiter=exports)
        if file is None:
            raise HTTPException(404, f"The result has no table {table!r}")
        name = None if kind == "arrow" else f"{info.analysis}-{table}.{kind}"
        return _file(file, _TYPES[kind], name)

    @api.get("/api/results/{id}/charts/{number}.png", response_class=FileResponse)
    async def result_chart(id: ResultId, number: Annotated[int, InPath(ge=0, le=9999)]) -> Response:
        """A chart that is an image. The number is its place in ``charts``."""
        await result_info(id)
        file = await asyncio.to_thread(results.chart, id, number)
        if file is None:
            raise HTTPException(404, f"The result has no image {number}")
        return _file(file, "image/png")

    @api.post("/api/results/{id}/show", status_code=204)
    async def show_result(id: ResultId, request: ShowRequest) -> None:
        """Asks the open pages to show a result that a notebook has stored."""
        await result_info(id)
        found = await asyncio.to_thread(library.at, request.dataset)
        if found is None:
            raise HTTPException(404, f"This server does not show the dataset {request.dataset}")
        await asyncio.to_thread(results.adopt, id, found.id, found.version)
        tell({"type": "result", "id": id})

    @api.get("/api/files")
    async def files(path: str | None = None) -> FolderAnswer:
        """The files and folders in a folder, for choosing what to import. Without a path, the first of them."""
        return await asyncio.to_thread(imports.listing, path)

    @api.post("/api/imports/inspect")
    async def inspect(request: ImportRequest, http: Request) -> InspectionAnswer:
        """What the files are, and what only the user can know. Nothing is written."""
        return await jobs.inspect(request, http.is_disconnected)

    @api.post("/api/imports")
    async def import_files(request: ImportRequest) -> Job:
        """Imports files into a new dataset."""
        return (await jobs.import_files(request)).answer()

    return api


def _file(file: Path, kind: str, download: str | None = None) -> Response:
    # The browser does not keep it: that would be a second copy of what is on the same disk already.
    headers = {"cache-control": "no-store"}
    return FileResponse(file, media_type=kind, filename=download, headers=headers)
