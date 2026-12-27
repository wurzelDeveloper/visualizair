"""Line numbers in TOML. The expected line of each value is written in the text itself, as "L<number>"."""

import tomllib

import pytest

from visualizair.style.positions import Positions

TEXTS = {
    "sections, dotted and quoted keys": """\
a = "L1"
[section]          # a comment with [brackets] and key = "value"
b = "L3"
c.d."e.f" = "L4"
"quoted # key" = "L5"
'single.quoted' = "L6"
"with \\" quote" = "L7"
"\\u00fcber" = "L8"

[ section . "sub.section" ]
x = "L11"
""",
    "arrays of tables, also nested ones": """\
[[tracks.rules]]
name = "L2"
[[tracks.rules]]
name = "L4"
[tracks.rules.when]
callsign = "L6"
[[tracks.rules.parts]]
name = "L8"
[[tracks.rules.parts]]
name = "L10"
[[tracks.rules]]
name = "L12"
[[tracks.rules.parts]]
name = "L14"
""",
    "inline tables and lists over several lines": """\
one = { a = "L1", b.c = "L1", d = { e = "L1" } }
list = [
  "L3", "L3",
  # "a comment", with ] and }
  [ "L5", { x = "L5" } ],

  { y = "L7" },   # the last comma is allowed
]
after = "L9"
empty = []
none = {}
last = "L12"
""",
    "strings over several lines, with everything that looks like TOML": '''\
text = """
[no.section]
key = "no key" \\""" still inside
# no comment"""
after = "L5"
literal = \'\'\'
"""
[[no.section]] \'\' quote
\'\'\'
more = "L10"
short = ["""a""", \'\'\'b\'\'\', "", \'\', """ends with a quote"""", "L11"]
last = "L12"
''',
    "other values": """\
numbers = [1_000, -2.5e3, inf, 0xff]
dates = [2026-09-18T06:00:00Z, 2026-09-18 06:00:00, 06:00:00]
flag = true # comment, with commas = [
x = "L4"
""",
}


def leaves(value, path=()):
    """All paths of a document with their values, sections and lists included."""
    if path:
        yield path, value
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in items:
        yield from leaves(child, (*path, key))


@pytest.mark.parametrize("text", TEXTS.values(), ids=TEXTS)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_every_value_has_its_line(text, newline):
    text = text.replace("\n", newline)
    document = dict(leaves(tomllib.loads(text)))
    positions = Positions(text)
    assert set(positions.lines) == set(document)
    marked = {path: value for path, value in document.items() if isinstance(value, str) and value[:1] == "L"}
    assert marked
    assert {path: f"L{positions.lines[path]}" for path in marked} == marked


def test_the_nearest_section_stands_in_for_what_is_not_there():
    positions = Positions("\n[a.b]\nc = 1\n")
    assert positions.line(("a", "b", "c", "missing")) == 3
    assert positions.line(("a", "b", "other")) == 2
    assert positions.line(("z",)) is None


def test_a_text_without_values():
    assert Positions("# nothing\n\n").lines == {}
    assert Positions("").lines == {}
