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


# --- Everything else --------------------------------------------------------------------------------------------


class SavedView(Model):
    name: str
    modified: str = Field(description="ISO 8601, UTC")


class BasemapConfig(Model):
    style: str | None = Field(description="address of a MapLibre style; null for the bundled map")


class ServerConfig(Model):
    version: str
    basemap: BasemapConfig


class Problem(Model):
    detail: str
