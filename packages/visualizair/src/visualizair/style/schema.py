"""The shape of a style file. Also the source of ``style.schema.json``, with which editors complete and check names.

Everything is optional, because a file holds only what differs from ``default.toml``. What needs more than one value
to judge, such as column names and units, is checked in ``check.py`` and ``resolve.py``.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationInfo,
    WithJsonSchema,
    model_validator,
)

from .color_data import NAMED_SCALES
from .colors import UnknownName, check_color
from .vocabulary import COLUMNS, QUANTITY_OF_UNIT, VARIABLES, Column

#: Written before the names of alternatives, so that they can be told from the keys of the file in error paths.
ALTERNATIVE = "~"
NO_DATES = "dates are not possible here; moments are numbers, in seconds since 1970"
MAX_PATTERNS = 500
#: Sections of later versions.
NOT_YET = ("airports", "labels")


def _color(value: Any, info: ValidationInfo) -> Any:
    check_color(value, (info.context or {}).get("palette", ()))
    return value


def _font(value: Any) -> Any:
    if not isinstance(value, str) or not re.fullmatch(r"[\w \-,'\"]{1,200}", value):
        raise ValueError('expected names of fonts, such as "Inter, sans-serif"')
    return value


def _unit(value: Any) -> Any:
    if value not in QUANTITY_OF_UNIT:
        units = [unit for unit in QUANTITY_OF_UNIT if unit]
        raise UnknownName(f"{_quoted(value)} is not a known unit", str(value), units)
    return value


def _quoted(value: Any) -> str:
    return f'"{value}"' if isinstance(value, str) else str(value)


def is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _domain(value: Any) -> Any:
    if value == "data":
        return value
    if not isinstance(value, list) or len(value) != 2 or not all(map(is_number, value)):
        raise ValueError('expected two numbers, such as [0, 40000], or "data" for the range of the data')
    if value[0] >= value[1]:
        raise ValueError(
            "the first number must be the smaller one; to turn the colours round, use reverse = true"
        )
    return value


def _trim(value: Any) -> Any:
    if not isinstance(value, list) or len(value) != 2 or not all(map(is_number, value)):
        raise ValueError("expected two numbers, such as [0.2, 1.0]")
    if not 0 <= value[0] < value[1] <= 1:
        raise ValueError("expected two numbers from 0 to 1, the smaller one first")
    return value


def _named_scale(value: Any) -> Any:
    if value not in NAMED_SCALES:
        raise UnknownName(
            f"{_quoted(value)} is neither a list of colours nor a known scale", value, NAMED_SCALES
        )
    return value


def _scalar(value: Any) -> Any:
    if isinstance(value, str):
        if not value:
            raise ValueError("an empty text matches no flight; flights without a value cannot be selected")
    elif isinstance(value, dt.date | dt.time):
        raise ValueError(NO_DATES)
    elif not isinstance(value, bool) and not is_number(value):
        raise ValueError(f"expected a text in quotes, a number, true or false (found {value})")
    return value


def _setting(value: Any) -> Any:
    if isinstance(value, dt.date | dt.time):
        raise ValueError("a date is not possible here; write it as a text in quotes")
    if not isinstance(value, str | bool) and not is_number(value):
        raise ValueError("expected a text in quotes, a number, true or false")
    return value


def _only_false(value: Any) -> Any:
    if value is not False:
        raise ValueError("only show = false exists; a flight is shown unless a rule hides it")
    return value


def _alternatives(**by_type: Any) -> Discriminator:
    """Chooses one of several shapes by the type of the value, so that a mistake is reported once and not per shape.

    The first type that fits counts; without any, the last one, whose message is then the right one.
    """
    fallback = list(by_type)[-1]

    def choose(value: Any) -> str:
        return ALTERNATIVE + next(
            (name for name, kind in by_type.items() if isinstance(value, kind)), fallback
        )

    return Discriminator(choose)


_NUMBER_PAIR = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}

Color = Annotated[
    str,
    BeforeValidator(_color),
    WithJsonSchema(
        {"type": "string", "description": '"#rrggbb", a name from [palette], or a CSS colour name'}
    ),
]
Share = Annotated[float, Field(ge=0, le=1)]
Opacity = Annotated[
    Annotated[Literal["auto"], Tag("~auto")] | Annotated[Share, Tag("~number")],
    _alternatives(auto=str, number=object),
]
Pixels = Annotated[float, Field(ge=0, le=100)]
Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$", max_length=50)]
#: The settings of one plugin. Which names and types it knows is checked in ``plugins.py``.
PluginSettings = Annotated[
    dict[
        Name,
        Annotated[Any, BeforeValidator(_setting), WithJsonSchema({"type": ["string", "number", "boolean"]})],
    ],
    Field(max_length=200),
]


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Scale(Section):
    """Turns numbers into colours."""

    colors: (
        Annotated[
            Annotated[
                str,
                BeforeValidator(_named_scale),
                WithJsonSchema({"type": "string", "enum": list(NAMED_SCALES)}),
                Tag("~name"),
            ]
            | Annotated[list[Color], Field(min_length=2, max_length=64), Tag("~list")],
            _alternatives(name=str, list=list),
        ]
        | None
    ) = Field(None, description="A list of colours for low to high, evenly spaced, or a named scale")
    trim: Annotated[list[float], BeforeValidator(_trim), WithJsonSchema(_NUMBER_PAIR)] | None = Field(
        None, description="Use only a part of the colours, such as [0.2, 1.0]"
    )
    reverse: bool | None = None
    domain: (
        Annotated[Any, BeforeValidator(_domain), WithJsonSchema({"anyOf": [{"const": "data"}, _NUMBER_PAIR]})]
        | None
    ) = Field(None, description='[low, high] in the unit of the scale, or "data" for the range of the data')
    unit: (
        Annotated[
            str,
            BeforeValidator(_unit),
            WithJsonSchema({"type": "string", "enum": sorted(QUANTITY_OF_UNIT)}),
        ]
        | None
    ) = Field(None, description="Unit of the domain and of the legend")
    type: Literal["linear", "log"] | None = None
    missing: Color | None = Field(None, description="For points or flights without a value")


class ColorBy(Section):
    """A colour that depends on the data."""

    by: str = Field(description="altitude, speed, vertical_rate, time, or a column of the flight table")
    scale: str | None = Field(None, description="Name of a section in [scales]; for numbers")
    values: Annotated[dict[str, Color], Field(max_length=1000)] | None = Field(
        None, description="One colour per value of the column"
    )
    other: Color | None = Field(None, description="For all other values, and flights without one")

    @model_validator(mode="after")
    def _one_way(self) -> ColorBy:
        if self.scale is not None and self.values is not None:
            raise ValueError("give either scale (for numbers) or values (one colour per value), not both")
        if self.scale is not None and self.other is not None:
            raise ValueError(
                "other belongs to values; with a scale, set the colour of missing values in [scales]"
            )
        return self


class RangeCondition(Section):
    """Numbers from ``min`` to ``max``, both included."""

    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> RangeCondition:
        if self.min is None and self.max is None:
            raise ValueError("give min, max or both")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min is greater than max, so no flight matches")
        return self


Scalar = Annotated[
    Any, BeforeValidator(_scalar), WithJsonSchema({"type": ["string", "number", "boolean"]}), Tag("~value")
]
Condition = Annotated[
    Scalar
    | Annotated[
        list[Annotated[Any, BeforeValidator(_scalar)]], Field(min_length=1, max_length=1000), Tag("~list")
    ]
    | Annotated[RangeCondition, Tag("~range")],
    _alternatives(list=list, range=dict, value=object),
]


def _few_patterns(rules: list[TrackRule]) -> list[TrackRule]:
    """Every pattern is compared with every flight; plain texts are looked up."""
    options = (
        option
        for rule in rules
        for wanted in rule.when.values()
        for option in (wanted if isinstance(wanted, list) else [wanted])
    )
    count = sum(isinstance(option, str) and "*" in option for option in options)
    if count > MAX_PATTERNS:
        raise ValueError(
            f'at most {MAX_PATTERNS} texts with "*" are possible in all rules together, not {count}'
        )
    return rules


class TrackRule(Section):
    """Changes the look of the flights for which all conditions in ``when`` hold."""

    when: dict[str, Condition] = Field(
        description='Column = value, list of values, { min = 0, max = 10 }, or a text with "*" for any characters'
    )
    color: Color | None = None
    opacity: Share | None = None
    show: Annotated[Any, BeforeValidator(_only_false), WithJsonSchema({"const": False})] | None = None

    @model_validator(mode="after")
    def _has_effect(self) -> TrackRule:
        if self.color is None and self.opacity is None and self.show is None:
            raise ValueError("the rule changes nothing: give color, opacity or show = false")
        return self


class Dimmed(Section):
    """All other flights while something is selected."""

    opacity: Share | None = Field(None, description="Multiplied with the opacity of the track")


class Selected(Section):
    color: Color | None = None
    width: Pixels | None = None
    opacity: Share | None = None
    casing: Color | None = Field(None, description="A line below, so that the selection stands out")
    casing_width: Pixels | None = Field(None, description="Width of the line below, more than width")


class Marker(Section):
    """The arrow for each aircraft during playback. It has the colour of the track."""

    size: Pixels | None = None
    opacity: Share | None = None
    outline: Color | None = None


class Tracks(Section):
    color: (
        Annotated[
            Annotated[Color, Tag("~plain")] | Annotated[ColorBy, Tag("~by")],
            _alternatives(by=dict, plain=object),
        ]
        | None
    ) = Field(None, description="One colour, or a colour that depends on the data")
    width: Pixels | None = Field(None, description="Pixels; the same for all tracks")
    opacity: Opacity | None = Field(
        None,
        description='0 to 1, or "auto": the fewer flights the map shows, the stronger each one, from 0.15 to 0.8',
    )
    dimmed: Dimmed | None = None
    selected: Selected | None = None
    marker: Marker | None = None
    rules: Annotated[list[TrackRule], Field(max_length=200), AfterValidator(_few_patterns)] | None = None


class Page(Section):
    background: Color | None = None
    panel: Color | None = None
    text: Color | None = None
    text_muted: Color | None = None
    border: Color | None = Field(None, description="Thin lines")
    control: Color | None = Field(None, description="Edges of buttons and inputs")
    hover: Color | None = Field(None, description="Row under the pointer")
    selected: Color | None = Field(None, description="Selected row")
    accent: Color | None = None
    accent_text: Color | None = Field(None, description="Text on the accent colour")
    warning: Color | None = None
    error: Color | None = None
    font: Annotated[str, BeforeValidator(_font), WithJsonSchema({"type": "string"})] | None = None
    font_size: Annotated[float, Field(ge=8, le=32)] | None = Field(None, description="Pixels")


class Basemap(Section):
    land: Color | None = None
    water: Color | None = None
    urban: Color | None = None
    rivers: Color | None = None
    roads: Color | None = None
    borders: Color | None = None
    regions: Color | None = Field(None, description="Borders inside countries")
    labels: Color | None = None
    label_halo: Color | None = None
    label_size: Annotated[float, Field(ge=6, le=40)] | None = Field(None, description="Pixels")


class AirspaceGroups(Section):
    """One colour for each group of kinds, see ``visualizair.aero.GROUPS``."""

    controlled: Color | None = Field(None, description="CTR, TMA, CTA and areas of class A to E")
    uncontrolled: Color | None = Field(None, description="The same with class F or G")
    special_use: Color | None = Field(None, description="Restricted, danger, prohibited, reserved")
    equipment: Color | None = Field(None, description="TMZ and RMZ")
    aerodrome: Color | None = Field(None, description="ATZ and information zones")
    information: Color | None = Field(None, description="Sectors for flight information and VFR")
    atc: Color | None = Field(None, description="Control sectors, delegated areas, free route airspace")
    activity: Color | None = Field(None, description="Gliding, parachuting, drones and others")
    region: Color | None = Field(None, description="FIR and UIR")
    planning: Color | None = Field(None, description="Only for flight plans")
    other: Color | None = None


class Airspaces(Section):
    line_width: Pixels | None = Field(None, description="Pixels")
    fill_opacity: Share | None = Field(None, description="Large controlled areas are never filled")
    label_size: Annotated[float, Field(ge=6, le=40)] | None = Field(None, description="Pixels")
    groups: AirspaceGroups | None = Field(None, description="Colours")


class ProcedureKinds(Section):
    """One colour for each of ``visualizair.aero.PROCEDURE_KINDS``."""

    sid: Color | None = Field(None, description="Departures")
    star: Color | None = Field(None, description="Arrivals")
    approach: Color | None = Field(None, description="Instrument approaches")
    vfr_route: Color | None = Field(None, description="Dashed on the map")
    other: Color | None = Field(None, description="Any other line, for example of your own file")


class Procedures(Section):
    line_width: Pixels | None = Field(None, description="Pixels")
    opacity: Share | None = None
    label_size: Annotated[float, Field(ge=6, le=40)] | None = Field(None, description="Pixels")
    kinds: ProcedureKinds | None = Field(None, description="Colours")


class Sections(Section):
    palette: Annotated[dict[Name, Color], Field(max_length=200)] | None = Field(
        None, description="Names for colours, to be used everywhere below"
    )
    page: Page | None = Field(None, description="Buttons, panels and charts")
    scales: Annotated[dict[Name, Scale], Field(max_length=50)] | None = Field(
        None, description="Scales for numbers, shared by map, legend and charts"
    )
    tracks: Tracks | None = None
    airspaces: Airspaces | None = None
    procedures: Procedures | None = Field(None, description="Departures, arrivals, approaches and routes")
    basemap: Basemap | None = Field(None, description="Background map")
    plugins: Annotated[dict[Name, PluginSettings], Field(max_length=200)] | None = Field(
        None, description="Settings of plugins, by the id of the plugin. Each plugin has names of its own"
    )


class StyleFile(Sections):
    """visualizAIR style"""

    version: Literal[1] | None = None
    dark: Sections | None = Field(None, description="Only in dark mode")
    light: Sections | None = Field(None, description="Only in light mode")


def json_schema() -> dict[str, Any]:
    """The schema for editors, with the known columns and values, so that they can complete them inside ``when``."""
    schema = _without_null(StyleFile.model_json_schema())
    definitions = schema["$defs"]
    definitions["TrackRule"]["properties"]["when"]["properties"] = {
        name: _condition_schema(column) for name, column in COLUMNS.items()
    }
    definitions["ColorBy"]["properties"]["by"]["anyOf"] = [
        {"enum": [*VARIABLES, *COLUMNS]},
        {"type": "string"},
    ]
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema}


def _condition_schema(column: Column) -> dict[str, Any]:
    if column.type == "number":
        value: dict[str, Any] = {"type": "number"}
        more = [{"$ref": "#/$defs/RangeCondition"}]
    else:
        value = {"type": "string"}
        if column.values:
            value = {"anyOf": [{"enum": list(column.values)}, {"type": "string", "pattern": r"\*"}]}
        more = []
    return {"anyOf": [value, {"type": "array", "items": value, "minItems": 1}, *more]}


def _without_null(node: Any) -> Any:
    """TOML has no null: an optional value is one that may be left out, not one that may be null."""
    if isinstance(node, list):
        return [_without_null(item) for item in node]
    if not isinstance(node, dict):
        return node
    node = {
        key: _without_null(value) for key, value in node.items() if not (key == "default" and value is None)
    }
    if {"type": "null"} in node.get("anyOf", []):
        rest = [option for option in node.pop("anyOf") if option != {"type": "null"}]
        return {**(rest[0] if len(rest) == 1 else {"anyOf": rest}), **node}
    return node
