"""Colours: reading them, and mixing them in OKLab, where equal steps look equal."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from difflib import get_close_matches
from itertools import pairwise

from .color_data import CSS_COLORS, NAMED_SCALES

_HEX = re.compile(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
_HEX_WITH_OPACITY = re.compile(r"#([0-9a-fA-F]{4}|[0-9a-fA-F]{8})")

#: Among more names than a usable file can have, no similar one is looked for.
MAX_KNOWN = 1000

Lab = tuple[float, float, float]


class UnknownName(ValueError):
    """``word`` is none of ``known``. ``explain`` adds the most similar name, which takes time, so only when shown."""

    def __init__(self, message: str, word: str, known: Collection[str]):
        super().__init__(message)
        self.word = word
        self.known = known

    def explain(self) -> str:
        return f"{self}{suggest(self.word, list(self.known))}"


class ColorError(ValueError):
    pass


class UnknownColor(ColorError, UnknownName):
    def explain(self) -> str:
        return f"{self}{suggest(self.word, [*self.known, *CSS_COLORS])}"


def check_color(text: object, names: Collection[str]) -> None:
    """Raises ``ColorError`` unless ``text`` is "#rrggbb", "#rgb", one of ``names`` or a colour name of CSS."""
    if not isinstance(text, str):
        raise ColorError('expected a colour in quotes, such as "#338ced" or "orange"')
    if text in names or text.lower() in CSS_COLORS or _HEX.fullmatch(text):
        return
    if _HEX_WITH_OPACITY.fullmatch(text) or text.lower() in ("none", "transparent"):
        raise ColorError(f'"{text}" is not possible: opacity is always a separate number, 0 hides')
    if text.startswith("#"):
        raise ColorError(f'"{text}" is not a colour: write # and six digits from 0 to f, such as "#338ced"')
    if "(" in text:
        raise ColorError(f'"{text}" is not possible: write colours as "#rrggbb"')
    raise UnknownColor(f'"{text}" is neither a colour nor a name in [palette]', text, names)


def to_hex(text: str) -> str:
    """A checked colour that is not a palette name, as "#rrggbb" in lower case."""
    if text.lower() in CSS_COLORS:
        return CSS_COLORS[text.lower()]
    digits = text[1:].lower()
    return "#" + ("".join(2 * digit for digit in digits) if len(digits) == 3 else digits)


def suggest(word: str, known: Sequence[str]) -> str:
    """The end of a message: the most similar name, or all of them if there are few."""
    if len(known) > MAX_KNOWN:
        return ""
    same = [name for name in known if name.lower() == word.lower()]
    similar = same or get_close_matches(word, known, 1)
    if similar:
        return f', did you mean "{similar[0]}"?'
    return f". Known: {', '.join(known)}" if 0 < len(known) <= 40 else ""


def color_scale(
    colors: str | Sequence[str], trim: Sequence[float], reverse: bool, count: int = 256
) -> list[str]:
    """``count`` colours of a named scale or between the given ones, which are evenly spaced."""
    points = [to_lab(color) for color in (NAMED_SCALES[colors] if isinstance(colors, str) else colors)]
    first, last = trim
    shares = [first + (last - first) * i / (count - 1) for i in range(count)]
    if reverse:
        shares.reverse()
    segments = list(pairwise(points))
    scale = []
    for share in shares:
        position = share * len(segments)
        number = min(int(position), len(segments) - 1)
        start, end = segments[number]
        rest = position - number
        scale.append(from_lab(tuple(a + (b - a) * rest for a, b in zip(start, end, strict=True))))
    return scale


# Matrices and formulas: Björn Ottosson, "A perceptual color space for image processing", 2020 (public domain).
def to_lab(color: str) -> Lab:
    red, green, blue = (to_linear(int(color[i : i + 2], 16) / 255) for i in (1, 3, 5))
    long = (0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue) ** (1 / 3)
    medium = (0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue) ** (1 / 3)
    short = (0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue) ** (1 / 3)
    return (
        0.2104542553 * long + 0.7936177850 * medium - 0.0040720468 * short,
        1.9779984951 * long - 2.4285922050 * medium + 0.4505937099 * short,
        0.0259040371 * long + 0.7827717662 * medium - 0.8086757660 * short,
    )


def from_lab(lab: Lab) -> str:
    lightness, a, b = lab
    long = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    medium = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    short = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    channels = (
        4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short,
        -1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short,
        -0.0041960863 * long - 0.7034186147 * medium + 1.7076147010 * short,
    )
    return "#" + "".join(f"{round(255 * _to_gamma(min(1.0, max(0.0, value)))):02x}" for value in channels)


def to_linear(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _to_gamma(value: float) -> float:
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
