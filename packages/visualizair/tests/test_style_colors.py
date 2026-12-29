"""Can the built-in colours be told apart and read? In both modes, for normal and for colour-blind eyes."""

from itertools import combinations, pairwise

import pytest

from visualizair import style
from visualizair.aero import GROUPS
from visualizair.aero.model import PROCEDURE_KINDS
from visualizair.style.colors import from_lab, to_lab, to_linear
from visualizair.style.flights import CATEGORIES

MODES = ("dark", "light")
SCALES = ("altitude", "speed", "vertical_rate", "time", "number", "density")

#: Machado, Oliveira, Fernandes: "A physiologically-based model for simulation of color vision deficiency", 2009,
#: complete loss of one receptor, for linear RGB.
VISION = {
    "normal": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}
RED_GREEN = ("normal", "protanopia", "deuteranopia")


@pytest.fixture(scope="module", params=MODES)
def look(request):
    return getattr(style.load("does-not-exist"), request.param)


def linear(color):
    return [to_linear(int(color[i : i + 2], 16) / 255) for i in (1, 3, 5)]


def seen(color, vision):
    """The colour as OKLab × 100. About 2 is the smallest difference one sees side by side, 8 is safe for thin lines."""
    channels = linear(color)
    mixed = [sum(m * c for m, c in zip(row, channels, strict=True)) for row in VISION[vision]]
    digits = [round(255 * gamma(min(1, max(0, value)))) for value in mixed]
    return [100 * value for value in to_lab("#" + "".join(f"{digit:02x}" for digit in digits))]


def gamma(value):
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def difference(one, other, vision):
    return sum((a - b) ** 2 for a, b in zip(seen(one, vision), seen(other, vision), strict=True)) ** 0.5


def contrast(one, other):
    """WCAG 2: 4.5 for text, 3 for lines and symbols."""
    light, dark = sorted(
        (0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in (linear(one), linear(other))), reverse=True
    )
    return (light + 0.05) / (dark + 0.05)


def test_the_measures_are_right():
    assert contrast("#ffffff", "#000000") == pytest.approx(21)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
    assert difference("#ffffff", "#000000", "normal") == pytest.approx(100, abs=0.1)
    # The textbook case: a red and a green that only normal eyes tell apart.
    assert difference("#b05a00", "#5a7d00", "normal") > 2.5 * difference("#b05a00", "#5a7d00", "deuteranopia")
    assert from_lab(to_lab("#338ced")) == "#338ced"


@pytest.mark.parametrize("text", ["text", "text_muted", "accent", "warning", "error"])
@pytest.mark.parametrize("surface", ["background", "panel", "hover", "selected"])
def test_text_is_readable(look, text, surface):
    assert contrast(look["page"][text], look["page"][surface]) >= 4.5


def test_text_on_buttons_and_edges_of_inputs(look):
    page = look["page"]
    assert contrast(page["accent_text"], page["accent"]) >= 4.5
    assert contrast(page["control"], page["panel"]) >= 3


def test_labels_of_the_map(look):
    basemap = look["basemap"]
    for ground in ("land", "water", "urban", "label_halo"):
        assert contrast(basemap["labels"], basemap[ground]) >= 4.5


def test_the_background_stays_in_the_background(look):
    basemap = look["basemap"]
    for name in ("urban", "rivers", "roads", "regions", "borders"):
        assert contrast(basemap[name], basemap["land"]) < 3.2
    assert difference(basemap["land"], basemap["water"], "normal") > 3


def test_colours_for_values_differ_for_everyone(look):
    colors = {name: look["palette"][name] for name in (*CATEGORIES, "grey")}
    for one, other in combinations(colors, 2):
        for vision in RED_GREEN:
            assert difference(colors[one], colors[other], vision) >= 10, (one, other, vision)
        assert difference(colors[one], colors[other], "tritanopia") >= 7.5, (one, other)


def test_colours_for_values_show_on_the_map(look):
    for name in (*CATEGORIES, "grey", "ink"):
        assert contrast(look["palette"][name], look["basemap"]["land"]) >= 3, name
        assert contrast(look["palette"][name], look["basemap"]["water"]) >= 2.8, name


@pytest.mark.parametrize("name", SCALES)
def test_every_colour_of_a_scale_shows_on_the_map(look, name):
    scale = look["scales"][name]
    for color in (*scale["colors"], scale["missing"]):
        assert contrast(color, look["basemap"]["land"]) >= 3
        assert contrast(color, look["basemap"]["water"]) >= 2.75


@pytest.mark.parametrize("name", SCALES)
@pytest.mark.parametrize("vision", VISION)
def test_equal_steps_of_a_scale_look_different(look, name, vision):
    """An eighth of the altitude scale is 5,000 ft in the Germany day."""
    colors = look["scales"][name]["colors"]
    steps = [difference(colors[i], colors[i + 32], vision) for i in range(0, 256 - 32, 8)]
    assert max(steps) <= 11  # no jump that looks like a border in the data
    if (name, vision) == (
        "vertical_rate",
        "tritanopia",
    ):  # rare, and only the pale middle is hard to tell apart
        assert min(difference(colors[128], colors[end], vision) for end in (0, 255)) >= 8
    else:
        assert min(steps) >= 2.8


@pytest.mark.parametrize("name", [name for name in SCALES if name != "vertical_rate"])
def test_a_scale_gets_steadily_lighter_or_darker(look, name):
    """So that the order of the colours needs no legend, also in print and for the colour-blind."""
    lightness = [to_lab(color)[0] for color in look["scales"][name]["colors"]]
    direction = 1 if lightness[-1] > lightness[0] else -1
    assert all((b - a) * direction > -0.004 for a, b in pairwise(lightness))
    assert abs(lightness[-1] - lightness[0]) > 0.3


def test_climb_and_descent_are_symmetric(look):
    lightness = [to_lab(color)[0] for color in look["scales"]["vertical_rate"]["colors"]]
    assert lightness[0] == pytest.approx(lightness[-1], abs=0.03)


@pytest.mark.parametrize("name", SCALES)
def test_missing_is_not_a_value(look, name):
    scale = look["scales"][name]
    for vision in RED_GREEN:
        assert min(difference(scale["missing"], color, vision) for color in scale["colors"]) >= 5


def test_one_colour_is_free_for_what_lies_on_top_of_altitudes(look):
    """Green occurs nowhere in the altitude scale: for rules now, for airspaces later."""
    altitude = look["scales"]["altitude"]["colors"]
    for vision in RED_GREEN:
        assert min(difference(look["palette"]["green"], color, vision) for color in altitude) >= 8, vision


#: The groups that are on the map by default or often. The others are seldom shown, and then with their names.
FREQUENT = ("controlled", "uncontrolled", "special_use", "equipment", "aerodrome", "activity")


def test_every_group_of_airspaces_has_a_colour(look):
    assert set(look["airspaces"]["groups"]) == set(GROUPS)


def test_groups_of_airspaces_differ_for_everyone(look):
    groups = look["airspaces"]["groups"]
    for one, other in combinations(groups, 2):
        least = 8 if one in FREQUENT and other in FREQUENT else 6
        for vision in RED_GREEN:
            assert difference(groups[one], groups[other], vision) >= least, (one, other, vision)


def test_airspaces_show_on_the_map_and_beside_tracks(look):
    groups = look["airspaces"]["groups"]
    for name, color in groups.items():
        assert contrast(color, look["basemap"]["land"]) >= 3, name
        assert contrast(color, look["basemap"]["water"]) >= 2.75, name
    altitude = look["scales"]["altitude"]["colors"]
    for vision in RED_GREEN:
        for name in ("controlled", "special_use"):
            nearest = min(difference(groups[name], color, vision) for color in altitude)
            assert nearest >= 5.5, (name, vision)


def test_every_kind_of_procedure_has_a_colour(look):
    assert set(look["procedures"]["kinds"]) == set(PROCEDURE_KINDS)


def test_procedures_differ_from_each_other_and_from_what_lies_below(look):
    kinds = look["procedures"]["kinds"]
    groups = look["airspaces"]["groups"]
    altitude = look["scales"]["altitude"]["colors"]
    for vision in RED_GREEN:
        for one, other in combinations(kinds, 2):
            assert difference(kinds[one], kinds[other], vision) >= 10, (one, other, vision)
        for name, color in kinds.items():
            assert min(difference(color, group, vision) for group in groups.values()) >= 5.5, (name, vision)
            assert min(difference(color, value, vision) for value in altitude) >= 7, (name, vision)


def test_procedures_show_on_the_map(look):
    for name, color in look["procedures"]["kinds"].items():
        assert contrast(color, look["basemap"]["land"]) >= 3.3, name
        assert contrast(color, look["basemap"]["water"]) >= 3, name
