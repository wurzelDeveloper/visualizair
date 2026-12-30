"""Parameters of an analysis, or options of a download: a Pydantic model that the page can show as a form."""

from __future__ import annotations

import inspect
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ValidationError

from ..style.colors import suggest
from .errors import ParameterError, PluginError

#: JSON types for which the page has a field.
_FORM_TYPES = ("number", "integer", "boolean", "string")
#: Arguments of ``vz.run``, which could not be told apart from a parameter of the same name.
_RESERVED = ("scope", "progress")

_LIMITS = {
    "greater_than": "must be above {gt}",
    "greater_than_equal": "must be at least {ge}",
    "less_than": "must be below {lt}",
    "less_than_equal": "must be at most {le}",
    "multiple_of": "must be a multiple of {multiple_of}",
    "literal_error": "must be one of {expected}",
    "string_too_short": "needs at least {min_length} characters",
    "string_too_long": "can have at most {max_length} characters",
    "string_pattern_mismatch": "must have the form {pattern}",
}
_KINDS = {
    "int": "must be a whole number",
    "float": "must be a number",
    "finite": "must be a number",
    "bool": "must be true or false",
    "string": "must be a text",
    "date": "must be a day such as 2026-12-29",
    "date_past": "must be a day that is over",
    "date_future": "must be a day that is still to come",
    "datetime": "must be a time such as 2026-12-29T14:30",
    "time": "must be a time of day such as 14:30",
}


def parameters_of(function: Callable[..., Any]) -> type[BaseModel] | None:
    """The class of the second argument of an analysis; None if it takes only the context."""
    name = function.__name__
    try:
        arguments = list(inspect.signature(function, eval_str=True).parameters.values())
    except NameError as error:
        raise PluginError(
            f"{name}: a type in the definition is not known ({error}). Define classes at the top level, above {name}."
        ) from None
    if any(argument.kind is argument.KEYWORD_ONLY for argument in arguments) or not 1 <= len(arguments) <= 2:
        raise PluginError(
            f"{name} must take the context and, if it has any, its parameters: def {name}(ctx: vz.Context, p: Params)"
        )
    if len(arguments) == 1:
        return None
    model = arguments[1].annotation
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        raise PluginError(
            f"{name}: say which class describes the parameters: {arguments[1].name}: Params,"
            " with class Params(pydantic.BaseModel)"
        )
    check_model(model)
    return model


def schema_of(model: type[BaseModel] | None) -> dict[str, Any]:
    """JSON schema for the form of the page."""
    if model is None:
        return {"type": "object", "properties": {}}
    return model.model_json_schema()


def check_model(
    model: type[BaseModel],
    reserved: Sequence[str] = _RESERVED,
    taken_by: str = "vz.run",
    what: str = "analysis",
) -> None:
    """Find out now what would otherwise fail in the page: missing or wrong defaults, types without a field."""
    for name, field in model.model_fields.items():
        if field.is_required():
            raise PluginError(
                f"{model.__name__}.{name} needs a default, so that the {what} can run at once: "
                f"{name}: ... = Field(VALUE, title=...)"
            )
        if name in reserved:
            raise PluginError(
                f"{model.__name__}.{name}: this name is taken by {taken_by}. Choose another one."
            )
    for name, field in schema_of(model)["properties"].items():
        if "enum" not in field and "const" not in field and field.get("type") not in _FORM_TYPES:
            raise PluginError(
                f"{model.__name__}.{name} has a type for which there is no field in the page."
                " Possible are float, int, bool, str and Literal[...]"
            )
    try:
        check_parameters(model, model().model_dump(by_alias=True))
    except (ParameterError, ValidationError) as error:
        raise PluginError(f"The defaults of {model.__name__} do not fit its own rules. {error}") from None


def check_parameters(
    model: type[BaseModel] | None,
    given: Mapping[str, Any],
    what: str = "parameter",
    owner: str = "This analysis",
) -> BaseModel | None:
    """The parameters as an object of the class, or a ``ParameterError`` that names everything that is wrong."""
    known = schema_of(model)["properties"]
    unknown = [name for name in given if name not in known]
    if unknown:
        raise ParameterError(
            f'There is no {what} "{unknown[0]}"{suggest(unknown[0], list(known))}'
            if known
            else f'{owner} has no {what}s, but "{unknown[0]}" was given.'
        )
    if model is None:
        return None
    try:
        parameters = model.model_validate(
            {name: _choice(value, known[name]) for name, value in given.items()}
        )
    except ValidationError as error:
        problems = error.errors()
        field = next((str(problem["loc"][0]) for problem in problems if problem["loc"]), None)
        raise ParameterError(" ".join(map(_sentence, problems)), field) from None
    for name, value in plain_parameters(parameters).items():
        if isinstance(value, float) and not math.isfinite(value):
            raise ParameterError(f"{name} must be a number, not {value}.", name)
    return parameters


def plain_parameters(parameters: BaseModel | None) -> dict[str, Any]:
    """All parameters, with those that were left out, ready for JSON."""
    if parameters is None:
        return {}
    # Not mode="json", which would silently turn NaN into null.
    return parameters.model_dump(by_alias=True)


def all_parameters(schema: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """From the schema alone: with those that were left out, so that naming a default makes no difference."""
    fields = schema.get("properties", {})
    found = {name: field.get("default") for name, field in fields.items()} | dict(given)
    for name, value in found.items():
        if type(value) is int and fields.get(name, {}).get("type") == "number":
            found[name] = float(value)  # JavaScript writes 5.0 as 5
    return found


def _choice(value: Any, field: Mapping[str, Any]) -> Any:
    """A choice such as Literal[1, 2, 5] that arrives as a text from the command line."""
    choices = field.get("enum", ())
    if isinstance(value, str) and value not in choices:
        return next((choice for choice in choices if str(choice) == value), value)
    return value


def _sentence(problem: Mapping[str, Any]) -> str:
    kind, name = problem["type"], ".".join(map(str, problem["loc"]))
    given = problem["input"]
    if isinstance(given, float) and not math.isfinite(given):
        text = _KINDS["float"]
    elif kind in _LIMITS:
        limits = problem["ctx"].items()
        text = _LIMITS[kind].format(**{k: f"{v:g}" if isinstance(v, float) else v for k, v in limits})
    else:
        text = _KINDS.get(kind) or _KINDS.get(kind.split("_")[0], "")
    if not name:  # a rule over several parameters, written by the author
        return problem["msg"].removeprefix("Value error, ").rstrip(".") + "."
    if not text:
        return f"{name}: {problem['msg'].removeprefix('Value error, ').rstrip('.')}."
    if isinstance(given, str):
        given = f'"{given}"'
    return f"{name} {text}, not {given}."
