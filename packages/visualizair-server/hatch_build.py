"""Part of the build: a package without the page would install well and then show nothing."""

from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class PageIsThere(BuildHookInterface):
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """``version`` is "editable" for a development installation, where the page may follow later."""
        page = Path(self.root, "src/visualizair_server/static/index.html")
        if version != "editable" and not page.is_file():
            raise FileNotFoundError(
                "The page is not built, so the package would be empty. Run scripts/build-wheels.sh in the root of the "
                "repository, or first: npm ci && npm run build"
            )
