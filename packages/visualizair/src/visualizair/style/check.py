"""Finds the mistakes in a style file and says what to do about them."""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cache
from itertools import chain, islice
from typing import Any, Literal

from pydantic import TypeAdapter, ValidationError
from pydantic_core import ErrorDetails

from .colors import UnknownName, suggest
from .match import matches_text
from .plugins import Settings, check_settings
from .positions import Path, Positions
from .schema import ALTERNATIVE, NO_DATES, NOT_YET, PluginSettings, StyleFile, json_schema
from .vocabulary import COLUMNS, VARIABLES, Column

MODES = ("dark", "light")
#: More than any hand-written file; keeps the check fast when the path points to something else.
MAX_BYTES = 500_000
#: Nobody reads more, and thousands of them would keep the program busy for minutes.
MAX_PROBLEMS = 100


@dataclass(frozen=True)
class StyleProblem:
    line: int | None
    #: Where in the file, such as "tracks.rules.2.when.callsign". Rules are counted from 1.
    path: str
    message: str
    #: "error": the file is not used. "note": it is used, but may not do what was meant.
    severity: Literal["error", "note"] = "error"
    #: Set if the message is about a flight column that is not known here. The dataset may have it.
    column: str | None = None

    def __str__(self) -> str:
        place = f"line {self.line}, " if self.line else ""
        return f"{place}{self.path}: {self.message}" if self.path else f"{place}{self.message}"

    def answer(self) -> dict[str, Any]:
        """As in ``StyleProblem`` of web/sdk/src/types.ts."""
        return {
            "line": self.line,
            "path": self.path,
            "message": self.message,
            "severity": self.severity,
        } | ({"column": self.column} if self.column else {})


class StyleError(Exception):
    """The file cannot be used."""

    def __init__(self, problems: list[StyleProblem]):
        super().__init__("\n".join(map(str, problems)))
        self.problems = problems


def path_text(path: Path) -> str:
    return ".".join(str(part + 1) if isinstance(part, int) else part for part in path)


def parse(data: bytes) -> tuple[dict[str, Any], Positions]:
    """The values of a TOML file and where they stand, or ``StyleError``."""
    if len(data) > MAX_BYTES:
        raise _unreadable(f"the file is too large for a style (more than {MAX_BYTES // 1000} kB)")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        line = data.count(b"\n", 0, error.start) + 1
        raise _unreadable("this line is not UTF-8; save the file with the encoding UTF-8", line) from None
    try:
        return tomllib.loads(text), Positions(text)
    except tomllib.TOMLDecodeError as error:
        raise _unreadable(*_syntax_message(str(error), text)) from None
    except RecursionError:
        raise _unreadable("lists or tables are nested too deeply") from None
    except ValueError as error:  # Python refuses to read integers with thousands of digits
        reason = "a number has too many digits" if "digits" in str(error) else str(error)
        raise _unreadable(f"not valid TOML: {reason}") from None


def _unreadable(message: str, line: int | None = None) -> StyleError:
    return StyleError([StyleProblem(line, "", message)])


def _syntax_message(message: str, text: str) -> tuple[str, int]:
    lines = text.splitlines() or [""]
    found = re.search(r"at line (\d+), column \d+", message)
    number = min(int(found[1]), len(lines)) if found else len(lines)
    line = lines[number - 1]
    reason = re.sub(r" \(at .*\)$", "", message)
    if re.search(r"[=\[,]\s*#[0-9a-fA-F]{3}", line):
        hint = 'colours need quotes: "#338ced"'
    elif re.search(r"\{[^}]*$", line):
        hint = "{ ... } must be on one line; for more, use a section of its own, such as [tracks.color]"
    elif re.search(r"=\s*[A-Za-z]", line):
        hint = "texts need quotes"
    else:
        hint = ""
    return f"not valid TOML: {reason}" + (f". Perhaps: {hint}" if hint else ""), number


def names_in(section: str, *documents: dict[str, Any]) -> dict[str, None]:
    """The names in a section such as "palette", for any mode, in the order of the files."""
    parts = (part for document in documents for _, part in _parts(document))
    return dict.fromkeys(name for part in parts for name in _table(part, section))


def check(
    document: dict[str, Any], positions: Positions, default: dict[str, Any], plugins: Settings | None
) -> list[StyleProblem]:
    """Everything that can be judged without merging the file with the ``default`` style.

    ``plugins`` are the defaults of the plugins; with None, their settings are not looked at.
    """
    parts = list(_parts(document))
    names, scales = names_in("palette", default, document), names_in("scales", default, document)

    problems = []
    try:
        StyleFile.model_validate(document, context={"palette": names})
    except ValidationError as error:
        shapes = error.errors(include_url=False)[:MAX_PROBLEMS]
        problems += [_shape_problem(details, positions) for details in shapes]
    references = (
        ((*prefix, "tracks", *path), *rest)
        for prefix, part in parts
        for path, *rest in _references(_table(part, "tracks"), scales)
    )
    settings = (
        ((*prefix, "plugins", *path), *rest, None)
        for prefix, part in (parts if plugins is not None else ())
        for path, *rest in check_settings(
            _table(part, "plugins"), plugins, names_in("palette", default), names
        )
    )
    found = chain(references, settings)
    for path, message, severity, column in islice(found, MAX_PROBLEMS - len(problems)):
        problems.append(StyleProblem(positions.line(path), path_text(path), message, severity, column))
    problems.sort(key=lambda problem: problem.line or 0)
    if len(problems) == MAX_PROBLEMS:
        problems.append(
            StyleProblem(None, "", "there may be more problems; no further ones are listed", "note")
        )
    return problems


def check_declaration(document: dict[str, Any], positions: Positions) -> list[StyleProblem]:
    """Mistakes in the style.toml of a plugin, which declares its settings."""
    try:
        TypeAdapter(PluginSettings).validate_python(document)
    except ValidationError as error:
        shapes = error.errors(include_url=False)[:MAX_PROBLEMS]
        return [_shape_problem(details, positions) for details in shapes]
    return []


def _parts(document: dict[str, Any]) -> Iterator[tuple[Path, dict[str, Any]]]:
    """The sections of the file for both modes, and those for one mode."""
    yield (), document
    for mode in MODES:
        yield (mode,), _table(document, mode)


def _table(parent: dict[str, Any], key: str) -> dict[str, Any]:
    """Wrong types are reported by the schema and are passed over everywhere else."""
    value = parent.get(key)
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------- names, types and limits


def _shape_problem(error: ErrorDetails, positions: Positions) -> StyleProblem:
    path = tuple(part for part in error["loc"] if not str(part).startswith(ALTERNATIVE) and part != "[key]")
    return StyleProblem(positions.line(path), path_text(path), _shape_message(error, path))


def _shape_message(error: ErrorDetails, path: Path) -> str:
    kind, value, limits = error["type"], error["input"], error.get("ctx", {})
    match kind:
        case "value_error" if isinstance(limits["error"], UnknownName):
            return limits["error"].explain()
        case "value_error":
            return str(limits["error"])
        case "extra_forbidden":
            return _unknown_name(path)
        case "missing" if path[-1] == "by":
            return '"by" is missing: it names what the colour depends on, such as "altitude"'
        case "missing":
            return '"when" is missing: it says for which flights the rule is'
        case "greater_than_equal":
            return f"must be at least {limits['ge']:g} (found {_short(value)})"
        case "less_than_equal":
            return f"must be at most {limits['le']:g} (found {_short(value)})"
        case "float_type" if isinstance(value, dt.date | dt.time):
            return NO_DATES
        case "float_type" | "finite_number" | "float_parsing":
            return f"expected a number (found {_short(value)})"
        case "bool_type":
            return f"expected true or false (found {_short(value)})"
        case "string_type":
            return f"expected a text in quotes (found {_short(value)})"
        case "string_pattern_mismatch" | "string_too_long":
            return "names consist of letters, digits, - and _, begin with a letter, and have at most 50 characters"
        case "too_short":
            return f"needs at least {limits['min_length']}"
        case "too_long":
            return f"at most {limits['max_length']} are possible"
        case "literal_error" if path == ("version",):
            return f"this program reads version 1 of the format (found {_short(value)})"
        case "literal_error" if path[-1] == "opacity":
            return f'expected a number from 0 to 1 or "auto" (found {_short(value)})'
        case "literal_error":
            return f"must be {limits['expected']} (found {_short(value)})"
        case "model_type" | "model_attributes_type" | "dict_type":
            return f"expected a section or {{ name = value }} (found {_short(value)})"
        case "list_type":
            return f"expected a list (found {_short(value)})"
        case _:
            return f"{error['msg']} (found {_short(value)})"


def _short(value: Any) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    try:
        text = f'"{value}"' if isinstance(value, str) else str(value)
    except ValueError:  # Python refuses to print integers with thousands of digits
        return "a very large number"
    return text if len(text) <= 60 else text[:57] + "..."


def _unknown_name(path: Path) -> str:
    name = str(path[-1])
    if name in NOT_YET and path[:-1] in ((), *((mode,) for mode in MODES)):
        return f"[{name}] is not available yet"
    in_rule = len(path) > 2 and path[-3] == "rules"
    if in_rule and "width" in name:
        return "width is the same for all tracks; set it in [tracks]"
    if in_rule and name in ("visible", "hide", "hidden"):
        return f'unknown name "{name}"; to hide flights, write show = false'
    return f'unknown name "{name}"{suggest(name, sorted(_names_at(path[:-1])))}'


def _names_at(path: Path) -> set[str]:
    """The names the schema allows in a section."""
    schema = _schema()

    def variants(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
        if "$ref" in node:
            yield from variants(schema["$defs"][node["$ref"].rsplit("/", 1)[-1]])
        for option in (*node.get("anyOf", ()), *node.get("oneOf", ())):
            yield from variants(option)
        yield node

    nodes: list[dict[str, Any]] = [schema]
    for part in path:
        children = []
        for node in (variant for parent in nodes for variant in variants(parent)):
            if isinstance(part, int):
                options = [node.get("items")]
            else:
                named = node.get("properties", {}).get(part)
                options = [named] if named else [node.get("additionalProperties")]
                options += () if named else node.get("patternProperties", {}).values()
            children += [option for option in options if option]
        nodes = children
    return {name for node in nodes for variant in variants(node) for name in variant.get("properties", ())}


_schema = cache(json_schema)


# ---------------------------------------------------------------- columns, their values, and scales

_Finding = tuple[Path, str, Literal["error", "note"], str | None]


def _references(tracks: dict[str, Any], scales: Iterable[str]) -> Iterator[_Finding]:
    color = tracks.get("color")
    if isinstance(color, dict) and isinstance(color.get("by"), str):
        for path, *rest in _check_color_by(color, list(scales)):
            yield ("color", *path), *rest
    rules = tracks.get("rules")
    for number, rule in enumerate(rules if isinstance(rules, list) else []):
        for name, condition in _table(rule if isinstance(rule, dict) else {}, "when").items():
            path = ("rules", number, "when", name)
            if name in COLUMNS:
                for part, message in _check_condition(name, COLUMNS[name], condition):
                    yield (*path, *part), message, "error", None
            else:
                yield path, _unknown_column(name, list(COLUMNS)), "note", name


def _unknown_column(name: str, known: list[str]) -> str:
    # All columns would be a long list, so without a similar name the message stays short.
    hint = suggest(name, known) if name else ""
    return f'"{name}" is not a column of every dataset{hint if "did you mean" in hint else ""}'


def _check_color_by(color: dict[str, Any], scales: list[str]) -> Iterator[_Finding]:
    by, scale, values = color["by"], color.get("scale"), color.get("values")
    if isinstance(scale, str) and scale not in scales:
        yield ("scale",), f"there is no [scales.{scale}]{suggest(scale, scales)}", "error", None
    if by in VARIABLES:
        for name in ("values", "other"):
            if name in color:
                yield (
                    (name,),
                    f"{by} changes along the track and needs a scale; {name} is for columns",
                    "error",
                    None,
                )
        return
    column = COLUMNS.get(by)
    if column is None:
        yield ("by",), _unknown_column(by, [*VARIABLES, *COLUMNS]), "note", by
    elif column.type == "text" and scale is not None:
        yield ("scale",), f"{by} is text; use values, with one colour per value", "error", None
    for value in values if isinstance(values, dict) else ():
        if "*" in value:
            yield ("values", value), 'patterns with "*" are only possible in [[tracks.rules]]', "error", None
        elif column and column.values and value not in column.values:
            yield ("values", value), _unknown_value(by, value, column), "error", None


def _check_condition(name: str, column: Column, condition: Any) -> Iterator[tuple[Path, str]]:
    """Conditions that can never hold, because the column has another type or other values."""
    if isinstance(condition, dict):
        if column.type == "text":
            yield (), f"{name} is text; {{ min, max }} is for numbers"
        return
    in_list = isinstance(condition, list)
    for number, value in enumerate(condition if in_list else [condition]):
        path = (number,) if in_list else ()
        if column.type == "number":
            if isinstance(value, str | bool):
                yield path, f"{name} is a number; write a number or {{ min = 0, max = 10 }}"
        elif isinstance(value, bool | int | float):
            yield path, f'{name} is text; write "{_short(value)}" in quotes'
        elif not isinstance(value, str) or not value:
            continue  # reported by the schema
        elif name == "icao24" and value != value.lower():
            yield path, f'addresses are stored in lower case; write "{value.lower()}"'
        elif column.values and not any(matches_text(value, known) for known in column.values):
            yield path, _unknown_value(name, value, column)


def _unknown_value(name: str, value: str, column: Column) -> str:
    return f'{name} is never "{value}"{suggest(value, column.values)}'
