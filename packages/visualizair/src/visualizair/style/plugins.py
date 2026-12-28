"""Settings of plugins. A plugin declares names, types and defaults in its own style.toml, a flat table:

    bubble  = "orange"      # a colour, because the default is one
    label   = "minutes"     # any text
    size    = 6
    animate = true

The user changes exactly these in the section [plugins.<id>] of the own file, optionally per mode.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from typing import Any, Literal

from .colors import ColorError, UnknownName, check_color, suggest

Setting = str | int | float | bool
#: Plugin id -> name -> value.
Settings = Mapping[str, Mapping[str, Setting]]

Kind = Literal["true or false", "a number", "a colour", "a text in quotes"]


def kind_of(value: Setting, palette: Collection[str]) -> Kind:
    """What a default allows. ``palette`` has the built-in names, so that a name of the user turns no text into a colour."""
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, int | float):
        return "a number"
    try:
        check_color(value, palette)
    except ColorError:
        return "a text in quotes"
    return "a colour"


def check_settings(
    section: Mapping[str, Any], defaults: Settings, built_in: Collection[str], names: Collection[str]
) -> Iterator[tuple[tuple[str, ...], str, Literal["error", "note"]]]:
    """(path, message, severity) for the mistakes in one [plugins]. ``names`` are all names of the palette."""
    for plugin, settings in section.items():
        if not isinstance(settings, dict):
            continue  # the schema reports wrong types that no plugin can have
        if plugin not in defaults:
            # It may only be missing on this computer, so the file stays usable.
            similar = suggest(plugin, [*defaults])
            yield (
                (plugin,),
                f'there is no plugin "{plugin}"{similar if "did you mean" in similar else ""}',
                "note",
            )
            continue
        known = defaults[plugin]
        for name, value in settings.items():
            path = (plugin, name)
            if name not in known:
                hint = suggest(name, [*known]) if known else ". The plugin has no settings"
                yield path, f'unknown name "{name}"{hint}', "error"
            elif isinstance(value, Setting) and (
                message := _mistake(value, kind_of(known[name], built_in), names)
            ):
                yield path, message, "error"


def _mistake(value: Any, wanted: Kind, names: Collection[str]) -> str:
    if wanted == "a colour":
        try:
            check_color(value, names)
        except UnknownName as error:
            return error.explain()
        except ColorError as error:
            return str(error)
        return ""
    if kind_of(value, ()) == wanted or (wanted == "a text in quotes" and isinstance(value, str)):
        return ""
    found = f'"{value}"' if isinstance(value, str) else str(value).lower()
    return f"expected {wanted} (found {found})"


def usable(
    section: Mapping[str, Any], defaults: Settings, built_in: Collection[str], names: Collection[str]
) -> dict[str, Any]:
    """What is still right of a [plugins] that was written for other versions of the plugins."""
    wrong = {path for path, *_ in check_settings(section, defaults, built_in, names)}
    return {
        plugin: {name: value for name, value in settings.items() if (plugin, name) not in wrong}
        for plugin, settings in section.items()
        if (plugin,) not in wrong
    }
