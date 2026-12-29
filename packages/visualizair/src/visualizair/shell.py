"""Commands in messages, written so that they can be copied into the terminal of this computer."""

from __future__ import annotations

import re
import shlex
import sys
from collections.abc import Iterable

_PLAIN = re.compile(r"[\w@%+=:,./\\~-]+")


def quote(word: str) -> str:
    """One word. Windows has two usual terminals, and only double quotes mean the same in both."""
    if sys.platform != "win32":
        return shlex.quote(word)
    return word if _PLAIN.fullmatch(word) else f'"{word}"'


def join(words: Iterable[str]) -> str:
    return " ".join(map(quote, words))
