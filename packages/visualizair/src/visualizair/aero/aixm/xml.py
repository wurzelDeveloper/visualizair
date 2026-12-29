"""Access to AIXM files: one feature at a time, safely, and with an account of what nobody has read.

AIXM files are large and mostly made of things that are not needed here. So a file is never in memory as a whole: each
feature is turned into plain data (see ``content``), and its XML is thrown away. Files are untrusted: no DTD, no entities,
no network; libxml2's own limits on depth (256) and on the length of a text (10 MB) stay switched on.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterator
from pathlib import Path
from typing import BinaryIO

from lxml import etree

from ..model import AeroError

#: A whole country with everything in it has 74 MB.
MAX_BYTES = 1 << 30
_HREF = "{http://www.w3.org/1999/xlink}href"
_TITLE = "{http://www.w3.org/1999/xlink}title"
_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
_GML_ID = "{http://www.opengis.net/gml/3.2}id"


def local_name(element: etree._Element) -> str:
    return element.tag.rpartition("}")[2]


class Node:
    """An XML element by local names, so that all versions of the namespaces work.

    Elements without content (``xsi:nil``, or nothing in them) do not exist for the reader. A node remembers which of its
    children were asked for; ``unread`` lists the others.
    """

    __slots__ = ("_children", "_nodes", "element", "name")

    def __init__(self, element: etree._Element) -> None:
        self.element = element
        self.name = local_name(element)
        self._children: dict[str, list[etree._Element]] = {}
        self._nodes: dict[str, list[Node]] = {}
        for child in element:
            if isinstance(child.tag, str) and (len(child) or _has_content(child)):
                self._children.setdefault(local_name(child), []).append(child)

    def all(self, name: str) -> list[Node]:
        """The children with this name."""
        if name not in self._nodes:
            self._nodes[name] = [Node(child) for child in self._children.get(name, ())]
        return self._nodes[name]

    def one(self, *path: str) -> Node | None:
        """The first child with this name, or its child, and so on."""
        node = self
        for name in path:
            found = node.all(name)
            if not found:
                return None
            node = found[0]
        return node

    def children(self) -> Iterator[Node]:
        """All children, in the order of the file."""
        made = {node.element: node for name in self._children for node in self.all(name)}
        for child in self.element:
            if child in made:
                yield made[child]

    def text(self, *path: str) -> str | None:
        """The text in a child, None if there is none."""
        node = self.one(*path)
        return node.value if node else None

    @property
    def value(self) -> str | None:
        """The text in this element, with single spaces."""
        return " ".join((self.element.text or "").split()) or None

    @property
    def href(self) -> str | None:
        return self.element.get(_HREF)

    @property
    def title(self) -> str | None:
        """The name that some publishers write beside a reference."""
        return self.element.get(_TITLE)

    @property
    def gml_id(self) -> str | None:
        return self.element.get(_GML_ID)

    def attribute(self, name: str) -> str | None:
        return self.element.get(name)

    def inherited(self, name: str) -> str | None:
        """An attribute of this element or of the nearest one around it that has it."""
        element = self.element
        while element is not None:
            if value := element.get(name):
                return value
            element = element.getparent()
        return None

    def unread(self, path: str, found: Counter[str], skip: Collection[Node] = ()) -> None:
        """Counts the children that nobody has asked for, by path. ``skip``: what is not used on purpose."""
        for name, elements in self._children.items():
            if name in self._nodes:
                for node in self._nodes[name]:
                    if node not in skip:
                        node.unread(f"{path}/{name}", found, skip)
            elif count := sum(1 for element in elements if any(map(_has_content, element.iter("*")))):
                found[f"{path}/{name}"] += count


def _has_content(element: etree._Element) -> bool:
    if element.get(_NIL) in ("true", "1"):
        return False
    return bool((element.text and element.text.strip()) or element.get(_HREF))


def _is_closed(path: Path) -> bool:
    """Whether the end of the message is there. What the parser says about a file that is cut off depends on the place."""
    with path.open("rb") as file:
        file.seek(max(0, path.stat().st_size - 1000))
        return b"AIXMBasicMessage>" in file.read()


def read_features(
    path: Path,
    name: str,
    feature: Callable[[Node], None],
    metadata: Callable[[Node], None],
    check: Callable[[], None],
) -> None:
    """Calls ``feature`` for each feature of a file and ``metadata`` for what the file says about itself.

    ``name`` is for messages. ``check`` is called now and then and may raise, to stop. ``AeroError`` if the file is not well formed or not safe.
    """
    if path.stat().st_size > MAX_BYTES:
        raise AeroError(f"{name} is larger than {MAX_BYTES >> 20} MB. Divide it into several files.")
    # Opened here, so that it is closed when somebody stops in the middle: Windows deletes no file that is open.
    with path.open("rb") as file:
        _read_features(path, file, name, feature, metadata, check)


def _read_features(
    path: Path,
    file: BinaryIO,
    name: str,
    feature: Callable[[Node], None],
    metadata: Callable[[Node], None],
    check: Callable[[], None],
) -> None:
    events = etree.iterparse(
        file,
        events=("start", "end"),
        tag=("{*}AIXMBasicMessage", "{*}messageMetadata", "{*}hasMember"),
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        remove_comments=True,
        remove_pis=True,
        huge_tree=False,
    )
    seen = 0
    first = True
    try:
        for event, element in events:
            if first and element.getroottree().docinfo.internalDTD is not None:
                raise AeroError(
                    f"{name} has a document type definition (DTD), which AIXM files do not need. It is not read, "
                    "because such definitions can do harm."
                )
            first = False
            if event == "start":
                continue
            kind = local_name(element)
            if kind == "messageMetadata":
                metadata(Node(element))
            elif kind == "hasMember":
                for child in element:
                    if isinstance(child.tag, str):
                        feature(Node(child))
                seen += 1
                if seen % 256 == 0:
                    check()
            else:
                continue
            # Forget what has been read. The element itself is needed until the next one begins.
            element.clear()
            while (before := element.getprevious()) is not None:
                element.getparent().remove(before)
    except etree.XMLSyntaxError as error:
        why = str(error.msg)
        if not _is_closed(path):
            raise AeroError(
                f"{name} ends in the middle, so a part of it is missing. Download or copy it again."
            ) from error
        if "encoding" in why.lower():
            raise AeroError(f"{name} is written in another encoding than it says: {why}") from error
        raise AeroError(f"{name} is damaged or not XML: {why}") from error
