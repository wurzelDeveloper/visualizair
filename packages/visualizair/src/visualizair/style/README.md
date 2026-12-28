# Style

The look of map, page and charts comes from one text file, `style.toml`. It holds only what you want to change. Save it,
and the open page follows; no data is loaded again.

| Where | |
|---|---|
| Linux, macOS | `~/.config/visualizair/style.toml` |
| Windows | `%APPDATA%\visualizair\style.toml` |
| Elsewhere | `visualizair serve --style my-style.toml` |

Everything that can be set, with its built-in value, is in [`default.toml`](default.toml). Copy lines from there, with the
section above them.

## Example: colour by classification

Your flight table has a column `classification` with the values `VFR` and `IFR`:

```toml
[tracks.color]
by         = "classification"
values.VFR = "orange"
values.IFR = "blue"
other      = "grey"             # all other values, and flights without one
```

Without `values`, the five most frequent values get a colour by themselves, and the rest is grey.

Some flights shall stand out, others step back or disappear:

```toml
[[tracks.rules]]
when    = { callsign = "DLH*" }                                   # * stands for any characters
color   = "#ffd400"
opacity = 0.5

[[tracks.rules]]
when    = { classification = "VFR", altitude_max_m = { max = 600 } }   # both must hold
opacity = 0.05

[[tracks.rules]]
when = { kind = ["ground", "vehicle"] }                           # one of these
show = false
```

## Colours

A colour is `"#rrggbb"`, a colour name of CSS such as `"navy"`, or a name from `[palette]`. Opacity is always a number of
its own, from 0 (hidden) to 1.

```toml
[palette]
mine = "#8b2fc9"                # a new name, to be used everywhere below

[light.palette]                 # only in light mode; [dark.palette] only in dark mode
orange = "#c2410c"
```

Every section can have `light.` or `dark.` before its name. Without it, a value holds in both modes.

The palette colours `blue`, `orange`, `green`, `yellow`, `purple` and `grey` can be told apart with red-green colour
blindness, in both modes. Over tracks coloured by altitude, use `green`: it does not occur in that scale.

## Numbers as colours

`by` takes a value that changes along the track (`altitude`, `speed`, `vertical_rate`, `time`), or any column of the
flight table. The colours for numbers are in `[scales]`:

```toml
[scales.altitude]
domain = [0, 10000]             # in the unit below
unit   = "ft"
colors = "viridis"              # or a list, low to high: ["#ffeda8", "#e08d99", "#46729f"]

[scales.duration]               # a scale of your own
colors = ["yellow", "purple"]
domain = [0, 3]
unit   = "h"

[tracks.color]
by    = "duration_s"
scale = "duration"
```

- **The altitude scale fits the open dataset** (`domain = "data"`): from the 1st to the 99th percentile over all flights,
  rounded. Arrivals cut off at 10,000 ft and a whole country up to 41,000 ft both use all colours, and a few wrong
  altitudes do no harm. Filters do not change it. **To compare pictures of different datasets, give two numbers.**
- Columns with dates and times take `[scales.time]` and are shown as UTC.
- Values outside the domain get the colour of the nearest end.
- `missing` is the colour for points or flights without a value. An empty text counts as none.
- `trim = [0.2, 1.0]` uses a part of the colours, `reverse = true` turns them round, `type = "log"` suits numbers that
  range from 1 to 10,000.
- Named colours are `viridis`, `magma`, `inferno` and `plasma`. Part of them is hard to see on the map; `trim` helps. Each is
  also a scale of that name, so `scale = "viridis"` works without a section of its own.
- `[scales.density]` colours the counts and densities in the results of analyses. It is a log scale, because a few places have
  most of the traffic. An analysis can ask for another scale or type.
- Units are `m`, `ft`, `km`, `NM`; `m/s`, `kt`, `km/h`, `ft/min`; `s`, `min`, `h`. A scale without a unit takes numbers as
  they are. For columns that a source added, a unit means that the column is in metres, metres per second or seconds.

## Airspaces

```toml
[airspaces]
line_width   = 2
fill_opacity = 0                # borders only

[airspaces.groups]
special_use = "orange"          # prohibited, restricted and danger areas

[light.airspaces.groups]
controlled = "#204489"
```

There is one colour for each group of kinds: `controlled`, `uncontrolled`, `special_use`, `equipment` (radio or transponder
needed), `aerodrome`, `information`, `atc` (sectors), `activity` (gliding, parachutes, drones), `region`, `planning` and
`other`. The legend of the map names them. Navaids, points and runways take only their text size, `label_size`, from here.
The built-in colours differ from each other and from the altitude scale, also with red-green colour blindness.

## Settings of plugins

A plugin can have settings, with defaults in a `style.toml` in its own folder. That file is a plain list without sections. The
type of a default says what is possible: a text, a number, `true` or `false`, or a colour if the default is one.

```toml
bubble  = "orange"
size    = 6
animate = true
```

In your own file you change them in the section with the id of the plugin. Colours can be names of your palette, and can differ
between dark and light mode like everything else:

```toml
[plugins.slow-traffic]
size = 9

[light.plugins.slow-traffic]
bubble = "#c2410c"
```

An unknown setting or a wrong type is a mistake like any other. A section for a plugin that is not there is only a note, so the
same file can be used on several computers.

## Opacity

One track is faint, many on top of each other are strong. How faint is right depends on how many there are, so the built-in
value is `opacity = "auto"`: the page counts the flights that are drawn at the moment, after filter and rules, in the time
window and the altitude band, and chooses 0.8 for up to 30 flights, 0.53 for 150, 0.32 for 1,000 and 0.15 for a whole day
over a country. The controls show the current value, and a number there or in your file switches this off:

```toml
[tracks]
opacity = 0.15                  # the same for any number of flights, for example to compare pictures
```

- `opacity` in a rule is a plain number and replaces the value of `[tracks]`, automatic or not. So flights with a rule keep
  their strength when the filter changes.
- `[tracks.dimmed]` is multiplied with whatever a flight has: it is for all others while something is selected.
- `look.flights(...)` counts the flights you give it.

## Which value wins

First the plain values, each replacing the one before: built-in or default of a plugin, your file, the controls of the page. Then the rules, from top to
bottom: the last one that names a property wins. So a control in the page never removes your rules, and
`show = false` always hides.

The width is the same for all tracks, so rules cannot change it. All rules together can have 500 texts with a `*`; plain texts
are only limited by the size of the file.

## Mistakes

A mistake is reported with its line and a suggestion. As long as there is one, the last version that worked stays in
use. The first hundred are listed. A column that this program does not know is only a note, because sources add columns of their own.

```text
line 3, tracks.linewidth: unknown name "linewidth", did you mean "width"?
line 7, tracks.rules.1.when.kind: kind is never "fligt", did you mean "flight"?
```

Three things that TOML wants: colours and texts need quotes, `{ ... }` stays on one line, and a `[section]` holds until the
next one, so plain values of `[tracks]` come before `[tracks.color]`.

Editors with TOML support (for example VS Code with Even Better TOML) complete and check names if the first line of your
file is `#:schema <path or address of style.schema.json>`. The file is [here](style.schema.json).

## Charts

```python
from visualizair import style

look = style.load()  # colours for white paper; mode="dark" for the other ones
print(*look.problems, sep="\n")

points = ds.points("30s").to_arrow_table()
feet = points["altitude_ft"].to_numpy()
plt.scatter(
    points["longitude"],
    points["latitude"],
    c=feet,
    s=0.1,
    cmap=look.cmap("altitude"),
    norm=look.norm("altitude", feet),
)

look.color("orange")  # "#a04300"
look.flights(ds.flights)  # colour and opacity of each flight, with your rules, as on the map
```

`cmap` and `norm` need matplotlib; the rest does not. `norm` counts in the unit of the scale, here feet; for another one, add
`unit="m"`. Scales with fixed ends, such as `speed`, need no values. The range over points can differ a little from that of
the map, which is taken over flights.
