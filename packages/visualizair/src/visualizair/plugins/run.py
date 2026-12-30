"""Run an analysis: from a notebook, a shell or the server."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from pydantic import BaseModel

from .. import style as styles
from ..dataset import Dataset
from .context import Cancel, Context, Progress
from .define import Analysis, FlightAttributes
from .errors import Cancelled, PluginError
from .layers import Look
from .parameters import check_parameters, plain_parameters
from .result import Result
from .scope import Scope, flights_passing
from .tables import Table

#: More make a query only a little faster, and the map needs processors too.
MAX_THREADS = 6


def run(
    analysis: Callable[..., Any] | str,
    dataset: Dataset | str | os.PathLike[str],
    /,
    scope: Scope | None = None,
    progress: Progress | None = None,
    **params: Any,
) -> Result:
    """Run an analysis on a dataset: ``vz.run("density.map", ds, width_km=5)``.

    ``analysis`` is its name, or the function itself. ``scope`` restricts time, altitude and flights:
    ``vz.Scope(start="2025-07-10T06:00", altitude_max_m=3000)``. ``params`` are the parameters that differ from their
    default. ``progress`` is called with a number from 0 to 1 and a text.
    """
    if not isinstance(dataset, Dataset):
        dataset = Dataset(dataset)
    return execute(find(analysis), dataset, params, scope, progress)


def find(wanted: Callable[..., Any] | str, kind: type = Analysis) -> Any:
    """The analysis, or the attributes, by name or by the function with the decorator."""
    decorator, what = ("analysis", "an analysis") if kind is Analysis else ("flight_attributes", "attributes")
    if isinstance(wanted, str):
        from .load import current

        return getattr(current(), "analysis" if kind is Analysis else "attributes")(wanted)
    found = getattr(wanted, f"__visualizair_{decorator}__", None)
    if found is None:
        name = getattr(wanted, "__name__", repr(wanted))
        raise PluginError(f"{name} is not {what} yet: write @plugin.{decorator}(id=..., title=...) above it")
    return found


def execute(
    analysis: Analysis,
    dataset: Dataset,
    params: Mapping[str, Any] | None = None,
    scope: Scope | None = None,
    progress: Progress | None = None,
    *,
    style: styles.Style | None = None,
    cancel: Cancel | None = None,
) -> Result:
    """Run an analysis and check what it returns.

    Raises ``ParameterError`` for wrong parameters and filters and ``Cancelled``, also if ``progress`` raises it. All
    errors of the plugin come out as they are; ``problem_of`` describes them. ``style`` is the style with the settings
    of the plugins, by default that of the user's style file.
    """
    parameters = check_parameters(analysis.parameters, params or {})
    if scope is not None and not isinstance(scope, Scope):
        raise PluginError(f"scope must be a vz.Scope, not {type(scope).__name__}")
    cancel = cancel or Cancel()
    clock = time.monotonic()
    with (
        prepared(dataset, cancel),
        Context(
            dataset,
            scope,
            plugin=analysis.plugin,
            style=style,
            progress=progress,
            cancel=cancel,
            part=analysis,
        ) as ctx,
    ):
        return finished(analysis, ctx, _checked(analysis, analysis(ctx, parameters)), clock, parameters)


@contextmanager
def prepared(dataset: Dataset, cancel: Cancel) -> Iterator[None]:
    """Around every calculation: the number of threads, and what becomes of an interrupted query."""
    threads = dataset.sql("SELECT current_setting('threads')").fetchall()[0][0]
    try:
        # A setting of the whole dataset, so it is put back below.
        dataset.sql(f"SET threads = {min(MAX_THREADS, threads)}")
        cancel.watch(dataset._con)
        yield
    except Exception as error:
        if cancel.requested:  # an interrupted query, or what the plugin made of it
            raise Cancelled("The analysis was cancelled") from error
        raise
    finally:
        cancel.release()
        dataset.sql(f"SET threads = {threads}")


def finished(
    calculated: Analysis | FlightAttributes,
    ctx: Context,
    result: Result,
    clock: float,
    parameters: BaseModel | None = None,
) -> Result:
    """The result with everything that the page needs, and with a note of how it came about, since ``clock``."""
    ctx._cancel.check()
    result.prepare(Look(ctx.style.values["scales"]))
    ctx._cancel.check()
    seconds = time.monotonic() - clock
    result.origin = {
        "analysis": calculated.name,
        "title": calculated.title,
        "params": plain_parameters(parameters),
        "scope": ctx.scope.answer(flights_passing(ctx._con, ctx.scope)),
        "flights": ctx.flights,
        "created": time.time() - seconds,
        "seconds": round(seconds, 3),
        "path": str(ctx.dataset.path),
    }
    result.labels = ctx._reading.version
    return result


def _checked(analysis: Analysis, returned: Any) -> Result:
    if isinstance(returned, Result):
        return returned
    name = analysis.function.__name__
    if returned is None:
        raise PluginError(f"{name} returned nothing. End it with: return vz.Result(...)")
    if isinstance(returned, Table):
        raise PluginError(f"{name} returned a table. Put it into a result: return vz.Result(tables=[...])")
    advice = "vz.Result(tables=[ctx.table(name, data)])"
    raise PluginError(
        f"{name} returned {type(returned).__name__}, but must return a vz.Result, such as {advice}"
    )
