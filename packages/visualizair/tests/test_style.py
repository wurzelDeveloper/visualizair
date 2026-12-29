"""Reading a style file: what wins, and what is said about mistakes."""

import json
import re
import time
import tomllib
from pathlib import Path

import pytest
import update_style_files

from visualizair import style
from visualizair.dataset import FLIGHT_COLUMNS, RESERVED_COLUMNS
from visualizair.style.check import MAX_BYTES
from visualizair.style.vocabulary import COLUMNS, VARIABLES

FT = 0.3048


@pytest.fixture
def load(tmp_path):
    """Loads a style from its text."""

    def load(text, **options):
        file = tmp_path / "style.toml"
        file.write_bytes(text if isinstance(text, bytes) else text.encode())
        return style.load(file, **options)

    return load


@pytest.fixture
def built_in(tmp_path):
    return style.load(tmp_path / "none.toml")


# ---------------------------------------------------------------- the built-in style and the files made from it


def test_without_a_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    look = style.load()
    assert (look.file, look.problems) == (None, ())
    assert style.default_path().is_relative_to(tmp_path)
    style.default_path().parent.mkdir(parents=True)
    style.default_path().write_text("[tracks]\nwidth = 3\n")
    assert style.load().dark["tracks"]["width"] == 3
    assert style.load().file == style.default_path()


@pytest.mark.parametrize("path", update_style_files.contents(), ids=lambda path: path.name)
def test_files_made_from_the_style_are_up_to_date(path):
    text = update_style_files.contents()[path]
    assert path.read_text("utf-8") == text, "run: .venv/bin/python tests/update_style_files.py"


def test_the_answer_is_plain_json_with_a_version(load, built_in):
    answer = load("[tracks]\nwidth = 3\n").answer()
    assert json.loads(json.dumps(answer, allow_nan=False)) == answer
    assert answer.keys() == {"file", "version", "dark", "light", "problems"}
    assert (
        answer["version"] == load("[tracks]\nwidth = 3\n").answer()["version"] != built_in.answer()["version"]
    )


def test_all_flight_columns_are_known():
    assert tuple(COLUMNS) == FLIGHT_COLUMNS


def test_no_column_of_a_source_can_be_mistaken_for_a_value_along_the_track():
    assert set(VARIABLES) <= RESERVED_COLUMNS


def test_every_colour_is_written_out(built_in):
    def texts(node, path=()):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from texts(value, (*path, key))
        elif isinstance(node, list):
            for value in node:
                yield from texts(value, path)
        elif isinstance(node, str) and path[-1] not in ("font", "unit", "type", "by", "scale", "opacity"):
            yield node

    for mode in (built_in.dark, built_in.light):
        assert all(re.fullmatch("#[0-9a-f]{6}", text) for text in texts(mode))
        assert all(len(scale["colors"]) == 256 for scale in mode["scales"].values())


# ---------------------------------------------------------------- what wins


def test_a_file_changes_only_what_it_names(load, built_in):
    look = load("version = 1\n[tracks]\nwidth = 3\n[tracks.selected]\nwidth = 5\n")
    assert look.problems == ()
    expected = json.loads(json.dumps(built_in.dark))
    expected["tracks"]["width"] = 3
    expected["tracks"]["selected"]["width"] = 5
    assert look.dark == expected


def test_a_section_for_one_mode(load, built_in):
    look = load('[light.palette]\norange = "#c2410c"\n[light.tracks]\nopacity = 0.3\n')
    assert look.light["palette"]["orange"] == "#c2410c"
    assert look.light["tracks"]["opacity"] == 0.3
    assert look.dark == built_in.dark


def test_the_opacity_can_be_automatic(load, built_in):
    assert built_in.dark["tracks"]["opacity"] == "auto"
    look = load('[tracks]\nopacity = 0.3\n[light.tracks]\nopacity = "auto"\n')
    assert look.problems == ()
    assert (look.dark["tracks"]["opacity"], look.light["tracks"]["opacity"]) == (0.3, "auto")


def test_the_own_file_beats_the_built_in_values_for_a_mode(load):
    """A plain section means both modes, although the built-in one names the colour per mode."""
    look = load('[palette]\norange = "#123456"\n[dark.palette]\nblue = "navy"\n')
    assert look.dark["palette"]["orange"] == look.light["palette"]["orange"] == "#123456"
    assert look.dark["palette"]["blue"] == "#000080" != look.light["palette"]["blue"]


def test_palette_names_reach_everything(load):
    look = load("""
[palette]
alarm = "RED"
warm  = "alarm"
blue  = "blue"          # the colour of CSS, not itself
[page]
error = "warm"
[scales.altitude]
colors  = ["warm", "#fff"]
missing = "alarm"
[tracks.color]
by = "classification"
values.VFR = "warm"
[[tracks.rules]]
when = { callsign = "DLH*" }
color = "alarm"
""")
    assert look.problems[0].severity == "note"
    dark = look.dark
    assert dark["palette"]["blue"] == dark["page"]["accent"] == "#0000ff"
    assert dark["page"]["error"] == dark["scales"]["altitude"]["missing"] == "#ff0000"
    assert dark["scales"]["altitude"]["colors"][0] == "#ff0000"
    assert dark["scales"]["altitude"]["colors"][-1] == "#ffffff"
    assert dark["tracks"]["color"] == {
        "by": "classification",
        "values": {"VFR": "#ff0000"},
        "other": dark["palette"]["grey"],
    }
    assert dark["tracks"]["rules"] == [{"when": {"callsign": "DLH*"}, "color": "#ff0000"}]


def test_rules_keep_their_order_and_mode(load):
    look = load("""
[[light.tracks.rules]]
when = { kind = "ground" }
show = false
[[tracks.rules]]
when = { kind = "flight" }
opacity = 0.1
""")
    assert [rule["when"]["kind"] for rule in look.light["tracks"]["rules"]] == ["flight", "ground"]
    assert [rule["when"]["kind"] for rule in look.dark["tracks"]["rules"]] == ["flight"]


def test_a_new_colour_replaces_the_old_one_as_a_whole(load):
    look = load('[tracks.color]\nby = "kind"\nvalues.ground = "red"\n[light.tracks]\ncolor = "red"\n')
    assert "scale" not in look.dark["tracks"]["color"]
    assert look.light["tracks"]["color"] == "#ff0000"


# ---------------------------------------------------------------- scales and units


def test_the_domain_is_converted_to_si(load, built_in):
    look = load("[scales.altitude]\ndomain = [0, 40000]\n")  # ft is the unit of the built-in scale
    assert look.dark["scales"]["altitude"]["domain"] == [0, pytest.approx(40000 * FT)]
    assert look.dark["scales"]["altitude"]["factor"] == pytest.approx(1 / FT)
    assert built_in.dark["scales"]["altitude"]["domain"] is None


def test_another_unit_alone_changes_the_legend_and_not_the_colours(load, built_in):
    look = load('[scales.speed]\nunit = "km/h"\n')
    assert look.dark["scales"]["speed"]["domain"] == built_in.dark["scales"]["speed"]["domain"]
    assert look.dark["scales"]["speed"]["factor"] == pytest.approx(3.6)


def test_a_scale_of_ones_own(load):
    look = load("""
[scales.duration]
colors = "viridis"
trim   = [0.5, 1.0]
domain = [1, 10]
unit   = "h"
type   = "log"
[tracks.color]
by    = "duration_s"
scale = "duration"
""")
    assert look.problems == ()
    scale = look.dark["scales"]["duration"]
    assert (scale["type"], scale["domain"], scale["unit"]) == ("log", [3600, 36000], "h")
    assert scale["colors"][-1] == "#fde725"
    assert scale["colors"][0] == "#21918d"  # the middle, between two of the 256
    assert scale["missing"] == look.dark["palette"]["grey"]


def test_the_well_known_colour_maps_are_scales_too(load):
    look = load('[tracks.color]\nby = "duration_s"\nscale = "viridis"\n[scales.magma]\ntype = "log"\n')
    assert look.problems == ()
    assert look.dark["tracks"]["color"] == {"by": "duration_s", "scale": "viridis"}
    assert look.light["scales"]["viridis"]["colors"][-1] == "#fde725"
    assert look.dark["scales"]["magma"]["type"] == "log"


def test_new_colours_drop_the_trim_of_the_old_ones(load):
    text = """
[scales.speed]
colors = "magma"
trim = [0.5, 1.0]
reverse = true
[dark.scales.speed]
colors = ["#000000", "#ffffff"]
"""
    look = load(text)
    assert look.dark["scales"]["speed"]["colors"][0] == "#000000"
    assert look.light["scales"]["speed"]["colors"][0] == "#fcfdbf"


# ---------------------------------------------------------------- mistakes


MISTAKES = {
    # sections and names
    "[track]\nwidth = 2\n": (1, "track", 'did you mean "tracks"'),
    "\n[tracks]\nlinewidth = 2\n": (3, "tracks.linewidth", 'did you mean "width"'),
    "[tracks.selected]\ncasing-width = 2\n": (
        2,
        "tracks.selected.casing-width",
        'did you mean "casing_width"',
    ),
    "[airports]\nsize = 3\n": (1, "airports", "not available yet"),
    '[airspaces.groups]\ncontroled = "red"\n': (2, "airspaces.groups.controled", 'did you mean "controlled"'),
    "[airspaces]\nfill_opacity = 2\n": (2, "airspaces.fill_opacity", "1"),
    '[procedures.kinds]\nstars = "red"\n': (2, "procedures.kinds.stars", 'did you mean "star"'),
    "[light.airports]\na = 1\n": (1, "light.airports", "not available yet"),
    "[dark.dark]\n": (1, "dark.dark", "unknown name"),
    "version = 2\n": (1, "version", "version 1"),
    "tracks = 5\n": (1, "tracks", "expected a section"),
    '[palette]\n"a b" = "red"\n': (2, "palette.a b", "begin with a letter"),
    # colours
    '[palette]\nx = "bluu"\n': (2, "palette.x", 'did you mean "blue"'),
    '[tracks]\ncolor = "#ff000080"\n': (2, "tracks.color", "opacity is always a separate number"),
    '[tracks]\ncolor = "none"\n': (2, "tracks.color", "opacity is always a separate number"),
    '[tracks]\ncolor = "#12345"\n': (2, "tracks.color", "six digits"),
    '[tracks]\ncolor = "rgb(1,2,3)"\n': (2, "tracks.color", "#rrggbb"),
    '[tracks]\ncolor = "C1"\n': (2, "tracks.color", "neither a colour"),
    '[tracks]\ncolor = "0.5"\n': (2, "tracks.color", "neither a colour"),
    '[tracks]\ncolor = "tab:blue"\n': (2, "tracks.color", "neither a colour"),
    "[tracks]\ncolor = 5\n": (2, "tracks.color", "colour in quotes"),
    '[page]\ntext = ["red"]\n': (2, "page.text", "colour in quotes"),
    '[dark.palette]\nx = "red"\n[tracks]\ncolor = "x"\n': (4, "tracks.color", "[dark.palette] only"),
    '[scales.speed]\ncolors = [\n"red",\n"rad"]\n': (4, "scales.speed.colors.2", "neither a colour"),
    # numbers
    "[tracks]\nopacity = 24\n": (2, "tracks.opacity", "must be at most 1 (found 24)"),
    "[tracks]\nopacity = -1\n": (2, "tracks.opacity", "must be at least 0"),
    '[tracks]\nopacity = "high"\n': (2, "tracks.opacity", 'a number from 0 to 1 or "auto"'),
    '[[tracks.rules]]\nwhen = { kind = "flight" }\nopacity = "auto"\n': (
        *(3, "tracks.rules.1.opacity", "expected a number"),
    ),
    '[tracks]\nwidth = "3"\n': (2, "tracks.width", 'expected a number (found "3")'),
    "[tracks]\nwidth = true\n": (2, "tracks.width", "expected a number (found true)"),
    "[tracks]\nwidth = nan\n": (2, "tracks.width", "expected a number"),
    f"[tracks]\nwidth = 1{'0' * 400}\n": (2, "tracks.width", ""),
    '[page]\nfont = "x; } body { display: none"\n': (2, "page.font", "names of fonts"),
    # scales
    '[scales.altitude]\ncolors = "virids"\n': (2, "scales.altitude.colors", 'did you mean "viridis"'),
    '[scales.altitude]\ncolors = ["red"]\n': (2, "scales.altitude.colors", "at least 2"),
    "[scales.altitude]\ncolors = 5\n": (2, "scales.altitude.colors", "expected a list"),
    '[scales.altitude]\nunit = "feet"\n': (2, "scales.altitude.unit", "not a known unit"),
    '[scales.altitude]\nunit = "<b>"\n': (2, "scales.altitude.unit", "not a known unit"),
    '[scales.altitude]\nunit = "kt"\n': (2, "scales.altitude.unit", "does not fit altitude"),
    '[scales.speed]\nunit = "m"\n': (2, "scales.speed.unit", "does not fit speed"),
    "[scales.time]\ndomain = [0, 5]\n": (2, "scales.time.domain", 'domain = "data"'),
    '[scales.speed]\ndomain = "data"\n': (2, "scales.speed.domain", "give two numbers"),
    "[scales.altitude]\ndomain = [45000, 0]\n": (2, "scales.altitude.domain", "reverse = true"),
    "[scales.altitude]\ndomain = [0]\n": (2, "scales.altitude.domain", "two numbers"),
    "[scales.altitude]\ndomain = [0, inf]\n": (2, "scales.altitude.domain", "two numbers"),
    '[scales.altitude]\ntype = "log"\ndomain = [0, 9]\n': (3, "scales.altitude.domain", "log scale has no 0"),
    "[scales.altitude]\ntrim = [0.8, 0.2]\n": (2, "scales.altitude.trim", "smaller one first"),
    "[scales.altitude]\ndomian = [0, 1]\n": (2, "scales.altitude.domian", 'did you mean "domain"'),
    "[scales.mine]\ndomain = [0, 1]\n": (1, "scales.mine", "colors is missing"),
    # colour from data
    '[tracks]\ncolor = { by = "altitude", scale = "altitud" }\n': (
        2,
        "tracks.color.scale",
        'mean "altitude"',
    ),
    '[tracks]\ncolor = { by = "speed", scale = "altitude" }\n': (
        2,
        "tracks.color.scale",
        "does not fit speed",
    ),
    '[tracks]\ncolor = { by = "duration_s", scale = "speed" }\n': (2, "tracks.color.scale", "does not fit"),
    '[tracks]\ncolor = { by = "kind", scale = "speed" }\n': (2, "tracks.color.scale", "kind is text"),
    '[tracks]\ncolor = { by = "altitude", values = { a = "red" } }\n': (
        2,
        "tracks.color.values",
        "along the track",
    ),
    '[tracks]\ncolor = { scale = "speed" }\n': (2, "tracks.color.by", '"by" is missing'),
    '[tracks]\ncolor = { by = "x", scale = "speed", values = {} }\n': (2, "tracks.color", "either scale"),
    '[tracks.color]\nby = "end_reason"\nvalues.grond = "red"\n': (
        3,
        "tracks.color.values.grond",
        'mean "ground"',
    ),
    '[tracks.color]\nby = "callsign"\nvalues."DLH*" = "red"\n': (
        3,
        "tracks.color.values.DLH*",
        "[[tracks.rules]]",
    ),
}


@pytest.mark.parametrize("text", MISTAKES)
def test_a_mistake_is_explained_with_its_line(load, built_in, text):
    line, path, message = MISTAKES[text]
    look = load(text)
    errors = [problem for problem in look.problems if problem.severity == "error"]
    assert [(error.line, error.path) for error in errors] == [(line, path)]
    assert message in errors[0].message
    assert look.dark == built_in.dark  # the file is not used


WHEN_MISTAKES = {
    'kind = "fligt"': ("kind", 'did you mean "flight"'),
    'kind = "Flight"': ("kind", 'did you mean "flight"'),
    'kind = "x*"': ("kind", "Known: flight, ground, vehicle"),
    'kind = ["flight", "grund"]': ("kind.2", 'did you mean "ground"'),
    'start_reason = "area edge"': ("start_reason", 'did you mean "area_edge"'),
    "callsign = 123": ("callsign", 'write "123" in quotes'),
    "callsign = { min = 3 }": ("callsign", "is text"),
    'callsign = ""': ("callsign", "empty text"),
    'callsigns = "DLH*"': ("callsigns", "is a number"),
    'icao24 = "3C6444"': ("icao24", 'write "3c6444"'),
    'altitude_max_m = "high"': ("altitude_max_m", "is a number"),
    "altitude_max_m = { min = 9000, max = 100 }": ("altitude_max_m", "min is greater than max"),
    "altitude_max_m = { mim = 3 }": ("altitude_max_m.mim", 'did you mean "min"'),
    "altitude_max_m = {}": ("altitude_max_m", "give min, max or both"),
    "altitude_max_m = [{ min = 3 }]": ("altitude_max_m.1", "expected a text in quotes, a number"),
    "altitude_max_m = []": ("altitude_max_m", "at least 1"),
    'altitude_max_m = { min = "3" }': ("altitude_max_m.min", "expected a number"),
    "start = 2026-09-18T06:00:00Z": ("start", "seconds since 1970"),
    "start = { min = 2026-09-18 }": ("start.min", "seconds since 1970"),
}


@pytest.mark.parametrize("condition", WHEN_MISTAKES)
def test_mistakes_in_conditions(load, condition):
    path, message = WHEN_MISTAKES[condition]
    look = load(
        f'[[tracks.rules]]\nwhen = {{ kind = "flight" }}\nopacity = 1\n\n[[light.tracks.rules]]\nopacity = 1\nwhen.{condition}\n'
    )
    assert [(problem.line, problem.path) for problem in look.problems] == [
        (7, f"light.tracks.rules.1.when.{path}")
    ]
    assert message in look.problems[0].message


@pytest.mark.parametrize(
    ("rule", "path", "message"),
    [
        ('when = { kind = "ground" }\nwidth = 3', "width", "the same for all tracks"),
        ('when = { kind = "ground" }\nvisible = false', "visible", "show = false"),
        ('when = { kind = "ground" }\nshow = true', "show", "only show = false exists"),
        ('when = { kind = "ground" }\ncolor = { by = "speed" }', "color", "colour in quotes"),
        ('color = "red"', "when", '"when" is missing'),
        ('when = { kind = "ground" }', "", "changes nothing"),
    ],
)
def test_mistakes_in_rules(load, rule, path, message):
    problems = load(f"[[tracks.rules]]\n{rule}\n").problems
    assert [problem.path for problem in problems if message in problem.message] == [
        f"tracks.rules.1.{path}".rstrip(".")
    ]


def test_palette_names_in_a_circle(load):
    look = load('[palette]\na = "b"\nb = "a"\nc = "a"\n')
    assert [(problem.line, problem.path) for problem in look.problems] == [
        (2, "palette.a"),
        (3, "palette.b"),
        (4, "palette.c"),
    ]
    assert "b -> a -> b" in look.problems[0].message


def test_all_mistakes_are_reported_at_once(load):
    look = load("""\
[palette]
warm = "oringe"
[tracks]
widht = 3
[tracks.color]
by = "kind"
values.fligt = "blue"
[[tracks.rules]]
when = { kind = "grund" }
color = "wrm"
""")
    assert [problem.line for problem in look.problems] == [2, 4, 7, 9, 10]


def test_a_column_that_only_some_datasets_have_is_a_note(load):
    look = load(
        '[[tracks.rules]]\nwhen = { callsing = "DLH*" }\nopacity = 1\n[tracks.color]\nby = "classification"\n'
    )
    assert [(problem.severity, problem.line, problem.column) for problem in look.problems] == [
        ("note", 2, "callsing"),
        ("note", 5, "classification"),
    ]
    assert 'did you mean "callsign"' in look.problems[0].message
    assert look.dark["tracks"]["color"]["by"] == "classification"  # the file is used
    assert look.answer()["problems"][0]["column"] == "callsing"


# ---------------------------------------------------------------- settings of plugins

PLUGINS = {"slow-traffic": {"bubble": "orange", "label": "minutes", "size": 6, "animate": True}, "plain": {}}


def test_settings_of_plugins_have_their_defaults(load, built_in, tmp_path):
    assert built_in.dark["plugins"] == {}
    for look in (style.load(tmp_path / "none.toml", plugins=PLUGINS), load("", plugins=PLUGINS)):
        for mode in (look.dark, look.light):
            settings = {"bubble": mode["palette"]["orange"], "label": "minutes", "size": 6, "animate": True}
            assert mode["plugins"] == {"slow-traffic": settings, "plain": {}}


def test_the_file_changes_settings_of_plugins(load):
    look = load(
        """
[palette]
orange = "#111111"
[dark.palette]
mine = "#222222"
[plugins.slow-traffic]
size = 8.5
label = "red"           # stays a text, because the default is one
[dark.plugins.slow-traffic]
bubble = "mine"
animate = false
""",
        plugins=PLUGINS,
    )
    assert look.problems == ()
    dark, light = (mode["plugins"]["slow-traffic"] for mode in (look.dark, look.light))
    assert dark == {"bubble": "#222222", "label": "red", "size": 8.5, "animate": False}
    assert light == {"bubble": "#111111", "label": "red", "size": 8.5, "animate": True}
    assert look.answer()["dark"]["plugins"]["slow-traffic"] == dark


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ('bubbel = "red"', 'unknown name "bubbel", did you mean "bubble"?'),
        ('bubble = "blu"', 'did you mean "blue"'),
        ("bubble = 5", "expected a colour in quotes"),
        ('bubble = "mine"', "[dark.palette] only"),
        ('size = "6"', 'expected a number (found "6")'),
        ("size = true", "expected a number (found true)"),
        ("size = nan", "expected a text in quotes, a number, true or false"),
        ("size = [6]", "expected a text in quotes, a number, true or false"),
        ("animate = 1", "expected true or false (found 1)"),
        ("label = 5", "expected a text in quotes (found 5)"),
        ("label = 2026-01-01", "a date is not possible here"),
    ],
)
def test_mistakes_in_settings_of_plugins(load, setting, message):
    look = load(f'[dark.palette]\nmine = "red"\n[plugins.slow-traffic]\n{setting}\n', plugins=PLUGINS)
    (problem,) = look.problems
    name = setting.split()[0]
    assert (problem.line, problem.path) == (4, f"plugins.slow-traffic.{name}")
    assert message in problem.message and problem.severity == "error"
    assert look.dark["plugins"]["slow-traffic"]["size"] == 6


def test_a_plugin_that_is_not_there_is_a_note(load):
    text = "[tracks]\nwidth = 3\n[plugins.slow-trafic]\nsize = 3\n[plugins.other]\nx = 1\n[plugins.plain]\ny = 1\n"
    look = load(text, plugins=PLUGINS)
    assert [(problem.line, problem.severity) for problem in look.problems] == [
        (3, "note"),
        (5, "note"),
        (8, "error"),
    ]
    assert 'did you mean "slow-traffic"' in look.problems[0].message
    look = load(text.replace("y = 1", ""), plugins=PLUGINS)
    assert look.dark["tracks"]["width"] == 3
    assert load(text).problems == ()  # who does not know the plugins cannot judge


def test_a_mistake_keeps_the_last_settings_that_still_fit_the_plugin(load):
    assert load('[plugins.slow-traffic]\nsize = 9\nbubble = "red"\n', plugins=PLUGINS).problems == ()
    newer = {"slow-traffic": {"bubble": "blue", "size": "large"}}
    look = load("[plugins.slow-traffic]\nsize = 9\n", plugins=newer)
    assert len(look.problems) == 1
    assert look.dark["plugins"] == {"slow-traffic": {"bubble": "#ff0000", "size": "large"}}


def test_what_a_plugin_declares(tmp_path):
    file = tmp_path / "style.toml"
    file.write_text('bubble = "orange"\nsize = 6\nlist = [1]\n"a b" = 1\n[section]\nx = 1\n')
    values, problems = style.plugin_defaults(file)
    assert values == {"bubble": "orange", "size": 6}
    assert [(problem.line, problem.path) for problem in problems] == [(3, "list"), (4, "a b"), (5, "section")]
    file.write_text("size = \n")
    assert style.plugin_defaults(file)[0] == {}
    assert style.plugin_defaults(file)[1][0].line == 1
    assert "cannot read" in style.plugin_defaults(tmp_path / "none.toml")[1][0].message


# ---------------------------------------------------------------- files that cannot be read


@pytest.mark.parametrize(
    ("content", "line", "message"),
    [
        ("[tracks]\ncolor = #ff0000\n", 2, "colours need quotes"),
        ("[tracks]\ncolor = red\n", 2, "texts need quotes"),
        ("[tracks]\nwidth = 1\nwidth = 2\n", 3, "not valid TOML"),
        ('[tracks]\ncolor = "red\n', 2, "not valid TOML"),
        ("# Übersicht\n".encode("latin-1"), 1, "UTF-8"),
        (b"[tracks]\nwidth = 2\n# \xff\xfe\n", 3, "UTF-8"),
        ("# x\n".encode("utf-16"), 1, "UTF-8"),
        (b"\x00\x01", 1, "not valid TOML"),
        ("x = " + "[" * 100_000, None, "nested too deeply"),
        ("x = 2026-02-30\n", 1, "not valid TOML"),
        (f"x = {'9' * 5000}\n", None, "too many digits"),
        (b"#" * (MAX_BYTES + 1), None, "too large"),
    ],
)
def test_unreadable_content_is_a_problem_and_no_crash(load, built_in, content, line, message):
    look = load(content)
    assert look.dark == built_in.dark
    assert message in look.problems[0].message
    if line:
        assert look.problems[0].line == line
    json.dumps(look.answer(), allow_nan=False)


def test_a_file_full_of_mistakes_is_checked_quickly(load):
    """From a stranger, or made by a program. Each of these took minutes, for a file of the size that is allowed."""
    contents = {
        "colours": "[palette]\n" + "".join(f'x{i:05}="y{i:05}"\n' for i in range(25_000)),
        "names": "[tracks]\n" + "".join(f"widt{i:05}=1\n" for i in range(35_000)),
        "units": "".join(f'[scales.s{i:05}]\nunit="fee{i}"\n' for i in range(14_000)),
        "values": '[tracks.color]\nby="end_reason"\n'
        + "".join(f"values.g{i}='red'\n" for i in range(24_000)),
        "columns": "[[tracks.rules]]\nshow=false\n" + "".join(f"when.colum{i}=1\n" for i in range(24_000)),
    }
    for name, text in contents.items():
        assert len(text) < MAX_BYTES
        start = time.monotonic()
        problems = load(text).problems
        assert time.monotonic() - start < 10, name  # about a second, but the computer may be busy
        assert len(problems) == 101 and "no further ones" in problems[-1].message, name


def test_the_number_of_patterns_is_limited(load):
    """Each one is compared with every flight in the browser. Texts without a star are only looked up."""
    many = ", ".join(f'"DLH{i}"' for i in range(1000))
    assert load(f"[[tracks.rules]]\nwhen = {{ callsign = [{many}] }}\nshow = false\n").problems == ()
    patterns = ", ".join(f'"DLH{i}*"' for i in range(300))
    rule = f"[[tracks.rules]]\nwhen = {{ callsign = [{patterns}] }}\nshow = false\n"
    assert load(rule).problems == ()
    (problem,) = load(rule * 2).problems
    assert (
        problem.path == "tracks.rules" and "at most 500 texts" in problem.message and "600" in problem.message
    )


def test_a_configuration_folder_without_permission_is_no_file(monkeypatch, built_in):
    def refuse(*_, **__):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "exists", refuse)  # what it does before Python 3.12
    monkeypatch.setenv("XDG_CONFIG_HOME", "/nowhere")
    assert style.load().problems == ()


def test_a_table_over_several_lines(load):
    """TOML 1.1 allows it, and Python from 3.15 on. Before, the message must help."""
    text = '[tracks]\ncolor = {\n  by = "kind",\n  other = "red",\n}\n'
    look = load(text)
    try:
        tomllib.loads(text)
        assert look.dark["tracks"]["color"]["other"] == "#ff0000"
    except tomllib.TOMLDecodeError:
        assert "[tracks.color]" in look.problems[0].message


@pytest.mark.parametrize("make", [lambda path: path.mkdir(), lambda path: None], ids=["folder", "missing"])
def test_no_file(tmp_path, built_in, make):
    path = tmp_path / "style.toml"
    make(path)
    look = style.load(path)
    assert look.problems[0].severity == "error"
    assert look.dark == built_in.dark
    assert look.file == path


def test_the_byte_order_mark_of_windows_editors_is_no_mistake(load):
    assert load(b"\xef\xbb\xbf[tracks]\nwidth = 3\n").dark["tracks"]["width"] == 3


def test_the_last_working_style_stays_until_the_file_is_right_again(load):
    assert load("[tracks]\nwidth = 3\n").dark["tracks"]["width"] == 3
    broken = load("[tracks]\nwidth = \n")
    assert broken.dark["tracks"]["width"] == 3
    assert broken.problems
    assert load("[tracks]\nwidth = 4 # Ü\n".encode("latin-1")).dark["tracks"]["width"] == 3
    fixed = load("[tracks]\nwidth = 4\n")
    assert (fixed.dark["tracks"]["width"], fixed.problems) == (4, ())


# ---------------------------------------------------------------- charts


def test_colours_for_charts(load):
    look = load('[palette]\nmine = "orange"\n')
    assert look.color("mine") == look.light["palette"]["orange"]
    assert load("", mode="dark").color("blue") == look.dark["palette"]["blue"]
    assert look.color("navy") == "#000080"
    with pytest.raises(ValueError, match='did you mean "mine"'):
        look.color("mien")
    with pytest.raises(ValueError, match="mode"):
        style.load(mode="auto")


def test_flights_look_as_on_the_map(load):
    look = load(
        '[tracks]\ncolor = "red"\nopacity = 0.5\n[[tracks.rules]]\nwhen = { kind = "ground" }\nshow = false\n'
    )
    assert look.flights([{"kind": "flight"}, {"kind": "ground"}]) == [("#ff0000", 0.5), ("#ff0000", 0)]


def test_matplotlib(built_in):
    pytest.importorskip("matplotlib")
    colors = pytest.importorskip("matplotlib.colors")
    cmap = built_in.cmap("altitude")
    assert colors.to_hex(cmap(0.0)) == built_in.light["scales"]["altitude"]["colors"][0]
    assert colors.to_hex(cmap(float("nan"))) == built_in.light["scales"]["altitude"]["missing"]
    assert built_in.norm("speed")(550) == pytest.approx(1)
    assert built_in.norm("speed", unit="m/s")(550 * 1852 / 3600) == pytest.approx(1)
    feet = [*map(float, range(25, 41100, 100)), float("nan")]
    norm = built_in.norm("altitude", feet)
    assert (norm.vmin, norm.vmax) == (pytest.approx(0), pytest.approx(41000))
    metres = built_in.norm("altitude", [value * FT for value in feet], unit="m")
    assert metres.vmax == pytest.approx(41000 * FT)
    with pytest.raises(ValueError, match="pass the values"):
        built_in.norm("altitude")
    with pytest.raises(ValueError, match="does not fit"):
        built_in.norm("altitude", unit="kt")
    with pytest.raises(ValueError, match='did you mean "altitude"'):
        built_in.cmap("altitud")
