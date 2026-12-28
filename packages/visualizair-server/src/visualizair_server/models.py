"""The JSON answers. They are the server's side of ``web/sdk/src/types.ts``; ``scripts/api_types.py`` compares both."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from pydantic.json_schema import SkipJsonSchema

Level = Literal["30s", "5s", "raw"]


#: A value that is left out rather than null.
Absent = SkipJsonSchema[None]


class Model(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="forbid", allow_inf_nan=False
    )


class SnakeModel(BaseModel):
    """For the style, whose names are those of the style file."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# --- Datasets ---------------------------------------------------------------------------------------------------


class SourceInfo(Model):
    name: str | None
    licence: str | None
    attribution: str | None
    url: str | None


class DatasetSummary(Model):
    id: str
    title: str
    start: float
    end: float
    flights: int
    box: tuple[float, float, float, float] | None = Field(description="west, south, east, north")
    sources: list[SourceInfo]


class PointCounts(Model):
    coarse: int = Field(alias="30s")
    fine: int = Field(alias="5s")
    raw: int


class ChunkInfo(Model):
    key: str = Field(description='"2026-09-18/07" or "2026-09-18/all"')
    epoch: int
    start: float
    end: float
    first_flight: int
    end_flight: int
    points: PointCounts


class DatasetDetail(DatasetSummary):
    version: str
    points: PointCounts
    chunks: list[ChunkInfo]
    gaps: list[tuple[int, int]]
    extra_flight_columns: list[str]
    manifest: dict[str, Any]


Longitude = Annotated[float, Field(ge=-1080, le=1080)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Moment = Annotated[float, Field(ge=0, le=253402300799, description="seconds since 1970")]


class AreaSearch(Model):
    #: Few corners, because the time of a search grows with them. The engine takes more.
    polygon: list[tuple[Longitude, Latitude]] = Field(
        max_length=200, description="corners as longitude, latitude"
    )
    start: Moment | None = None
    end: Moment | None = None
    altitude_min: float | None = Field(None, description="metres")
    altitude_max: float | None = Field(None, description="metres")


class FoundFlights(Model):
    flights: list[int]


# --- Style ------------------------------------------------------------------------------------------------------


class ResolvedScale(SnakeModel):
    type: Literal["linear", "log"]
    domain: tuple[float, float] | None
    unit: str
    factor: float
    colors: list[str]
    missing: str


class ColorBy(SnakeModel):
    by: str
    scale: str | Absent = None
    values: dict[str, str] | Absent = None
    other: str | Absent = None


class Dimmed(SnakeModel):
    opacity: float


class Selected(SnakeModel):
    color: str
    width: float
    opacity: float
    casing: str
    casing_width: float


class Marker(SnakeModel):
    size: float
    opacity: float
    outline: str


class NumberRange(SnakeModel):
    min: float | Absent = None
    max: float | Absent = None


Scalar = str | float | bool


class TrackRule(SnakeModel):
    when: dict[str, Scalar | list[Scalar] | NumberRange]
    color: str | Absent = None
    opacity: float | Absent = None
    show: Literal[False] | Absent = None


class TrackStyle(SnakeModel):
    color: str | ColorBy
    width: float
    opacity: float | Literal["auto"]
    dimmed: Dimmed
    selected: Selected
    marker: Marker
    rules: list[TrackRule]


class ResolvedStyle(SnakeModel):
    palette: dict[str, str]
    page: dict[str, str | float]
    scales: dict[str, ResolvedScale]
    tracks: TrackStyle
    basemap: dict[str, str | float]
    plugins: dict[str, dict[str, Scalar]]


class StyleProblem(SnakeModel):
    line: int | None
    path: str
    message: str
    severity: Literal["error", "note"]
    column: str | Absent = None


class StyleAnswer(SnakeModel):
    file: str | None
    version: str
    dark: ResolvedStyle
    light: ResolvedStyle
    problems: list[StyleProblem]


# --- Plugins, analyses and results ------------------------------------------------------------------------------


class AnalysisInfo(Model):
    id: str
    title: str
    description: str
    parameters: dict[str, Any] = Field(description="JSON schema of an object whose properties have defaults")


class PluginInfo(Model):
    id: str
    title: str
    description: str
    version: str
    bundled: bool
    analyses: list[AnalysisInfo]
    web: str | None


class PluginProblem(Model):
    plugin: str
    message: str
    file: str | None
    line: int | None
    detail: str | None
    hint: bool


class PluginsAnswer(Model):
    plugins: list[PluginInfo]
    problems: list[PluginProblem]


class ScopeLimits(Model):
    start: Moment | None
    end: Moment | None
    altitude_min: float | None = Field(description="metres")
    altitude_max: float | None = Field(description="metres")


class AnalysisScope(ScopeLimits):
    flight_bits: str | None = Field(
        description="one bit per flight index, lowest bit first, base64; null for all flights"
    )


class AnalysisRequest(Model):
    dataset: str
    params: dict[str, Any]
    scope: AnalysisScope


class JobError(Model):
    message: str
    detail: str | None


class Job(Model):
    id: str
    kind: Literal["analysis", "import"]
    title: str
    state: Literal["waiting", "running", "done", "failed", "cancelled"]
    progress: float
    text: str
    result: str | None
    error: JobError | None


class ResultScope(ScopeLimits):
    flights: int
    where: str | None = Field(description="condition in SQL that a notebook has added")


class Fact(Model):
    label: str
    value: int | float | str


class ColumnInfo(Model):
    name: str
    title: str
    unit: str
    decimals: int | None
    hidden: bool
    kind: Literal["number", "text", "boolean", "time", "list"]


class FlightsLink(Model):
    table: str
    on: str
    flight: str


class TableInfo(Model):
    name: str
    title: str
    rows: int
    truncated: bool
    columns: list[ColumnInfo]
    flights: FlightsLink | None


class VegaChart(Model):
    kind: Literal["vega-lite"]
    title: str
    spec: dict[str, Any]


class ImageChart(Model):
    kind: Literal["image"]
    title: str


class FixedColor(Model):
    color: str


class ColumnColor(Model):
    by: str
    scale: str | None
    type: Literal["linear", "log"] | None
    domain: tuple[float, float] | None
    values: list[str] | None
    colors: list[str] | None = Field(None, description="of a colour map that is not in the style")


Color = FixedColor | ColumnColor


class LayerBase(Model):
    id: str
    title: str
    table: str
    tooltip: list[str]
    opacity: float | None
    visible: bool


class HexagonsLayer(LayerBase):
    kind: Literal["hexagons"]
    cell: str
    level: int
    fill: Color


class ColumnRadius(Model):
    by: str
    max: float
    range: tuple[float, float]


class PointsLayer(LayerBase):
    kind: Literal["points"]
    longitude: str
    latitude: str
    radius: float | ColumnRadius
    fill: Color
    label: str | None


class LinesLayer(LayerBase):
    kind: Literal["lines"]
    start: tuple[str, str]
    end: tuple[str, str]
    color: Color
    width: float


class PolygonsLayer(LayerBase):
    kind: Literal["polygons"]
    ring: str
    fill: Color
    line: str | None


class FlightsLayer(LayerBase):
    kind: Literal["flights"]
    flight: str
    color: Color


class CustomLayer(LayerBase):
    kind: Literal["custom"]
    layer: str
    options: dict[str, Any]


Layer = Annotated[
    HexagonsLayer | PointsLayer | LinesLayer | PolygonsLayer | FlightsLayer | CustomLayer,
    Field(discriminator="kind"),
]
Chart = Annotated[VegaChart | ImageChart, Field(discriminator="kind")]


class ResultInfo(Model):
    model_config = ConfigDict(extra="ignore")  # the engine notes more for itself

    id: str
    analysis: str = Field(description='"density.map"')
    title: str
    dataset: str
    dataset_version: str
    params: dict[str, Any]
    scope: ResultScope
    flights: int = Field(description="those with a position inside time window and altitude band")
    created: float
    seconds: float
    facts: list[Fact]
    notes: list[str]
    hide_tracks: bool
    tables: list[TableInfo]
    layers: list[Layer]
    charts: list[Chart]


class ShowRequest(Model):
    dataset: str = Field(description="path of its folder")


# --- Import -----------------------------------------------------------------------------------------------------


class FolderEntry(Model):
    name: str
    path: str


class FileEntry(FolderEntry):
    bytes: int


class FolderAnswer(Model):
    path: str
    parent: str | None = Field(description="null if it must not be left upwards")
    folders: list[FolderEntry]
    files: list[FileEntry]
    truncated: bool


class ImportRequest(Model):
    paths: list[str] = Field(min_length=1, max_length=1000)
    options: dict[str, Any] = Field(description="fields of ImportOptions")
    name: str | Absent = None
    overwrite: bool | Absent = None


class ImportColumn(Model):
    role: str
    name: str
    unit: str | None
    evidence: str


class ImportQuestion(Model):
    option: str
    key: str | None
    text: str
    choices: list[str]


class FreeRole(Model):
    role: str
    units: list[str]


class InspectionAnswer(Model):
    reader: str
    variant: str
    files: int
    rows: int | None
    source_name: str | None
    licence: str | None
    columns: list[ImportColumn]
    extras: list[str]
    free_columns: list[str] = Field(description="columns without a role, by their names in the file")
    free_roles: list[FreeRole] = Field(description="roles that no column has, with the units to choose from")
    notes: list[str]
    questions: list[ImportQuestion]


class ImportSettings(Model):
    enabled: bool
    reason: str | None
    folders: list[str]


# --- Everything else --------------------------------------------------------------------------------------------


class SavedView(Model):
    name: str
    modified: str = Field(description="ISO 8601, UTC")


class BasemapConfig(Model):
    style: str | None = Field(description="address of a MapLibre style; null for the bundled map")


class ServerConfig(Model):
    version: str
    basemap: BasemapConfig
    imports: ImportSettings


class Problem(Model):
    detail: str
