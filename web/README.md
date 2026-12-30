# The page

This folder holds what `visualizair serve` shows in the browser. It consists of three npm workspaces that build on each
other:

| Folder                       | What it does                                                                             |
| ---------------------------- | ---------------------------------------------------------------------------------------- |
| [`tracks`](tracks/README.md) | the deck.gl layer that draws millions of track points                                    |
| `sdk`                        | loads data, keeps the state, runs map, playback, analyses and plugins; no user interface |
| `app`                        | the user interface, in React                                                             |

Whatever a panel changes goes through `viewer.store`, and the map follows, so the state there is always complete. A
saved view is this state as a file. The browser tab keeps it too, so a reload changes nothing, and the server keeps it
for the next start (`app/src/remember`). All types that the parts share are in [`sdk/src/types.ts`](sdk/src/types.ts).

## Install

You need Node 22.12 or newer. In the root of the repository, run:

```sh
npm install
npx playwright install chromium
```

The second line is only needed for tests in a real browser and for benchmarks. If PowerShell refuses to run these
commands, write `npm.cmd` and `npx.cmd`.

Everything that needs data also needs the [server](../packages/visualizair-server/README.md) in its own `.venv`.

## Work on the page

Open two terminals in the root of the repository and set the same token in both, with
`export VISUALIZAIR_TOKEN=development-token`, or in PowerShell with `$env:VISUALIZAIR_TOKEN = "development-token"`. Then
start the server in the first one and Vite in the second:

```sh
uv run --project packages/visualizair-server visualizair serve my-datasets --no-open --port 8765
```

```sh
npm run dev
```

The address that Vite prints shows the data of that server, and your changes to the page appear there at once.

`npm run build` puts the finished page into the server package, where `visualizair serve` finds it. It also collects the
licences of everything in the page ([`app/notices.ts`](app/notices.ts)).

## Plugins in the page

The Python side of a plugin decides what an analysis returns, and the page shows it. It first makes a form from the JSON
schema of the parameters (`app/src/analyses/schema.ts`), and after the run it shows the facts, charts, tables and layers
of the result. If you want to write a plugin yourself, read [`docs/plugins.md`](../docs/plugins.md).

A plugin can also bring `web/index.js` with layers and panels of its own. This file imports `@visualizair/sdk`,
`@deck.gl/core`, `@deck.gl/layers`, `@luma.gl/core`, `@luma.gl/engine` and `apache-arrow` by name, and it has to get the
same copies as the page, because otherwise deck.gl refuses its layers. That is why [`app/shared.ts`](app/shared.ts)
builds each of them as a file with a fixed name, `/shared/deck-core.js` and so on, and writes an import map into
`index.html`. `npm run dev` does the same with the sources, while the build also copies the types of the plugin
interface to `types/`.

Charts are drawn with Vega-Lite, whose library is larger than the rest of the page and is therefore only loaded with the
first chart. It runs without `eval`, and what a chart wants to load from an address is refused.

## Downloads of recordings

The folder `app/src/downloads` has the form for downloads, whose sources, options and texts all come from the server
(`GET /api/sources`), so a new source needs no change here. A key that somebody types goes into the request that saves
it and nowhere else, not even into the state of React, and the address of a sign-in is only shown as a link. The running
downloads are jobs of the server, which the page finds again after a reload.

## Airspaces, airports and attributes

`viewer.aero` of the SDK loads and draws the aeronautical data, and the key `aero` of the state says what of it is
shown. The browser keeps the last choice for the next recording, whereas a saved view brings its own. The folder
`app/src/airspace` has the tab, the card of a place, the search, the download and the import of files, and the colours
come from the style, in `[airspaces.groups]`. The page never loads anything from the internet itself, because downloads
are jobs of the server.

`viewer.attributes` has the tables that plugins calculate about flights, such as landings. A flight passes if one of its
rows has all chosen values, so the numbers beside each value are counted under the other choices of the same table
(`app/src/filters`). If a table has a column with the moment of its events, only rows within the time window and the
recurring times count, and the page says so. These times are in `viewer.moments`, which is null and costs nothing as
long as there is no limit.

A saved view can name things that are gone, such as a table, a column, a set of airspaces or the airspace of a filter.
Such a condition hides nothing and its chip says why, and no analysis starts while the area of the filter is unknown.

## Test

| Command                                     | What it tests                                                                      |
| ------------------------------------------- | ---------------------------------------------------------------------------------- |
| `npm run typecheck`, `npm run format:check` | types and format                                                                   |
| `npm test`                                  | logic, without a browser                                                           |
| `npm run test:gpu`                          | the layers of tracks and airspaces, pixel by pixel, on the graphics card           |
| `npm run test:e2e`                          | builds the page, imports small invented recordings and uses the page like a person |

The end-to-end tests run in Chromium, unless `E2E_BROWSER` names `webkit`, which is the engine of Safari, or `firefox`.
Get both with `npx playwright install webkit firefox`. On Linux without a screen, Firefox needs one that is made up, as
in `xvfb-run npm run test:e2e`.

The end-to-end tests never use the internet: `e2e/downloads.ts` plays the address of openAIP, the recordings of
`e2e/download.spec.ts` come from two invented sources in `packages/visualizair-server/tests/download_plugins`, and the
files in `e2e/files` are made up. To run two of the test files alone, use `npm run test:e2e -- airspace filters`.

The types of the server's answers are generated, so after a change there, run
`uv run --project packages/visualizair-server packages/visualizair-server/scripts/api_types.py`.

Two programs use real, large recordings to check what these tests do not. `sdk/dev/check.mjs` looks at graphics memory,
loading order and pictures, and `sdk/dev/plugins.mjs` at results, layers, the pointer and broken plugins. The first
lines of each file say how to start it.

## Measure

```sh
node web/bench/page.mjs 'http://127.0.0.1:8765/?token=development-token' my-day
```

This measures the finished page with all panels open: how fast it draws while standing still, panning, playing back,
filtering and in 3D, and how long loading takes. `--density 5` does the same with a density map of about 5 km, and
`--state` with a part of the state, such as a time of day, that you give as JSON or as the name of a file with it. The
goal is 40 frames per second for a full day over Germany on the graphics chip of a laptop. Close other programs before
you measure, and compare only results of the same computer. To measure the layer alone, use `tracks/bench/run.mjs`.
