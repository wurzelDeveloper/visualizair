"""Notes of AIXM. Many publishers put into them what has no other place, so every note ends up somewhere."""

from __future__ import annotations

import html
import re
from collections.abc import Collection
from dataclasses import dataclass

from . import codes
from .xml import Node

_TAGS = re.compile(r"</?(?:p|br|a|b|i|u|em|strong|ul|ol|li|span|div)\b[^<>]*>", re.IGNORECASE)


@dataclass
class Notes:
    """Pairs of the property that a note is about, in small letters and "" if none, and its text."""

    pairs: list[tuple[str, str]]

    def take(self, *properties: str) -> list[str]:
        """The texts about these properties. They are gone then."""
        found = [text for about, text in self.pairs if about in properties]
        self.pairs = [pair for pair in self.pairs if pair[0] not in properties]
        return found

    def limit(self, side: str) -> list[str]:
        """What is said about the lower or the upper limit."""
        return self.take(*(name for name, meant in codes.LIMIT_NOTES.items() if meant == side))

    def rest(self) -> list[str]:
        """What nobody has taken."""
        rest = [text for about, text in self.pairs if about not in codes.REPEATED_NOTES]
        self.pairs = []
        return rest


def read_notes(node: Node, without: Collection[str] = ()) -> Notes:
    """The annotations of an element. ``without``: purposes of notes that nobody needs."""
    pairs = []
    for note in (note for annotation in node.all("annotation") for note in annotation.all("Note")):
        about = (note.text("propertyName") or "").lower()
        purpose = note.text("purpose")
        for text in (text for given in note.all("translatedNote") for text in given.all("LinguisticNote")):
            words = _plain(text.text("note") or "")
            if words and words not in codes.EMPTY_NOTES and purpose not in without:
                pairs.append((about, words))
    return Notes(pairs)


def _plain(text: str) -> str:
    """Without the HTML and the empty separators that some databases leave in their notes."""
    if "<" in text or "&" in text:
        text = html.unescape(_TAGS.sub(" ", text))
    return " ".join(text.split()).strip("; ")
