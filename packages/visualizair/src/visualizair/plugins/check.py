"""``visualizair plugin check``: load one plugin, try its analyses and attributes on a tiny recording, look over its files."""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from ..dataset import Dataset
from ..labels.attributes import without_labels
from ..sources.base import Area, ReaderError
from ..sources.download import TrajectorySource, estimate_of
from .define import Analysis, FlightAttributes, Plugin
from .errors import problem_of
from .flight_attributes import execute_attributes
from .layers import Custom
from .load import current, instead, load_folder
from .run import execute
from .sample import sample_dataset
from .scope import Scope

#: What the page offers to ``web/index.js``. Everything else has to be built into the file.
SHARED_MODULES = (
    *("@visualizair/sdk", "@deck.gl/core", "@deck.gl/layers", "@luma.gl/core", "@luma.gl/engine"),
    "apache-arrow",
)
#: import x from "name", import "name", export * from "name"; the names of files begin with a dot.
_IMPORT = re.compile(
    r"""(?:^|;)\s*(?:import\s*(?:[\w*{][^'"`;()]*?\bfrom\s*)?|export\s*[*{][^'"`;()]*?\bfrom\s*)['"]([^'"./][^'"]*)['"]""",
    re.MULTILINE,
)
_COMMENT = re.compile(r"/\*.*?\*/|^\s*//.*?$", re.DOTALL | re.MULTILINE)
#: No flight of the recording is that high.
_NOTHING = Scope(altitude_min_m=30_000)
#: For sources that want an area.
_SOMEWHERE = Area(west=9, south=53, east=11, north=54)


@dataclass(frozen=True)
class Finding:
    ok: bool
    text: str
    #: Traceback.
    detail: str | None = None


def check_plugin(folder: Path) -> Iterator[Finding]:
    """Everything that is found, one after the other, because the first may be shown while the next is looked for."""
    folder = folder.expanduser().absolute()
    others = [
        plugin
        for plugin in current().plugins
        if plugin.folder and plugin.folder.resolve() != folder.resolve()
    ]
    plugin, problems = load_folder(folder, others)
    for problem in problems:
        place = f"{Path(problem.file).name}, line {problem.line}: " if problem.line else ""
        yield Finding(False, f"{place}{problem.message}", problem.detail)
    if plugin is None:
        return
    parts = [
        f"{what} {id}"
        for what, found in (
            ("analysis", plugin.analyses),
            ("attributes", plugin.attributes),
            ("reader", plugin.readers),
            ("source of recordings", plugin.trajectory_sources),
            ("source of aeronautical data", plugin.aero_sources),
            ("reader of aeronautical data", plugin.aero_readers),
        )
        for id in found
    ]
    parts += [name for name in ("web/index.js", "profiles", "style.toml") if (folder / name).exists()]
    yield Finding(True, f'The plugin "{plugin.id}" loads: {", ".join(parts)}')
    custom: set[str] = set()
    if plugin.analyses or plugin.attributes:
        with instead([*others, plugin]), tempfile.TemporaryDirectory(prefix="visualizair-check-") as scratch:
            dataset = sample_dataset(Path(scratch))
            with without_labels() as asked:
                for attributes in plugin.attributes.values():
                    yield _check_attributes(attributes, dataset)
                for analysis in plugin.analyses.values():
                    yield from _check_analysis(analysis, dataset, Path(scratch), custom)
            if asked:
                names = ", ".join(sorted(set(asked)))
                yield Finding(
                    True,
                    f"The small recording has no labels, so these tables were empty in this check: {names}",
                )
    yield from _check_web(plugin, custom)
    for id in [*plugin.aero_sources, *plugin.aero_readers]:
        yield Finding(
            True, f"The aeronautical part {id} loads. Whether it reads your files, only they can show"
        )
    for source in plugin.trajectory_sources.values():
        yield _check_source(source, plugin)
    for id in plugin.readers:
        yield Finding(
            True, f"The reader {id} loads. Try it on your files with visualizair.testing.check_reader"
        )


def _check_attributes(attributes: FlightAttributes, dataset: Dataset) -> Finding:
    try:
        table = execute_attributes(attributes, dataset).tables[0]
    except (Exception, SystemExit) as error:
        return _failure(attributes, "on a small recording", error)
    columns = ", ".join(column for column in table.arrow.column_names if column != "flight_id")
    return Finding(True, f"{attributes.name} works on a small recording ({len(table):,} rows with {columns})")


def _check_source(source: TrajectorySource, plugin: Plugin) -> Finding:
    """Only the estimate for the defaults, which needs no network. Nothing is ever downloaded by a check."""
    try:
        said = estimate_of(source, {}, None if source.area == "none" else _SOMEWHERE).text
    except ReaderError as error:  # such as "Choose an airport", which is right if there is no good default
        said = str(error)
    except (Exception, SystemExit) as error:
        problem = problem_of(error, plugin.folder, plugin.id)
        place = f"{Path(problem.file).name}, line {problem.line}: " if problem.line else ""
        text = (
            f"The source {source.id} cannot estimate a download with its defaults. {place}{problem.message}"
        )
        return Finding(False, text, problem.detail)
    return Finding(
        True, f'The source {source.id} loads and says for its defaults: "{said}" Nothing was downloaded'
    )


def _failure(found: Analysis | FlightAttributes, case: str, error: BaseException) -> Finding:
    problem = problem_of(error, found.plugin.folder, found.plugin.id)
    place = f"{Path(problem.file).name}, line {problem.line}: " if problem.line else ""
    return Finding(False, f"{found.name} fails {case}. {place}{problem.message}", problem.detail)


def _check_analysis(
    analysis: Analysis, dataset: Dataset, scratch: Path, custom: set[str]
) -> Iterator[Finding]:
    """``custom`` collects the layers that must be in ``web/index.js``."""
    for scope, case in ((None, "on a small recording"), (_NOTHING, "with filters that leave no flight")):
        try:
            result = execute(analysis, dataset, scope=scope)
            result.save(scratch / "result")
        except (Exception, SystemExit) as error:
            yield _failure(analysis, case, error)
            return  # the second case would mostly say the same again
        else:
            custom |= {layer.layer for layer in result.layers if isinstance(layer, Custom)}
            rows = ", ".join(f"{table.name} {len(table):,}" for table in result.tables) or "no tables"
            yield Finding(True, f"{analysis.name} works {case} ({rows})")


def _check_web(plugin: Plugin, custom: set[str]) -> Iterator[Finding]:
    """Without a browser only the usual slips can be found."""
    if plugin.web_folder is None:
        if custom:
            yield Finding(False, f'web/index.js is missing, but a result uses its layer "{min(custom)}"')
        return
    text = _COMMENT.sub("", (plugin.web_folder / "index.js").read_text(encoding="utf-8", errors="replace"))
    mistakes = []
    if not re.search(r"export\s+default|as\s+default|export\s*\{\s*default", text):
        mistakes.append("web/index.js needs: export default definePlugin({...})")
    if plugin.id not in text:
        mistakes.append(f"web/index.js needs the id of the plugin: id: '{plugin.id}'")
    mistakes += [
        f'web/index.js does not mention the layer "{name}" that a result uses'
        for name in sorted(custom)
        if name not in text
    ]
    mistakes += [
        f'web/index.js imports "{name}", which the page does not offer. It offers {", ".join(SHARED_MODULES)};'
        " others have to be built into the file"
        for name in dict.fromkeys(_IMPORT.findall(text))
        if name not in SHARED_MODULES and "://" not in name
    ]
    yield from (Finding(False, text) for text in mistakes)
    if not mistakes:
        yield Finding(True, "web/index.js looks right. Whether it works shows only in the page")
