"""The JSON answers. They are the server's side of ``web/sdk/src/types.ts``; ``scripts/api_types.py`` compares both."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel
from pydantic.json_schema import SkipJsonSchema
from visualizair.plugins import ParameterError
from visualizair.plugins.recurring import Recurring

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


class RecurringTime(Model):
    days: list[int] | None = Field(
        max_length=7, description="0 is Monday, the day on which the span begins; null for every day"
    )
    from_: float | None = Field(alias="from", description="seconds since midnight on the clock of the zone")
    to: float | None = Field(description="the first second that does not belong to the span")
    zone: str = Field(max_length=100, description='"UTC", or a name such as "Europe/Berlin"')

    @model_validator(mode="after")
    def _known(self) -> RecurringTime:
        """The engine knows the time zones. Their names are names of files, so none is used before it was looked up."""
        try:
            self.recurring()
        except ParameterError as error:
            raise ValueError(str(error)) from None
        return self

    def recurring(self) -> Recurring:
        return Recurring.from_page(self.model_dump(by_alias=True))


class AirspaceKey(Model):
    set: str = Field(max_length=300)
    uid: str = Field(max_length=300)
    match_key: str | Absent = Field(
        None, max_length=1000, description="finds it in newer data if the uid has changed"
    )


class AreaSearch(Model):
    """Exactly one of ``polygon`` and ``airspace``."""

    #: Few corners, because the time of a search grows with them. The engine takes more.
    polygon: list[tuple[Longitude, Latitude]] | Absent = Field(
        None, max_length=200, description="corners as longitude, latitude"
    )
    airspace: AirspaceKey | Absent = Field(None, description="flights inside it, in area and height")
    start: Moment | None = None
    end: Moment | None = None
    altitude_min: float | None = Field(None, description="metres")
    altitude_max: float | None = Field(None, description="metres")
    recurring: RecurringTime | None = None

    @model_validator(mode="after")
    def _one_area(self) -> AreaSearch:
        if (self.polygon is None) == (self.airspace is None):
            raise ValueError("the search needs either a polygon or an airspace")
        return self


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


class AirspaceStyle(SnakeModel):
    groups: dict[str, str]
    line_width: float
    fill_opacity: float
    label_size: float


class ProcedureStyle(SnakeModel):
    kinds: dict[str, str]
    line_width: float
    opacity: float
    label_size: float


class ResolvedStyle(SnakeModel):
    palette: dict[str, str]
    page: dict[str, str | float]
    scales: dict[str, ResolvedScale]
    tracks: TrackStyle
    basemap: dict[str, str | float]
    airspaces: AirspaceStyle
    procedures: ProcedureStyle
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
    labels: bool = Field(
        description="it can read labels of flights, so a new label puts its result out of date"
    )


class AttributesInfo(Model):
    id: str
    title: str
    description: str
    labels: bool = Field(description="as for analyses")


class PluginInfo(Model):
    id: str
    title: str
    description: str
    version: str
    bundled: bool
    analyses: list[AnalysisInfo]
    attributes: list[AttributesInfo]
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
    recurring: RecurringTime | None


class AnalysisScope(ScopeLimits):
    flight_bits: str | None = Field(
        description="one bit per flight index, lowest bit first, base64; null for all flights"
    )


class AnalysisRequest(Model):
    dataset: str
    params: dict[str, Any]
    scope: AnalysisScope


class AttributesRequest(Model):
    dataset: str
    name: str = Field(
        max_length=300,
        description='"airports.runways" of a plugin, or "points.squawk", a column of the positions',
    )


class JobError(Model):
    message: str
    detail: str | None


class SignIn(Model):
    url: str = Field(description="for this user and a short time: only for a link, never to be kept")
    text: str


class Job(Model):
    id: str
    kind: Literal["analysis", "import", "attributes", "aero", "export"]
    title: str
    state: Literal["waiting", "running", "done", "failed", "cancelled"]
    progress: float
    text: str
    result: str | None
    error: JobError | None
    source: str | None = Field(description="title of the source that a recording is downloaded from")
    sign_in: SignIn | None = Field(description="the source waits until the user has signed in there")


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
    event: bool = Field(False, description="the time at which what the row is about happened")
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


# --- Labels of flights ------------------------------------------------------------------------------------------

LabelKind = Literal["choice", "choices", "yesno", "number", "text"]
#: Whoever wants more takes the import, which writes a file at once.
MAX_LABELLED = 1000
SetName = Annotated[str, Field(pattern="^[A-Za-z0-9_-]+$", max_length=255)]


class PersonCount(Model):
    name: str
    labels: int


class LabelValueInfo(Model):
    id: str
    title: str
    color: str | None = Field(
        description='"#rrggbb" or a name of the palette; null: chosen by whoever draws it'
    )
    key: str | None
    retired: bool = Field(description="it cannot be chosen any more, but labels with it still count")


class LabelColumnInfo(Model):
    id: str
    title: str
    description: str
    kind: LabelKind = Field(description='"choice": one of the values, "choices": several of them')
    ordered: bool = Field(description="of choices: whether the order counts")
    unit: str
    hidden: bool
    values: list[LabelValueInfo]
    labels: int = Field(description="also those that newer ones have replaced")
    people: list[PersonCount]


class LabelSetInfo(Model):
    name: str = Field(description="in addresses and in names of tables")
    id: str = Field(description="the same for all copies of the set; empty if it is not known")
    title: str
    note: str
    folder: str
    writable: bool
    anonymous: bool = Field(description="from an export without names: nothing can be added")
    version: str
    labels: int
    columns: list[LabelColumnInfo]
    people: list[PersonCount]
    problems: list[str]


class LabelsAnswer(Model):
    me: str | None = Field(description="the short name that this computer proposes")
    folder: str = Field(description="where new sets go")
    version: str = Field(description="of all sets together")
    sets: list[LabelSetInfo]
    problems: list[str] = Field(description="why some sets cannot be used")


class LabelSetRequest(Model):
    title: str
    by: str


class LabelPerson(Model):
    name: str


class NewLabelValue(Model):
    title: str
    color: str | None = None
    key: str | None = None


class ChangedLabelValue(Model):
    """With an ``id`` only what is named changes. Without one it is a new value."""

    id: str | Absent = None
    title: str | Absent = None
    color: str | None = None
    key: str | None = None
    retired: bool | Absent = None


class NewLabelColumn(Model):
    by: str
    title: str
    kind: LabelKind
    description: str | Absent = None
    ordered: bool | Absent = None
    unit: str | Absent = None
    values: list[NewLabelValue] | Absent = Field(None, max_length=1000)


class ChangedLabelColumn(Model):
    """Only what is named changes. The rest stays, also values that are not in the list."""

    by: str
    title: str | Absent = None
    description: str | Absent = None
    hidden: bool | Absent = None
    unit: str | Absent = None
    values: list[ChangedLabelValue] | Absent = Field(None, max_length=1000)


FlightId = Annotated[int, Field(strict=True, ge=0, le=2**53)]
LabelContent = bool | int | float | str | list[str] | None


class NewLabel(Model):
    version: str = Field(
        max_length=100, description="`DatasetDetail.version`: flights have other ids in another one"
    )
    set_id: str = Field(
        description="`LabelSetInfo.id`: a server with other folders can have another set of the same name"
    )
    flights: list[FlightId] = Field(description="1 to 1,000 ids")
    column: str
    value: LabelContent = Field(
        description="as the kind of the column wants it: id of a value, ids, true or false, number, text; null takes it back"
    )
    by: str = Field(description="the short name of whoever says so, as the page shows it")
    seen: list[Literal["others"]] = Field(
        max_length=1, description='["others"] if labels of others or of a rule were on the screen'
    )
    note: str | Absent = None
    over: list[str] | None = Field(
        None,
        max_length=1000,
        description="makes it a decision about one flight: ids of the labels that were shown and count, but no rules or"
        " decisions; with the value null it takes the decision back; null: no decision",
    )

    @model_validator(mode="after")
    def _few(self) -> NewLabel:
        if not self.flights:
            raise ValueError("Say which flights get the label")
        if len(self.flights) > MAX_LABELLED:
            raise ValueError(
                f"One label can be given to at most {MAX_LABELLED:,} flights at once, not to {len(self.flights):,}."
                " Filter fewer, or import the labels from a file with: visualizair labels import"
            )
        if self.over is not None and len(self.flights) > 1:
            raise ValueError("A decision is about one flight")
        return self


class LabelRow(Model):
    """What counts for one flight. Of ``choices`` there is one row for each value."""

    flight_id: int
    value: bool | float | str | None = Field(description="null if people differ or it is unclear")
    place: int | None = Field(description="only of choices: 1, 2, ...")
    agreement: Literal["one", "agreed", "decided", "differ", "unclear", "rule"]
    people: int = Field(description="how many have judged")
    blind: int = Field(description="how many of them without seeing what others said")
    carried: bool = Field(description="only from a label for a longer or shorter flight")
    how: Literal["hand", "check", "decision", "import", "rule"]
    labelled_at: float = Field(description="seconds since 1970")


class LabelChange(Model):
    dataset_version: str
    before: str = Field(
        description="version of the set just before; if it is not that of the page, others have written too"
    )
    version: str
    flights: list[int] = Field(
        description="all whose rows may have changed, also neighbours of those asked for"
    )
    rows: list[LabelRow] = Field(description="all rows that these flights have now in the column")


class LabelRowOfColumn(LabelRow):
    column: str


class LabelEntry(Model):
    """One label of the history of a flight."""

    id: str
    at: str = Field(description="ISO 8601, UTC")
    by: str
    column: str
    value: LabelContent
    how: Literal["hand", "check", "decision", "import", "rule"]
    seen: list[str] | None = Field(description="null: not known")
    note: str
    from_: str = Field(alias="from", description="where an imported label came from, or the name of the rule")
    over: list[str] | None = Field(description="of a decision: ids of the labels that it settles")
    fit: Literal["exact", "part"] = Field(description='"part": it was given for a longer or shorter flight')
    counts: bool = Field(description="whether the flight has its value from it")


class FlightLabels(Model):
    dataset_version: str
    version: str
    rows: list[LabelRowOfColumn]
    labels: list[LabelEntry] = Field(description="newest first, also those that were replaced")


class LabelColumnSummary(Model):
    """Labels that somebody has replaced or taken back do not count here."""

    column: str
    no_flight: int = Field(description="labels that find no flight in this recording")
    too_little: int = Field(description="that cover too little of a flight to give it a value")
    several: int = Field(description="that count for more than one flight")
    without_address: int = Field(
        description="that were found by callsign or track, because of a missing address"
    )


class LabelSummary(Model):
    dataset_version: str
    version: str
    columns: list[LabelColumnSummary]


# --- Export -----------------------------------------------------------------------------------------------------


class ExportedLabels(Model):
    set: SetName
    columns: list[str] | None = Field(max_length=1000, description="ids; null: all that are not hidden")
    checked: bool = Field(description="only values on which two people or a decision agree")
    carried: bool = Field(description="also values from a label for a longer or shorter flight")
    anonymous: bool = Field(description="without the names of the people")


class ExportRequest(Model):
    version: str = Field(max_length=100, description="that of the dataset for which the flights were chosen")
    scope: AnalysisScope
    format: Literal["parquet", "csv", "geojson", "traffic"]
    level: Level
    points: bool = Field(description="false: only the table of flights")
    whole_flights: bool = Field(
        description="all positions of the flights that pass, also those outside the limits"
    )
    filters: list[Annotated[str, Field(max_length=1000)]] = Field(
        max_length=100, description="why these flights were chosen, in words, for whoever reads the files"
    )
    labels: ExportedLabels | Absent = Field(
        None, description="only flights with a value in all these columns, and the values as columns"
    )


class ExportedLabelColumn(Model):
    column: str
    without_value: dict[str, int] = Field(
        description="flights that pass the filters and are left out, by reason: none, rule, differ, unclear, carried,"
        " one, together, or other for a value here but not in another column"
    )


class ExportPreview(Model):
    flights: int
    rows: int = Field(description="positions")
    bytes: int = Field(description="about the size of the zip file")
    unpacked: int = Field(description="about the size of the files in it")
    redistributable: bool = Field(description="false also if it is not known")
    licence: list[str] = Field(description="sources, licences and what follows from them, in sentences")
    without_labels: int | None = Field(
        description="flights that pass the filters and are left out for their labels; null without labels"
    )
    label_columns: list[ExportedLabelColumn] | None = Field(description="as asked for; null without labels")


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
    container: bool = Field(
        description="the server runs in a container, where /import holds the files of the user"
    )
    example: str | None = Field(description="command that makes a recording to try the page with")


# --- Recordings from sources ------------------------------------------------------------------------------------


class KeyDescription(Model):
    variable: str = Field(description="the name of the key, and of the environment variable that can hold it")
    title: str
    hint: str
    secret: bool = Field(description="false: the page may show what is typed")


class KeyInfo(KeyDescription):
    state: Literal["environment", "file"] | None = Field(description="where the key is; null: it is not set")


class SourceLicence(Model):
    name: str
    attribution: str | None
    url: str | None


class SourceDescription(Model):
    """What a plugin says about its source of recordings."""

    id: str
    title: str
    note: str
    licence: SourceLicence
    url: str
    hosts: list[str]
    area: Literal["required", "optional", "none"]
    terms: str = Field(description="what the user has to agree to before each download; empty: nothing")
    keys: list[KeyDescription]
    keys_url: str = Field(description="where the user gets the keys; empty: not known")
    schema_: dict[str, Any] = Field(
        alias="schema", description="JSON schema of the options, whose properties have defaults"
    )
    plugin: str


class RecordingSource(SourceDescription):
    keys: list[KeyInfo]


class SourcesAnswer(Model):
    online: bool = Field(description="false if the server was started with --offline")
    enabled: bool = Field(description="whether a download can be started")
    reason: str | None = Field(description="why not")
    keys_here: bool = Field(description="whether this page may save and forget keys")
    key_command: str = Field(description="to be typed where keys_here is false, with VARIABLE for the key")
    keys_problem: str | None = Field(description="why the keys that were saved cannot be read")
    sources: list[RecordingSource]


class SourceArea(Model):
    west: float
    south: float
    east: float
    north: float


class EstimateRequest(Model):
    options: dict[str, Any] = Field(description="by the names in the schema of the source")
    area: SourceArea | None


class SourceEstimate(Model):
    text: str
    size: int | None = Field(description="bytes on the disk during the download; null: not known")
    name: str = Field(description="proposed for the recording")


class DownloadRequest(EstimateRequest):
    name: str
    overwrite: bool
    terms: bool = Field(description="the user agrees to the terms of the source")


# --- Aeronautical data ------------------------------------------------------------------------------------------


class Country(Model):
    code: str
    name: str


class AeroSourceInfo(Model):
    id: str
    title: str
    licence: str
    url: str
    note: str
    countries: list[Country]


class AeroCounts(Model):
    airspaces: int
    navaids: int
    points: int
    procedures: int
    rejected: int
    warnings: int


AirspaceGroup = Literal[
    *("controlled", "uncontrolled", "special_use", "equipment", "aerodrome", "information"),
    *("atc", "activity", "region", "planning", "other"),
]


class KindCount(Model):
    kind: str
    group: AirspaceGroup
    airspaces: int


class ClassCount(Model):
    icao_class: str | None
    airspaces: int


class ProcedureCount(Model):
    kind: Literal["sid", "star", "approach", "vfr_route", "other"]
    procedures: int
    drawn: int = Field(description="those with a path; the others are published in words only")


class PointCount(Model):
    kind: Literal["ifr", "vfr", "other"]
    points: int


class AeroSetInfo(Model):
    id: str = Field(description='"openaip/DE/2026-12-28"; part of addresses')
    source: str
    title: str
    country: str | None
    retrieved: str
    effective_from: str | None
    effective_to: str | None
    publisher: str | None
    licence: str | None
    attribution: str | None
    noncommercial: bool | None = Field(description="null: not known, and then to be treated like true")
    terms: str | None = Field(description="terms of use that the publisher has written into the file")
    added: bool = Field(description="a file of the user, not a download")
    version: str
    counts: AeroCounts
    kinds: list[KindCount]
    classes: list[ClassCount]
    procedures: list[ProcedureCount]
    point_kinds: list[PointCount]
    box: tuple[float, float, float, float] | None = Field(description="west, south, east, north")


class DamagedAeroSet(Model):
    id: str
    reason: str


class AeroAnswer(Model):
    online: bool = Field(description="false if the server was started with --offline")
    sources: list[AeroSourceInfo]
    sets: list[AeroSetInfo]
    damaged: list[DamagedAeroSet] = Field(description="sets that cannot be used, only removed")
    countries: list[Country] = Field(description="all of ISO 3166, by name")


class AeroIssue(Model):
    severity: Literal["rejected", "warning", "info"]
    code: str
    name: str
    detail: str
    file: str


class AeroFetchRequest(Model):
    """Names only. Where they are downloaded from is written in the program or plugin."""

    source: str = Field(max_length=100)
    countries: list[Annotated[str, Field(pattern="^[A-Z]{2}$")]] = Field(min_length=1, max_length=300)


class AeroInspectRequest(Model):
    paths: list[str] = Field(min_length=1, max_length=1000)
    options: dict[str, Any] = Field(description="fields of the options of the reader")
    replace: Annotated[str, Field(max_length=300)] | Absent = Field(
        None, description="id of a set of own files that the new one is to take the place of"
    )


class AeroSetFields(Model):
    title: str
    country: str | None
    publisher: str | None
    licence: str | None
    attribution: str | None
    effective_from: str | None


Text = Annotated[str, Field(max_length=1000)]


class GivenSetFields(AeroSetFields):
    """What a file proposes can be anything. What the page sends back becomes the name of a folder."""

    title: Annotated[str, Field(max_length=200)]
    country: Annotated[str, Field(pattern="^[A-Z]{2}$")] | None
    publisher: Text | None
    licence: Text | None
    attribution: Text | None
    effective_from: Annotated[str, Field(pattern="^[0-9]{4}-[0-9]{2}-[0-9]{2}$")] | None


class AeroImportRequest(AeroInspectRequest):
    set: GivenSetFields


class FoundContent(Model):
    label: str
    count: int


class AeroInspection(Model):
    reader: str
    title: str
    contents: list[FoundContent]
    proposed: AeroSetFields
    options: dict[str, Any] = Field(description="JSON schema whose defaults are the proposed values")
    confirm: list[str]
    notes: list[str]


# --- Everything else --------------------------------------------------------------------------------------------


class SavedView(Model):
    name: str
    modified: str = Field(description="ISO 8601, UTC")


class LastOpened(Model):
    """What was open when somebody used the program last. All but ``run`` is null if nothing is known."""

    run: str = Field(description="another one with every start of the server")
    place: Literal["recording", "airspace"] | None = Field(
        description='"airspace": the airspaces alone, without a recording'
    )
    dataset: str | None = Field(description="null also if the recording is not served now")
    general: dict[str, Any] | None = Field(description="the part of the view that every recording shares")


class LastView(Model):
    """Null for ``general`` or ``state``: nothing changed there, and what is kept stays."""

    dataset: str | None = Field(description="null for the airspaces alone")
    general: dict[str, Any] | None = Field(description="the part of the view that every recording shares")
    state: dict[str, Any] | None = Field(description="the part that belongs to this recording")
    version: str | None = Field(
        None, max_length=100, description="that of the recording; if it has another one now, nothing is kept"
    )


class BasemapConfig(Model):
    style: str | None = Field(description="address of a MapLibre style; null for the bundled map")


class ServerConfig(Model):
    version: str
    basemap: BasemapConfig
    imports: ImportSettings


class Problem(Model):
    detail: str


class WrongChoice(Problem):
    field: str | None = Field(
        description='the option that is wrong, or "area", "name" or "terms"; null: none of them alone'
    )
