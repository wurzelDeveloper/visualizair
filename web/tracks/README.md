# @visualizair/tracks

This is a [deck.gl](https://deck.gl) 10 layer that draws millions of recorded track points and stays responsive, because
the time window, the altitude band and the colours and visibility of flights are applied on the graphics card. It works
with WebGL2 only.

```ts
import { MapLibreOverlay } from '@deck.gl/maplibre';
import { FIRST, flightAlpha, LAST, TrackLayer, type TrackChunk } from '@visualizair/tracks';

// Two points of flight 0, one line between them.
const chunk: TrackChunk = {
  key: 'example',
  level: 'raw',
  length: 2,
  epoch: 1789689600,
  timeMin: 0,
  timeMax: 60,
  position: new Float32Array([9.99, 53.63, 10.4, 53.4]),
  altitude: new Float32Array([1000, 3000]),
  time: new Float32Array([0, 60]),
  rates: new Int16Array([1200, 1000, 1500, 800]),
  meta: new Uint32Array([(0 << 2) | FIRST, (0 << 2) | LAST]),
};

const flightColors = new Uint8Array(4 * 1024); // one row of the texture is enough for 1024 flights
flightColors.set([90, 200, 255, flightAlpha(1, true)], 0);

overlay.setProps({
  layers: [new TrackLayer({ id: 'tracks', chunks: [chunk], flightColors, width: 1.5, pickable: true })],
});
```

## Props

| Prop                                   | Default        | Meaning                                                                                                                                                                                                                                                                                                                                                                                                      |
| -------------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `chunks: TrackChunk[]`                 | `[]`           | What is drawn, later ones on top. Each chunk is compared by identity, so a new array with the same chunk objects uploads nothing. Do not change the buffers of a chunk, but replace the chunk                                                                                                                                                                                                                |
| `flightColors: Uint8Array \| null`     | `null`         | RGBA per flight index, length a multiple of 4096. `flightAlpha(opacity, ownColor, absolute)` gives the alpha: 0 hides the flight, `ownColor` takes its RGB instead of the `ramp`, and `absolute` makes the opacity independent of that of the layer. `ownColorAlpha(alpha)` and `fainterAlpha(alpha, opacity)` change a finished byte. The array is compared by identity, so pass another one after a change |
| `color: [r, g, b] \| null`             | `null`         | One colour for all flights, for the layer of the selected flights. `flightColors` is then ignored                                                                                                                                                                                                                                                                                                            |
| `ramp: TrackRamp \| null`              | `null`         | Colour along the track: `{ by, colors, domain, log, missing }`, as returned by `trackRamp()` of the SDK. With `null`, every flight has its own colour                                                                                                                                                                                                                                                        |
| `timeWindow: [start, end] \| null`     | `null`         | Seconds since 1970. Lines end exactly there, also between two points. `null` shows everything                                                                                                                                                                                                                                                                                                                |
| `periods: Float64Array \| null`        | `null`         | Start, end, start, end, ... in seconds since 1970, sorted. Only what is at these times is drawn, inside the time window, and the end does not belong to a span. Compared by identity                                                                                                                                                                                                                         |
| `altitude: [min, max]`                 | `[null, null]` | Metres. If one end is set, points without altitude are hidden                                                                                                                                                                                                                                                                                                                                                |
| `width: number`                        | `1.5`          | Pixels                                                                                                                                                                                                                                                                                                                                                                                                       |
| `opacity: number`                      | `1`            | Multiplied with the opacity of the flight, unless that is absolute. It is linear, unlike in deck.gl's own layers, and costs nothing to change                                                                                                                                                                                                                                                                |
| `altitudeScale: number`                | `0`            | 0 is a flat map, 1 is true height, 10 is ten times exaggerated                                                                                                                                                                                                                                                                                                                                               |
| `cursor: number \| null`               | `null`         | Seconds since 1970. Every visible flight in the air at that moment gets an arrow                                                                                                                                                                                                                                                                                                                             |
| `markerSize: number`                   | `14`           | Pixels                                                                                                                                                                                                                                                                                                                                                                                                       |
| `markerColor: [r, g, b] \| null`       | `null`         | `null` takes the colour of the flight at that moment                                                                                                                                                                                                                                                                                                                                                         |
| `markerOutline: [r, g, b]`             | `[0, 0, 0]`    |                                                                                                                                                                                                                                                                                                                                                                                                              |
| `markerOpacity: number`                | `1`            | Opacity of an arrow whose flight is neither dimmed nor has an absolute opacity. It does not depend on `opacity`                                                                                                                                                                                                                                                                                              |
| `casingWidth: number`                  | `0`            | Pixels on each side of the line. The casing is drawn below all lines of this layer                                                                                                                                                                                                                                                                                                                           |
| `casingColor: [r, g, b]`               | `[0, 0, 0]`    |                                                                                                                                                                                                                                                                                                                                                                                                              |
| `pickable`, `onHover`, `beforeId`, ... |                | As in every deck.gl layer                                                                                                                                                                                                                                                                                                                                                                                    |

Picking returns the flight index as `info.index`, for lines as well as for arrows.

## Good to know

- You are meant to create a new layer object with changed props for every frame. Only new chunks, a new `flightColors`
  array and a new `ramp` send data to the graphics card.
- With `casingWidth`, ends and joints are round. In a half transparent line they show as beads, so keep such lines
  opaque.
- Next to a point without altitude, a line keeps the altitude it has and is drawn in the `missing` colour. Because
  aircraft on the ground often send no altitude, a limit to low altitudes hides them too.
- Depth is not tested, so lines are drawn in the order of the data, also in 3D. The reason is that with depth testing,
  transparent lines hide what is behind them. If you want it all the same,
  `parameters: { depthCompare: 'less-equal', depthWriteEnabled: true }` turns it on.
- With `periods`, a chunk is drawn once for each span that it touches, and not at all if it touches none. In this way a
  line is cut at every limit, however many it crosses, and nothing is slower without `periods`. A chunk of an hour or a
  day touches one or two spans of a time of day, and one with a flight of ten days touches up to eleven.
- Every chunk is one draw call, but the time goes into the pixels and not into the calls. The 6 million points of one
  day need about as long as a year of 4.5 million points in 366 chunks, provided that the year is not all on the screen.
  What makes a frame slow is many long lines on top of each other.
- If the browser loses the graphics card, the layer calls `onError` with "WebGL context lost". The buffers are gone
  then, so the map has to be created again.

## Development

The first line below tests the arrows and the alpha of flights, while the second one compares pixels and needs a
graphics card:

```sh
npx vitest run web/tracks
npm run test:gpu
```

The benchmark needs chunks as files, which `convert.py` makes from a dataset of visualizAIR with the help of pyarrow and
numpy. After that, `run.mjs` measures frame rates, with `--gpu nvidia` on the other card, or takes pictures:

```sh
python web/tracks/bench/convert.py DATASET raw CHUNKS
node web/tracks/bench/run.mjs CHUNKS
node web/tracks/bench/run.mjs CHUNKS --shot FOLDER "by=altitude&pitch=55&scale=10"
```
