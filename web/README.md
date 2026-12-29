# The page

What `visualizair serve` shows in the browser, in three npm workspaces that build on each other:

| Folder                       | What it does                                                                             |
| ---------------------------- | ---------------------------------------------------------------------------------------- |
| [`tracks`](tracks/README.md) | the deck.gl layer that draws millions of track points                                    |
| `sdk`                        | loads data, keeps the state, runs map, playback, analyses and plugins; no user interface |
| `app`                        | the user interface, in React                                                             |

Whatever a panel changes goes through `viewer.store`, and the map follows. So the state is always complete, and a saved
view is this state as a file; the browser tab keeps it too, so that a reload changes nothing.
[`sdk/src/types.ts`](sdk/src/types.ts) has all types between the parts.

## Install

Node 22.12 or newer, in the root of the repository:

```sh
npm install
npx playwright install chromium
```

The second line is only for tests in a real browser and for benchmarks. If PowerShell refuses to run them, write `npm.cmd` and `npx.cmd`.

Everything that needs data also needs the [server](../packages/visualizair-server/README.md) in its own `.venv`.

## Work on the page

Two terminals, both in the root of the repository. In each of them set the same token, with `export VISUALIZAIR_TOKEN=development-token`, or in
PowerShell with `$env:VISUALIZAIR_TOKEN = "development-token"`. In the first one start the server, in the second one Vite:

```sh
uv run --project packages/visualizair-server visualizair serve my-datasets --no-open --port 8765
```

```sh
npm run dev
```

The address that Vite prints shows the data of that server. Changes appear at once.

`npm run build` puts the finished page into the server package, where `visualizair serve` finds it. It also collects
the licences of everything in the page ([`app/notices.ts`](app/notices.ts)).

## Plugins in the page

The Python side of a plugin decides what an analysis returns; the page shows it: a form made from the JSON schema of the
parameters (`app/src/analyses/schema.ts`), then facts, charts, tables and layers. [`docs/plugins.md`](../docs/plugins.md)
is for authors of plugins.

A plugin can also bring `web/index.js` with layers and panels. It imports `@visualizair/sdk`, `@deck.gl/core`,
`@deck.gl/layers`, `@luma.gl/core`, `@luma.gl/engine` and `apache-arrow` by name, and has to get the same copies as the page,
otherwise deck.gl refuses its layers. So [`app/shared.ts`](app/shared.ts) builds each of them as a file with a fixed name,
`/shared/deck-core.js` and so on, and writes an import map into `index.html`. `npm run dev` does the same with the
sources. The build copies the types of the plugin interface to `types/`.

Charts are Vega-Lite. Its library is larger than the rest of the page and is only loaded with the first chart. It runs
without `eval`, and what a chart wants to load from an address is refused.

## Airspaces, airports and attributes

`viewer.aero` of the SDK loads and draws the aeronautical data; what of it is shown is the key `aero` of the state. The
browser keeps the last choice for the next recording, a saved view brings its own. The parts in `app/src/airspace` are the
tab, the card of a place, the search, the download and the import of files. Colours come from the style, in
`[airspaces.groups]`. The page never loads anything from the internet itself: downloads are jobs of the server.

`viewer.attributes` has the tables that plugins calculate about flights, such as landings. A flight passes if one of its
rows has all chosen values, so the numbers beside each value are counted under the other choices of the same table
(`app/src/filters`). If a table has a column with the moment of its events, only rows within the time window and the
recurring times count, and the page says so. `viewer.moments` has these times; without a limit it is null and costs
nothing.

What a saved view names can be gone: a table, a column, a set of airspaces, the airspace of a filter. Such a condition
hides nothing, its chip says why, and no analysis starts while the area of the filter is unknown.

## Test

| Command                                     | What it tests                                                                      |
| ------------------------------------------- | ---------------------------------------------------------------------------------- |
| `npm run typecheck`, `npm run format:check` | types and format                                                                   |
| `npm test`                                  | logic, without a browser                                                           |
| `npm run test:gpu`                          | the layers of tracks and airspaces, pixel by pixel, on the graphics card           |
| `npm run test:e2e`                          | builds the page, imports small invented recordings and uses the page like a person |

The end-to-end tests run in Chromium. `E2E_BROWSER` chooses `webkit`, which is the engine of Safari, or `firefox`; get them with
`npx playwright install webkit firefox`. On Linux without a screen, Firefox needs one that is made up: `xvfb-run npm run test:e2e`.

The end-to-end tests never use the internet. `e2e/downloads.ts` plays the address of openAIP, and the files in `e2e/files`
are made up. `npm run test:e2e -- airspace filters` runs two of the files alone.

The types of the server's answers are generated: after a change there, run
`uv run --project packages/visualizair-server packages/visualizair-server/scripts/api_types.py`.

Two programs check what these tests do not, with real, large recordings: `sdk/dev/check.mjs` graphics memory, loading order
and pictures, `sdk/dev/plugins.mjs` results, layers, the pointer and broken plugins. Their first lines say how to start
them.

## Measure

```sh
node web/bench/page.mjs 'http://127.0.0.1:8765/?token=development-token' my-day
```

This measures the finished page, with all panels open: standing still, panning, playback, filter and 3D, and how long
loading takes. `--density 5` does the same with a density map of about 5 km, `--state` with a part of the state that you
give as JSON or as a file with it, such as a time of day. The goal is 40 frames per second for a full day over Germany on the graphics chip of
a laptop. Close other programs first, and compare only results of the same computer. `tracks/bench/run.mjs` measures the layer alone.
