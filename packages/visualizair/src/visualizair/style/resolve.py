"""Merges the built-in style with a file and works out every colour, separately for dark and light mode.

Later parts win: built-in, built-in for the mode, file, file for the mode. Rules are not merged but lined up in the same
order, because they are stronger than all plain values. What the page changes comes on top in the browser.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from .check import MODES, StyleProblem, names_in, path_text
from .colors import ColorError, check_color, color_scale, suggest, to_hex
from .plugins import Settings, kind_of
from .positions import Path, Positions
from .vocabulary import (
    COLUMNS,
    QUANTITY_OF_UNIT,
    UNITS,
    VARIABLES,
    VARIABLES_WITH_RANGE,
    default_scale,
)

#: "opacity" can be "auto".
_TEXT_KEYS = ("font", "opacity")
#: Tables of colours inside a section, whose entries are merged one by one.
_COLOR_TABLES = {"airspaces": ("groups",), "procedures": ("kinds",)}


def resolve(
    default: dict[str, Any], document: dict[str, Any], positions: Positions, plugins: Settings
) -> tuple[dict[str, dict[str, Any]], list[StyleProblem]]:
    """``ResolvedStyle`` of web/sdk/src/types.ts for each mode, and the mistakes that show only after merging."""
    styles, problems = {}, []
    for mode in MODES:
        resolver = _Resolver(mode, positions)
        parts = [default, default.get(mode, {}), document, document.get(mode, {})]
        styles[mode] = resolver.resolve(parts)
        styles[mode]["plugins"] = resolver.settings(parts, plugins, names_in("palette", default))
        problems += [problem for problem in resolver.problems if problem not in problems]
    return styles, problems


class _Resolver:
    def __init__(self, mode: str, positions: Positions):
        self.mode = mode
        self.positions = positions
        self.problems: list[StyleProblem] = []
        self.raw_palette: dict[str, str] = {}
        self.broken_scales: set[str] = set()

    def resolve(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        merged: dict[str, dict[str, Any]] = {
            section: {} for section in ("palette", "page", "basemap", "airspaces", "procedures")
        }
        for part in parts:
            for section, values in merged.items():
                before = dict(values)
                values |= part.get(section, {})
                # A file can change the colour of one group of airspaces or one kind of procedures only.
                for table in _COLOR_TABLES.get(section, ()):
                    values[table] = before.get(table, {}) | values.get(table, {})
        self.raw_palette = merged["palette"]
        palette = {name: self._color(("palette", name), color) for name, color in self.raw_palette.items()}
        scales = self._scales([part.get("scales", {}) for part in parts])
        tracks, rules = self._merge_tracks([part.get("tracks", {}) for part in parts])
        color = self._track_color(tracks["color"], scales)
        return {
            "palette": palette,
            "page": self._colors(("page",), merged["page"]),
            "scales": scales,
            "tracks": self._colors(("tracks",), {**tracks, "color": color}) | {"rules": rules},
            "basemap": self._colors(("basemap",), merged["basemap"]),
            "airspaces": self._colors(("airspaces",), merged["airspaces"]),
            "procedures": self._colors(("procedures",), merged["procedures"]),
        }

    def settings(self, parts: list[dict[str, Any]], plugins: Settings, built_in: Collection[str]) -> dict:
        """After ``resolve``, because colours can be names of the palette."""
        found = {}
        for plugin, defaults in plugins.items():
            values = dict(defaults)
            for part in parts:
                values |= part.get("plugins", {}).get(plugin, {})
            found[plugin] = {
                name: self._color(("plugins", plugin, name), value)
                if kind_of(defaults[name], built_in) == "a colour"
                else value
                for name, value in values.items()
            }
        return found

    # ------------------------------------------------------------ colours

    def _color(self, path: Path, text: str) -> str:
        """Follows palette names, which may name each other, to "#rrggbb"."""
        seen: list[str] = []
        while text in self.raw_palette and self.raw_palette[text] != text:
            if text in seen:
                return self._problem(path, f"the names lead in a circle: {' -> '.join((*seen, text))}")
            seen.append(text)
            text = self.raw_palette[text]
        try:
            check_color(text, ())
        except ColorError:
            # The name exists, otherwise the first check had found it, but only in the other mode.
            other = MODES[1 - MODES.index(self.mode)]
            return self._problem(
                path, f'"{text}" is defined in [{other}.palette] only, not for {self.mode} mode'
            )
        return to_hex(text)

    def _colors(self, path: Path, values: dict[str, Any]) -> dict[str, Any]:
        """All texts are colours, except the few that are not."""
        return {
            key: self._colors((*path, key), value)
            if isinstance(value, dict) and key != "color"
            else self._color((*path, key), value)
            if isinstance(value, str) and key not in _TEXT_KEYS
            else value
            for key, value in values.items()
        }

    # ------------------------------------------------------------ scales

    def _scales(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        merged: dict[str, dict[str, Any]] = {}
        for part in parts:
            for name, changes in part.items():
                scale = merged.setdefault(name, {})
                if "colors" in changes:  # these belonged to the colours that are replaced
                    scale.pop("trim", None)
                    scale.pop("reverse", None)
                scale |= changes
                if "domain" in changes:  # in the unit that holds here; a later unit changes the legend only
                    scale["domain_unit"] = scale.get("unit", "")
        return {name: self._scale(name, scale) for name, scale in merged.items()}

    def _scale(self, name: str, scale: dict[str, Any]) -> dict[str, Any]:
        path = ("scales", name)
        colors = scale.get("colors")
        if colors is None:
            self._problem(path, 'colors is missing, such as colors = "viridis"')
            colors = "viridis"
        elif isinstance(colors, list):
            colors = [self._color((*path, "colors", i), color) for i, color in enumerate(colors)]
        unit = scale.get("unit", "")
        domain = scale.get("domain", "data")
        log = scale.get("type") == "log"
        if name in VARIABLES and not self._unit_fits((*path, "unit"), unit, name, VARIABLES[name]):
            self.broken_scales.add(name)
        if domain == "data":
            if name in VARIABLES and name not in VARIABLES_WITH_RANGE:
                self._problem((*path, "domain"), _no_range(name))
        elif QUANTITY_OF_UNIT[unit] == "moment":
            self._problem((*path, "domain"), 'a scale for moments always has domain = "data"')
        elif log and domain[0] <= 0:
            self._problem((*path, "domain"), "a log scale has no 0; both numbers must be greater")
        si = UNITS[QUANTITY_OF_UNIT[unit]][unit]
        domain_unit = scale.get("domain_unit", "")
        if QUANTITY_OF_UNIT[domain_unit] != QUANTITY_OF_UNIT[unit]:
            domain_unit = unit
        domain_si = UNITS[QUANTITY_OF_UNIT[domain_unit]][domain_unit]
        return {
            "type": scale.get("type", "linear"),
            "domain": None if domain == "data" else [value * domain_si for value in domain],
            "unit": unit,
            "factor": 1 / si,
            "colors": color_scale(colors, scale.get("trim", (0, 1)), scale.get("reverse", False)),
            "missing": self._color((*path, "missing"), scale.get("missing", "grey")),
        }

    def _unit_fits(self, path: Path, unit: str, what: str, quantity: str) -> bool:
        if QUANTITY_OF_UNIT[unit] == quantity:
            return True
        wrong = f'the unit "{unit}"' if unit else "a scale without a unit"
        possible = " or ".join(f'"{name}"' for name in UNITS[quantity] if name) or "no unit"
        self._problem(path, f"{wrong} does not fit {what}: use {possible}")
        return False

    # ------------------------------------------------------------ tracks

    def _merge_tracks(self, parts: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        tracks: dict[str, Any] = {}
        rules = []
        for number, part in enumerate(parts):
            for key, value in part.items():
                if key == "rules":
                    prefix = (self.mode,) if number % 2 else ()  # every second part is for one mode
                    for i, rule in enumerate(value):
                        rules.append(self._rule((*prefix, "tracks", "rules", i), rule))
                elif isinstance(value, dict) and key != "color":
                    tracks[key] = tracks.get(key, {}) | value
                else:
                    tracks[key] = value
        return tracks, rules

    def _rule(self, path: Path, rule: dict[str, Any]) -> dict[str, Any]:
        if "color" not in rule:
            return rule
        return {**rule, "color": self._color((*path, "color"), rule["color"])}

    def _track_color(self, color: str | dict[str, Any], scales: dict[str, Any]) -> str | dict[str, Any]:
        if isinstance(color, str):
            return color
        path = ("tracks", "color")
        by = color["by"]
        column = COLUMNS.get(by)
        result: dict[str, Any] = {"by": by}
        if by in VARIABLES:
            result["scale"] = color.get("scale", by)
        elif column and column.type == "number" and "values" not in color:
            result["scale"] = color.get("scale", default_scale(by))
        elif "scale" in color:
            result["scale"] = color["scale"]
        else:
            if "values" in color:
                result["values"] = {
                    value: self._color((*path, "values", value), name)
                    for value, name in color["values"].items()
                }
            result["other"] = self._color((*path, "other"), color.get("other", "grey"))

        if "scale" in result:
            self._check_use((*path, "scale"), by, result["scale"], scales)
        return result

    def _check_use(self, path: Path, by: str, name: str, scales: dict[str, Any]) -> None:
        """Whether the scale ``name`` can give the colour for ``by``."""
        if name in self.broken_scales:
            return
        if name not in scales:
            self._problem(path, f"there is no [scales.{name}] for {self.mode} mode{suggest(name, [*scales])}")
            return
        scale, column = scales[name], COLUMNS.get(by)
        if by in VARIABLES:
            fits = self._unit_fits(path, scale["unit"], by, VARIABLES[by])
            if fits and by != name and scale["domain"] is None and by not in VARIABLES_WITH_RANGE:
                self._problem(path, _no_range(by))
        elif column and scale["unit"]:  # a scale without a unit takes the numbers of any column as they are
            self._unit_fits(path, scale["unit"], by, column.quantity)

    def _problem(self, path: Path, message: str) -> str:
        """Returns a colour, so that the search for further mistakes can go on."""
        if (self.mode, *path) in self.positions.lines:
            path = (self.mode, *path)
        self.problems.append(StyleProblem(self.positions.line(path), path_text(path), message))
        return "#000000"


def _no_range(variable: str) -> str:
    return f"the range of {variable} is not known in advance; give two numbers, such as domain = [0, 500]"
