"""Where each value of a TOML text stands. ``tomllib`` gives no positions, and a message without a line is little help."""

from __future__ import annotations

import re
import tomllib
from bisect import bisect_right
from collections.abc import Iterator

Path = tuple[str | int, ...]

_BLANK = re.compile(r"(?:[ \t\n]|#[^\n]*)*")
_SPACE = re.compile(r"[ \t]*")
_BARE_KEY = re.compile(r"[^\s.=\]\"']+")
_STRINGS = (
    re.compile(r'"""(?:[^\\]|\\.)*?"{3,5}', re.DOTALL),
    re.compile(r"'''.*?'{3,5}", re.DOTALL),
    re.compile(r'"(?:[^"\\\n]|\\.)*"'),
    re.compile(r"'[^'\n]*'"),
)
_PLAIN_VALUE = re.compile(r"[^,\]}#\n]*")


class Positions:
    """Line of every key and list element. Elements of lists have their number in the path."""

    def __init__(self, text: str):
        """``text`` must be valid TOML, that is, ``tomllib`` has accepted it."""
        self._text = text.replace("\r\n", "\n")
        self._starts = [0, *(found.end() for found in re.finditer("\n", self._text))]
        self._at = 0
        self._last_table: dict[Path, int] = {}  # number of the current table, for each [[array of tables]]
        self.lines: dict[Path, int] = {}
        self._document()

    def line(self, path: Path) -> int | None:
        """Line of the value, or of the nearest section around it."""
        for end in range(len(path), 0, -1):
            if path[:end] in self.lines:
                return self.lines[path[:end]]
        return None

    def _document(self) -> None:
        section: Path = ()
        for _ in self._items(""):
            if self._skip("[["):
                section = self._header(is_array=True)
                self._skip("]]")
            elif self._skip("["):
                section = self._header(is_array=False)
                self._skip("]")
            else:
                self._assignment(section)

    def _items(self, end: str) -> Iterator[int]:
        """Goes from item to item, over blanks, comments and commas, until ``end`` or the end of the text."""
        number = 0
        before = -1
        while self._at > before:  # otherwise this class has misread something; better no line than no end
            before = self._at
            self._match(_BLANK)
            if self._skip(","):
                self._match(_BLANK)
            if self._at >= len(self._text) or (end and self._skip(end)):
                return
            yield number
            number += 1

    def _header(self, is_array: bool) -> Path:
        start = self._at
        path: Path = ()
        keys = self._keys()
        for i, key in enumerate(keys):
            path += (key,)
            self._record(path, start)
            if is_array and i == len(keys) - 1:
                self._last_table[path] = self._last_table.get(path, -1) + 1
            if path in self._last_table:
                path += (self._last_table[path],)
                self._record(path, start)
        return path

    def _assignment(self, section: Path) -> None:
        start = self._at
        path = section
        for key in self._keys():
            path += (key,)
            self._record(path, start)
        self._skip("=")
        self._match(_SPACE)
        self._value(path)

    def _value(self, path: Path) -> None:
        if self._skip("["):
            for number in self._items("]"):
                self._record((*path, number), self._at)
                self._value((*path, number))
        elif self._skip("{"):
            for _ in self._items("}"):
                self._assignment(path)
        elif not any(self._match(string) for string in _STRINGS):
            self._match(_PLAIN_VALUE)

    def _keys(self) -> list[str]:
        """A dotted key: a."b.c".d"""
        keys = []
        while True:
            self._match(_SPACE)
            if self._text[self._at] in "\"'":
                quoted = self._match(_STRINGS[2]) or self._match(_STRINGS[3])
                keys.append(tomllib.loads(f"key = {quoted}")["key"])
            else:
                keys.append(self._match(_BARE_KEY))
            self._match(_SPACE)
            if not self._skip("."):
                return keys

    def _record(self, path: Path, position: int) -> None:
        self.lines.setdefault(path, bisect_right(self._starts, position))

    def _match(self, pattern: re.Pattern[str]) -> str:
        found = pattern.match(self._text, self._at)
        if found is None:
            return ""
        self._at = found.end()
        return found.group()

    def _skip(self, text: str) -> bool:
        found = self._text.startswith(text, self._at)
        self._at += len(text) if found else 0
        return found
