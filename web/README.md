# The page

What `visualizair serve` shows in the browser, in three npm workspaces that build on each other:

| Folder                       | What it does                                                                             |
| ---------------------------- | ---------------------------------------------------------------------------------------- |
| [`tracks`](tracks/README.md) | the deck.gl layer that draws millions of track points                                    |
| `sdk`                        | loads data, keeps the state, applies the style, runs map and playback; no user interface |
| `app`                        | the user interface, in React                                                             |

Whatever a panel changes goes through `viewer.store`, and the map follows. So the state is always complete, and a saved
view is this state as a file; the browser tab keeps it too, so that a reload changes nothing.
[`sdk/src/types.ts`](sdk/src/types.ts) has all types between the parts.

## Install

Node 22.12 or newer, in the root of the repository:

```sh
npm install
npx playwright install chromium      # only for tests in a real browser and for benchmarks
```

Everything that needs data also needs the [server](../packages/visualizair-server/README.md) in its own `.venv`.

## Work on the page

```sh
export VISUALIZAIR_TOKEN=development
packages/visualizair-server/.venv/bin/visualizair serve my-datasets --no-open --port 8765 &
npm run dev
```

The address that Vite prints shows the data of that server. Changes appear at once.

`npm run build` puts the finished page into the server package, where `visualizair serve` finds it. It also collects
the licences of everything in the page ([`app/notices.ts`](app/notices.ts)).

## Test

| Command                                     | What it tests                                                                      |
| ------------------------------------------- | ---------------------------------------------------------------------------------- |
| `npm run typecheck`, `npm run format:check` | types and format                                                                   |
| `npm test`                                  | logic, without a browser                                                           |
| `npm run test:gpu`                          | the layer, pixel by pixel, on the graphics card                                    |
| `npm run test:e2e`                          | builds the page, imports small invented recordings and uses the page like a person |

The types of the server's answers are generated: after a change there, run
`packages/visualizair-server/.venv/bin/python packages/visualizair-server/scripts/api_types.py`.

`sdk/dev/check.mjs` checks what these tests do not: graphics memory, loading order and pictures with real, large
recordings. Its first lines say how to start it.

## Measure

```sh
node web/bench/page.mjs 'http://127.0.0.1:8765/?token=development' my-day
```

This measures the finished page, with all panels open: standing still, panning, playback, filter and 3D, and how long
loading takes. The goal is 40 frames per second for a full day over Germany on the graphics chip of a laptop. Close other
programs first, and compare only results of the same computer. `tracks/bench/run.mjs` measures the layer alone.
