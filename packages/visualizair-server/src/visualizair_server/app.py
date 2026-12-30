"""The HTTP interface. ``web/sdk/src/api.gen.ts`` is generated from it with ``scripts/api_types.py``."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, TypeVar

import anyio
import anyio.to_thread
import duckdb
import pyarrow as pa
from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi import Path as InPath
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send
from visualizair import aero, render, style
from visualizair.labels import NotSaved
from visualizair.sources.base import ReaderError

from . import __version__
from .aero_api import aero_routes
from .aeronautics import Aeronautics
from .basemap import Basemap
from .catalog import Catalog
from .container import example_command, in_container
from .download_api import download_routes
from .downloads import Downloads
from .events import Events, watch
from .export_api import export_routes
from .exports import ExportFiles, Exports
from .guard import Guard, is_only_here
from .imports import Imports, Refused, WrongChoice
from .jobs import Jobs
from .labels import Labels, status_of
from .labels_api import label_routes
from .last import Last
from .library import Entry, Library
from .models import (
    AreaSearch,
    BasemapConfig,
    DatasetDetail,
    DatasetSummary,
    FoundFlights,
    ImportSettings,
    LastOpened,
    LastView,
    Level,
    Problem,
    SavedView,
    ServerConfig,
    StyleAnswer,
)
from .pages import Page
from .plugin_api import ARROW, plugin_routes
from .results import Results
from .sessions import BadName, Sessions
from .workers import Workers

#: Queries at the same time. The others wait; each of them uses several threads already.
PARALLEL_QUERIES = 4
MAX_BODY = 1024 * 1024
T = TypeVar("T")


@dataclass(frozen=True)
class Settings:
    library: Library
    token: str
    host: str = "127.0.0.1"
    port: int = 8765
    #: None: the file in the user's configuration folder, if there is one.
    style: Path | None = None
    #: An address, a file, or None for the bundled map.
    basemap: str | Path | None = None
    #: Hosts from which the page may load map data.
    hosts: tuple[str, ...] = ()
    sessions: Sessions = field(default_factory=Sessions)
    last: Last = field(default_factory=Last)
    #: Folders with plugins, besides those that are always looked at.
    plugins: tuple[Path, ...] = ()
    #: Folders with label sets, besides the user's own and those of VISUALIZAIR_LABELS.
    labels: tuple[Path, ...] = ()
    imports: Imports = Imports(None, (), "Importing is not set up.")
    results: Results = field(default_factory=Results)
    exports: ExportFiles = field(default_factory=ExportFiles)
    #: Nothing can be downloaded, whatever the page asks for.
    offline: bool = False


class ArrowResponse(Response):
    media_type = ARROW


def create_app(settings: Settings) -> ASGIApp:
    """The complete server, with all checks around it."""
    page = Page()
    app = GzipText(create_api(settings, page))
    return Guard(app, settings.token, settings.host, settings.port, settings.hosts, page.inline_scripts)


class GzipText:
    """Compresses JSON and the page. Tracks stay as they are: on one computer, packing takes longer than sending."""

    PLAIN = (".arrow", ".csv", ".parquet", ".png", ".zip")

    def __init__(self, app: ASGIApp):
        self._plain = app
        self._compressed = GZipMiddleware(app, minimum_size=1000, compresslevel=5)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        app = self._plain if path.endswith(self.PLAIN) or path.startswith("/basemap/") else self._compressed
        await app(scope, receive, send)


def create_api(settings: Settings, page: Page | None = None) -> FastAPI:
    library, sessions, last, imports, results = (
        *(settings.library, settings.sessions, settings.last),
        *(settings.imports, settings.results),
    )
    events = Events()
    folders = [str(folder) for folder in settings.plugins]
    workers = Workers(folders)
    catalog = Catalog(folders, workers, events.send)
    labels = Labels(settings.labels, events.send_from_thread)
    jobs = Jobs(library, workers, catalog, results, imports, settings.style, events.send, labels.folders)
    exports = Exports(library, jobs, workers, settings.exports, labels)
    downloads = Downloads(
        *(jobs, workers, catalog, imports, not settings.offline, is_only_here(settings.host)),
        settings.plugins,
    )
    aeronautics = Aeronautics(jobs, workers, catalog, imports, not settings.offline, events.send)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        style_file = lambda: settings.style or style.default_path()  # noqa: E731
        task = asyncio.create_task(
            watch(events, library, style_file, catalog.watch, aeronautics.look, labels.look)
        )
        cleaning = asyncio.create_task(asyncio.to_thread(jobs.clean))
        tidying = asyncio.create_task(exports.watch())
        yield
        for work in (task, cleaning, tidying):
            work.cancel()
        await jobs.close()
        await asyncio.to_thread(exports.close)

    api = FastAPI(
        title="visualizAIR",
        version=__version__,
        lifespan=lifespan,
        max_body_size=MAX_BODY,
        openapi_url="/api/openapi.json",
        docs_url=None,  # both pages would load their program from the internet
        redoc_url=None,
        responses={code: {"model": Problem} for code in (401, 403, 404, 422)},
        generate_unique_id_function=lambda route: route.name,
    )
    _explain_errors(api)
    limiter, style_limiter = anyio.CapacityLimiter(PARALLEL_QUERIES), anyio.CapacityLimiter(1)

    async def query(request: Request, work: Callable[[], T]) -> T:
        async with limiter:
            # Whoever drags the map quickly gives up many requests while they wait here.
            if await request.is_disconnected():
                raise HTTPException(499, "Nobody waits for this answer any more")
            return await anyio.to_thread.run_sync(work)

    def entry(ds: str) -> Entry:
        found = library.get(ds)
        if found is None:
            raise HTTPException(404, f"There is no dataset {ds!r}")
        return found

    async def arrow(
        request: Request, found: Entry, name: str, work: Callable[[], pa.RecordBatch]
    ) -> Response:
        etag = f'"{found.version}-{name}"'
        headers = {"etag": etag, "cache-control": "private, no-cache"}
        if etag in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        content = await query(request, lambda: render.to_ipc(work()))
        return ArrowResponse(memoryview(content), headers=headers)

    @api.get("/api/datasets")
    async def datasets() -> list[DatasetSummary]:
        return [found.summary for found in library.entries()]

    @api.get("/api/datasets/{ds}")
    async def dataset(ds: str, request: Request) -> DatasetDetail:
        found = entry(ds)
        return await query(request, lambda: found.detail)

    @api.get("/api/datasets/{ds}/flights.arrow", response_class=ArrowResponse)
    async def flights(ds: str, request: Request) -> Response:
        """The flight table. The row number is the flight index in the chunks."""
        found = entry(ds)
        return await arrow(request, found, "flights", lambda: render.flight_table(found.dataset))

    @api.get("/api/datasets/{ds}/airborne.arrow", response_class=ArrowResponse)
    async def airborne(ds: str, request: Request) -> Response:
        """When each flight is in the air and received: ``flight`` (index), ``start``, ``end``, ``altitude_end``."""
        found = entry(ds)
        return await arrow(request, found, "airborne", lambda: render.airborne(found.dataset))

    @api.get("/api/datasets/{ds}/tracks/{day}/{level}/{hour}.arrow", response_class=ArrowResponse)
    async def tracks(
        ds: str,
        day: Annotated[str, InPath(pattern="^[0-9]{4}-[0-9]{2}-[0-9]{2}$", description="2026-09-18, UTC")],
        level: Level,
        hour: Annotated[str, InPath(pattern="^([01][0-9]|2[0-3]|all)$", description="00 to 23, or all")],
        request: Request,
    ) -> Response:
        """All flights that start in one hour, or on one day."""
        found = entry(ds)
        try:
            date = dt.date.fromisoformat(day)
        except ValueError:
            raise HTTPException(422, f"There is no day {day}") from None
        number = None if hour == "all" else int(hour)
        return await arrow(
            request,
            found,
            f"{day}-{level}-{hour}",
            lambda: render.track_chunk(found.dataset, date, level, number),
        )

    @api.get("/api/datasets/{ds}/flights/{flight_id}.arrow", response_class=ArrowResponse)
    async def flight(
        ds: str, flight_id: Annotated[int, InPath(ge=0, le=2**53)], request: Request
    ) -> Response:
        """All stored columns of one flight at the raw level."""
        found = entry(ds)

        def work() -> pa.RecordBatch:
            try:
                return render.flight(found.dataset, flight_id)
            except KeyError:
                raise HTTPException(404, f"There is no flight {flight_id} in {ds}") from None

        return await arrow(request, found, f"flight-{flight_id}", work)

    @api.post("/api/datasets/{ds}/flights/search")
    async def search(ds: str, area: AreaSearch, request: Request) -> FoundFlights:
        """The flights whose line crosses the area or lies in it, within the limits.

        With an airspace instead of a polygon: those that are inside one of its volumes, in area and height at one time.
        """
        found = entry(ds)
        limits = {
            "start": _moment(area.start),
            "end": _moment(area.end),
            "altitude_min": area.altitude_min,
            "altitude_max": area.altitude_max,
            "recurring": area.recurring and area.recurring.recurring(),
        }

        def work() -> list[int]:
            if area.airspace is None:
                return render.flights_in_area(found.dataset, area.polygon, **limits)
            key = area.airspace
            return render.flights_through(
                found.dataset, aero.volumes_of(key.set, key.uid, key.match_key), **limits
            )

        try:
            return FoundFlights(flights=await query(request, work))
        except aero.AeroMissing:
            raise
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @api.get("/api/style", response_model=StyleAnswer)
    async def current_style() -> Response:
        # Not one of the queries: a file with thousands of mistakes must not keep the tracks waiting.
        answer = await anyio.to_thread.run_sync(
            lambda: style.load(settings.style, plugins=catalog.settings).answer(), limiter=style_limiter
        )
        return JSONResponse(answer, headers={"cache-control": "no-cache"})

    @api.get("/api/sessions")
    async def saved_views(dataset: str) -> list[SavedView]:
        views = await anyio.to_thread.run_sync(lambda: sessions.names(entry(dataset).path))
        return [SavedView(name=name, modified=modified.isoformat()) for name, modified in views]

    @api.get("/api/sessions/{ds}/{name}", response_model=dict[str, Any])
    async def saved_view(ds: str, name: str) -> Response:
        state = await anyio.to_thread.run_sync(lambda: sessions.load(entry(ds).path, name))
        if state is None:
            raise HTTPException(404, f"There is no saved view {name!r}")
        return JSONResponse(state)

    @api.put("/api/sessions/{ds}/{name}")
    async def save_view(ds: str, name: str, state: Annotated[dict[str, Any], Body()]) -> SavedView:
        modified = await anyio.to_thread.run_sync(lambda: sessions.save(entry(ds).path, name, state))
        return SavedView(name=name, modified=modified.isoformat())

    @api.delete("/api/sessions/{ds}/{name}", status_code=204)
    async def delete_view(ds: str, name: str) -> None:
        if not await anyio.to_thread.run_sync(lambda: sessions.delete(entry(ds).path, name)):
            raise HTTPException(404, f"There is no saved view {name!r}")

    @api.get("/api/last", response_model=LastOpened)
    async def last_opened() -> Response:
        def work() -> Response:
            start = last.start()
            place = start.place
            if place == "airspace" and library.entries() and not _all_known(library.folders, start.folders):
                place = None  # who names another folder wants to see what is in it
            found = library.at(start.dataset) if place == "recording" and start.dataset else None
            opened = {"run": last.run, "place": place, "dataset": found and found.id}
            return _as_kept({**opened, "general": start.general})

        return await anyio.to_thread.run_sync(work)

    @api.get("/api/last/state", response_model=dict[str, Any] | None)
    async def last_state(dataset: str | None = None) -> Response:
        """How a recording was left, or without one the airspaces alone. Null if nothing is known."""
        path = None if dataset is None else entry(dataset).path
        return await anyio.to_thread.run_sync(lambda: _as_kept(last.state(path)))

    @api.put("/api/last", status_code=204)
    async def keep_last(view: LastView) -> None:
        found = None if view.dataset is None else entry(view.dataset)
        # A page outlives its server, and the next one may show another recording under this name.
        if found and view.version is not None and view.version != found.version:
            raise HTTPException(409, "The recording was replaced in the meantime")
        path = found and found.path
        try:
            await anyio.to_thread.run_sync(lambda: last.save(path, library.folders, view.general, view.state))
        except OSError as error:
            reason = error.strerror or error
            raise HTTPException(500, f"The view cannot be kept for the next start: {reason}") from None
        except (ValueError, RecursionError):
            raise HTTPException(422, "The view cannot be kept: JSON has no words for a value in it") from None

    example = example_command(imports.target)

    @api.get("/api/config")
    async def config() -> ServerConfig:
        address = "/api/basemap.json" if isinstance(settings.basemap, Path) else settings.basemap
        return ServerConfig(
            version=__version__,
            basemap=BasemapConfig(style=address),
            imports=ImportSettings(
                enabled=imports.reason is None,
                reason=imports.reason,
                folders=[str(folder) for folder in imports.folders],
                container=in_container(),
                example=example,
            ),
        )

    @api.get("/api/basemap.json", include_in_schema=False)
    async def own_basemap() -> Response:
        if not isinstance(settings.basemap, Path):
            raise HTTPException(404, "The server was started without a map file")
        content = await anyio.to_thread.run_sync(settings.basemap.read_bytes)
        return Response(content, media_type="application/json", headers={"cache-control": "no-cache"})

    api.include_router(plugin_routes(library, catalog, jobs, results, imports, events.send))
    api.include_router(export_routes(exports))
    api.include_router(label_routes(labels, library))
    api.include_router(aero_routes(aeronautics))
    api.include_router(download_routes(downloads))
    api.add_api_websocket_route("/api/events", events.listen)
    api.add_route("/basemap/{path:path}", Basemap().answer, include_in_schema=False)
    api.mount("/", page or Page())
    return api


def _all_known(folders: list[Path], known: tuple[str, ...]) -> bool:
    return {folder.resolve() for folder in folders} <= {Path(folder).resolve() for folder in known}


def _as_kept(content: Any) -> Response:
    """``JSONResponse`` fails at half a character, which a page can send: it cuts texts between the two halves of an emoji.

    To be called in the thread that has read the content: how deep brackets may be nested depends on the thread.
    """
    return Response(json.dumps(content), media_type="application/json", headers={"cache-control": "no-store"})


def _moment(seconds: float | None) -> dt.datetime | None:
    return None if seconds is None else dt.datetime.fromtimestamp(seconds, dt.UTC)


def _problem(status: int, detail: str, **more: str) -> JSONResponse:
    """Repeats what was asked for, so it can have half a character in it, at which the answer would fail."""
    return JSONResponse({"detail": detail.encode("utf-8", "replace").decode(), **more}, status)


def _explain_errors(api: FastAPI) -> None:
    """Every error is ``{"detail": "<sentence for the user>"}``."""

    @api.exception_handler(StarletteHTTPException)
    async def refused_by_route(_: Request, error: StarletteHTTPException) -> JSONResponse:
        answer = _problem(error.status_code, error.detail)
        answer.headers.update(error.headers or {})
        return answer

    @api.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        if first["type"] == "value_error":  # our own sentence
            return _problem(422, str(first["ctx"]["error"]))
        # Pydantic puts names of types such as "list[int]" between the fields.
        place = ".".join(str(part) for part in first["loc"][1:] if "[" not in str(part))
        return _problem(422, f"Invalid request: {place or 'body'}: {first['msg']}")

    @api.exception_handler(BadName)
    async def bad_name(_: Request, error: BadName) -> JSONResponse:
        return _problem(422, str(error))

    @api.exception_handler(aero.AeroMissing)
    async def missing(_: Request, error: aero.AeroMissing) -> JSONResponse:
        return _problem(404, str(error))

    @api.exception_handler(NotSaved)
    async def not_saved(_: Request, error: NotSaved) -> JSONResponse:
        return _problem(status_of(error), str(error))

    @api.exception_handler(ReaderError)
    async def bad_input(_: Request, error: ReaderError) -> JSONResponse:
        return _problem(422, str(error))

    @api.exception_handler(Refused)
    async def refused(_: Request, error: Refused) -> JSONResponse:
        field = {"field": error.field} if error.field or isinstance(error, WrongChoice) else {}
        return _problem(error.status, str(error), **field)

    @api.exception_handler(duckdb.IOException)
    async def unreadable(_: Request, error: duckdb.IOException) -> JSONResponse:
        text = "The files of the dataset cannot be read. If it was just imported again, reload the page."
        return _problem(500, f"{text} ({error})")

    @api.exception_handler(OSError)
    async def disk(_: Request, error: OSError) -> JSONResponse:
        return _problem(500, f"Reading or writing a file failed: {error.strerror or error}")

    @api.exception_handler(Exception)
    async def unexpected(_: Request, error: Exception) -> JSONResponse:
        return _problem(
            500, f"The server made a mistake ({type(error).__name__}). Its terminal shows the details."
        )
