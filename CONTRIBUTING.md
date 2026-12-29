# Contributing

Thank you for your interest. This page says how to set up the repository, what the tests need, and which rules hold.
[The architecture](docs/architecture.md) explains how the parts work together and why.

An analysis, a filter, a layer or a file format of your own does not need a change here: [write a plugin](docs/plugins.md).

## Set up

You need [uv](https://docs.astral.sh/uv/), [Node](https://nodejs.org) 22.12 or newer, and Git. uv gets Python 3.11 to 3.14 if you do not have it. The
commands are the same on Linux, macOS and Windows. If PowerShell refuses to run `npm` or `npx`, write `npm.cmd` and `npx.cmd`.

```sh
npm ci --ignore-scripts
npm run build
uv sync --project packages/visualizair
uv sync --project packages/visualizair-server
uv sync --project packages/visualizair-testdata
```

Every Python package has an environment of its own in its folder. The packages are installed so that your changes count at
once. This shows the example day with them:

```sh
uv run --project packages/visualizair-testdata visualizair testdata example --out ~/air-traffic/example-day
uv run --project packages/visualizair-server visualizair serve ~/air-traffic
```

[`web/README.md`](web/README.md) says how to work on the page without building it each time.

## Where things are

| Folder | What |
|---|---|
| [`packages/visualizair`](packages/visualizair/README.md) | the engine: import, queries, plugins, export, command line |
| [`packages/visualizair-server`](packages/visualizair-server/README.md) | the server, with the built page |
| [`packages/visualizair-testdata`](packages/visualizair-testdata/README.md) | the example day, and downloads of real days |
| [`web`](web/README.md) | the page: track layer, SDK, user interface |
| `docker`, `scripts`, `.github` | the image, the packages, the checks on GitHub |
| `spike` | the measurements that led to deck.gl. Not part of the program |

## Test

| Command | Where | What |
|---|---|---|
| `uv run pytest` | in each of the three packages | everything in Python. The engine takes some minutes |
| `uv run ruff check`, `uv run ruff format --check` | the same | style |
| `npm test` | root | logic of the page |
| `npm run typecheck`, `npm run format:check` | root | types and format |
| `npm run test:e2e` | root | the page, used like a person. Once before: `npx playwright install chromium`. [Other browsers](web/README.md#test) |
| `npm run test:gpu` | root | pixels of the layers. Needs a graphics card |
| `uv run --no-project scripts/check_versions.py` | root | one version everywhere |
| `uv run --project packages/visualizair pytest scripts/tests` | root | the checks of packages and licences |
| `docker/smoke.sh visualizair` | root | a finished image, used like a person. Needs a Unix shell, on Windows WSL |

GitHub runs them for every pull request, except the test with a graphics card. Windows and macOS only inform for now: what fails there stops nothing,
because some tests still fail on Windows, and macOS has not run yet.

If you change how the map draws, measure it before and after with [`web/bench/page.mjs`](web/README.md#measure). Fast 2D comes before everything else.

## Rules

- **No recordings and no aeronautical files in the repository**, not even small ones. Most may not be passed on, and they name aircraft. Tests make their own
  data. For pictures use the example day.
- **Tests do not use the internet**, and every test fails if what it tests breaks.
- **The core never downloads traffic.** That belongs into `visualizair-testdata`.
- **Readers only read.** Cleaning and splitting happen in the engine, the same way for every source.
- **The bundled analyses use only the public interface of plugins.** A test checks it. If they need more, plugins do as well.
- **Nothing is left out in silence.** What an import, an analysis or an export drops is counted and named.
- **Texts for users** are short and plain, and say what to do.
- **Documentation belongs to the change.** The examples in [`docs/plugins.md`](docs/plugins.md) are run by a test.
- Think twice about new dependencies. Say in the pull request why it needs one.

With your contribution you agree that it is under the licence of the project, [Apache-2.0](LICENSE).

## Make a release

1. Set the version in `__version__` of the three `__init__.py`, and in `web/tracks`, `web/sdk`, `web/app` and `package-lock.json`.
   `uv run --no-project scripts/check_versions.py` says what is missing.
2. Say in [`CHANGELOG.md`](CHANGELOG.md) what is new.
3. `uv run --no-project scripts/build_wheels.py` builds the page and all packages into `dist`, and checks what is in them. It refuses files that it does not know, so that no
   recording gets out. A new data file that belongs into a package has to be named in `scripts/check_wheels.py`.
4. A tag such as `v0.1.0` starts all tests on GitHub and makes a *draft* of a release with the packages. Publish it there by hand. Nothing goes to PyPI or
   to a registry for images by itself.
