"""A made-up day of air traffic over northern Germany: calculated here, the same every time, without the internet."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

import visualizair as vz
from visualizair.ingest.run import check_target

from .day import write_day
from .places import REGION

SOURCE_NAME = "Made-up example day"


def example(
    out: str | os.PathLike = "example-day",
    *,
    overwrite: bool = False,
    progress: Callable[[float, str], None] | None = None,
) -> vz.Dataset:
    """Make the example day and import it into the new folder ``out``."""
    report = progress or (lambda fraction, text: None)
    target = Path(out).expanduser().resolve()
    check_target(target, [], overwrite)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Beside the dataset, because other places may be read-only or too small, above all in a container.
    folder = Path(tempfile.mkdtemp(prefix=f".{target.name}.testdata-", dir=target.parent))
    try:
        report(0.0, "Calculating the flights")
        file = folder / "example-day" / "example-day.parquet"  # the import names a source by its folder
        file.parent.mkdir()
        write_day(file)
        return vz.import_tracks(
            file,
            target,
            overwrite=overwrite,
            progress=lambda fraction, text: report(0.4 + 0.6 * fraction, text),
            profile=str(Path(__file__).with_name("example-day.toml")),
            source_name=SOURCE_NAME,
            area=REGION,
        )
    finally:
        shutil.rmtree(folder, ignore_errors=True)
