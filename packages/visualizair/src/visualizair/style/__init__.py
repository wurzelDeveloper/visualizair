"""The look of map, page and charts, from one TOML file. How to write it: README.md in this folder.

from visualizair import style

look = style.load("style.toml")
look.problems                       # mistakes in the file, with line and suggestion
look.color("orange")                # "#a04300", for charts on white; load(..., mode="dark") for the other one
plt.scatter(x, y, c=altitude_ft, cmap=look.cmap("altitude"), norm=look.norm("altitude", altitude_ft))
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from .check import MAX_BYTES, MODES, StyleError, StyleProblem, check, check_declaration, names_in, parse
from .colors import UnknownColor, check_color, suggest, to_hex
from .domain import robust_domain
from .flights import FlightLook, flight_looks
from .match import plain
from .plugins import Setting, Settings, usable
from .positions import Positions
from .resolve import resolve
from .vocabulary import QUANTITY_OF_UNIT, UNITS

if TYPE_CHECKING:
    from matplotlib.colors import ListedColormap, Normalize

__all__ = ["FlightLook", "Style", "StyleProblem", "default_path", "load", "plugin_defaults"]

Mode = Literal["dark", "light"]

#: The last content of each file that had no mistakes.
_last_working: dict[Path, dict[str, Any]] = {}


@dataclass(frozen=True)
class Style:
    """A checked style. Colours are "#rrggbb"; the structure is ``ResolvedStyle`` in web/sdk/src/types.ts."""

    dark: dict[str, Any] = field(repr=False)
    light: dict[str, Any] = field(repr=False)
    #: The user's file, None if there is none.
    file: Path | None = None
    #: With errors among them, the colours are those of the last version without errors, or the built-in ones.
    problems: tuple[StyleProblem, ...] = ()
    #: Which of the two the methods below use.
    mode: Mode = "light"

    @property
    def values(self) -> dict[str, Any]:
        return self.dark if self.mode == "dark" else self.light

    def answer(self) -> dict[str, Any]:
        """``StyleAnswer`` for the page: plain JSON. ``version`` changes with the content."""
        content = {
            "file": None if self.file is None else str(self.file),
            "dark": self.dark,
            "light": self.light,
            "problems": [problem.answer() for problem in self.problems],
        }
        digest = hashlib.sha256(json.dumps(content, allow_nan=False).encode()).hexdigest()
        return {"version": digest[:16], **content}

    def color(self, name: str) -> str:
        """A palette name, a CSS colour name or "#rrggbb" as "#rrggbb"."""
        palette = self.values["palette"]
        try:
            check_color(name, palette)
        except UnknownColor as error:
            raise ValueError(error.explain()) from None
        return palette[name] if name in palette else to_hex(name)

    def flights(self, flights: Any) -> list[FlightLook]:
        """Colour and opacity of each flight, with the rules of the file: the same as on the map.

        ``flights`` is ``dataset.flights``, an Arrow table, or a list of dictionaries. Give all flights that share
        the chart, because the range of a scale, the colours of values and the opacity "auto" depend on them.
        """
        return flight_looks(self.values, flights)

    def cmap(self, scale: str) -> ListedColormap:
        """A scale for matplotlib. Missing values have the colour that the style gives them."""
        from matplotlib.colors import ListedColormap

        entry = self._scale(scale)
        return ListedColormap(entry["colors"], name=scale).with_extremes(bad=entry["missing"])

    def norm(self, scale: str, values: Iterable[Any] | None = None, unit: str | None = None) -> Normalize:
        """The range that belongs to ``cmap``, in ``unit`` or else in the unit of the scale, such as ft for altitude.

        Scales that take their range from the data need the ``values`` of the chart, in the same unit.
        """
        from matplotlib.colors import LogNorm, Normalize

        entry = self._scale(scale)
        factor = entry["factor"]
        if unit is not None:
            possible = UNITS[QUANTITY_OF_UNIT[entry["unit"]]]
            if unit not in possible:
                raise ValueError(f'"{unit}" does not fit the scale {scale}{suggest(unit, list(possible))}')
            factor = 1 / possible[unit]
        log = entry["type"] == "log"
        if entry["domain"] is not None:
            low, high = (value * factor for value in entry["domain"])
        elif values is None:
            raise ValueError(f"the scale {scale} takes its range from the data: pass the values of the chart")
        else:
            numbers = [number for number in map(plain, values) if number is not None]
            low, high = robust_domain(numbers, numbers, entry["factor"] / factor, log) or (0.0, 1.0)
        return (LogNorm if log else Normalize)(low, high, clip=True)

    def _scale(self, name: str) -> dict[str, Any]:
        scales = self.values["scales"]
        if name not in scales:
            raise ValueError(f'there is no scale "{name}"{suggest(name, list(scales))}')
        return scales[name]


def default_path() -> Path:
    """Where ``load()`` looks for the user's file."""
    if chosen := os.environ.get("XDG_CONFIG_HOME"):  # on every system
        folder = Path(chosen)
    elif sys.platform == "win32":
        folder = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        folder = Path.home() / ".config"
    return folder / "visualizair" / "style.toml"


def load(
    path: str | os.PathLike[str] | None = None, mode: Mode = "light", plugins: Settings | None = None
) -> Style:
    """Reads a style file, by default the one at ``default_path()`` if it exists, on top of the built-in style.

    Mistakes in the file never raise. They are in ``problems``, and the style is the last one of this file that
    worked in this process, or the built-in one. ``mode`` chooses the colours for charts; light suits white paper.

    ``plugins`` are the settings that plugins declare, as ``{id: plugin_defaults(...)[0]}``. ``values["plugins"]`` holds
    them with the changes of the user. Without ``plugins``, the section [plugins] of the file is not looked at.
    """
    if mode not in MODES:
        raise ValueError(f'mode must be "dark" or "light", not {mode!r}')
    # Not Path.exists(): it raises before Python 3.12 if the folder cannot be read.
    if path is None and not os.path.exists(default_path()):
        return replace(_resolved({}, plugins)[0] if plugins else _built_in(), mode=mode)
    file = Path(path or default_path()).expanduser().absolute()
    try:
        document, positions = parse(_content(file))
        problems = check(document, positions, _default(), plugins)
        _stop_at_errors(problems)
        style, more = _resolved(document, plugins, positions)
        _stop_at_errors(more + problems)
    except StyleError as error:
        # Since then a plugin may have changed its settings.
        base, _ = _resolved(_with_usable_settings(_last_working.get(file, {}), plugins or {}), plugins)
        return replace(base, file=file, problems=tuple(error.problems), mode=mode)
    _last_working[file] = document
    return replace(style, file=file, problems=tuple(problems), mode=mode)


def plugin_defaults(path: str | os.PathLike[str]) -> tuple[dict[str, Setting], list[StyleProblem]]:
    """The settings that a plugin declares in its ``style.toml``, and the mistakes in it. What is wrong is left out."""
    try:
        document, positions = parse(_content(Path(path)))
    except StyleError as error:
        return {}, error.problems
    problems = check_declaration(document, positions)
    wrong = {problem.path.split(".")[0] for problem in problems}
    return {name: value for name, value in document.items() if name not in wrong}, problems


def _resolved(
    document: dict[str, Any], plugins: Settings | None, positions: Positions | None = None
) -> tuple[Style, list[StyleProblem]]:
    styles, problems = resolve(_default(), document, positions or Positions(""), plugins or {})
    return Style(styles["dark"], styles["light"]), problems


def _with_usable_settings(document: dict[str, Any], plugins: Settings) -> dict[str, Any]:
    built_in, names = names_in("palette", _default()), names_in("palette", _default(), document)

    def cleaned(part: dict[str, Any]) -> dict[str, Any]:
        return {**part, "plugins": usable(part.get("plugins", {}), plugins, built_in, names)}

    return cleaned(document) | {mode: cleaned(document[mode]) for mode in MODES if mode in document}


def _stop_at_errors(problems: list[StyleProblem]) -> None:
    if any(problem.severity == "error" for problem in problems):
        raise StyleError(problems)


def _content(file: Path) -> bytes:
    try:
        if file.exists() and not file.is_file():
            raise StyleError([StyleProblem(None, "", f"{file} is not a file")])
        with file.open("rb") as stream:
            return stream.read(MAX_BYTES + 1)
    except (OSError, ValueError) as error:  # ValueError: a zero byte in the path
        reason = getattr(error, "strerror", None) or str(error)
        raise StyleError([StyleProblem(None, "", f"cannot read {file}: {reason}")]) from None


@cache
def _default() -> dict[str, Any]:
    return parse((files(__package__) / "default.toml").read_bytes())[0]


@cache
def _built_in() -> Style:
    style, problems = _resolved({}, None)
    _stop_at_errors(problems)
    return style
