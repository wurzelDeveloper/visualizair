"""``visualizair plugin new``: copy a template that works, under the name of the new plugin."""

from __future__ import annotations

import shutil
from importlib.resources import as_file, files
from pathlib import Path

from .define import check_id
from .errors import PluginError
from .folders import config_folder

#: The template is a plugin itself, so that its files can be tested and edited as they are.
_ID, _TITLE = "my-plugin", "My plugin"


def create_plugin(id: str, folder: Path | None = None, typescript: bool = False) -> Path:
    """Create the folder ``id`` with a working example in ``folder``, by default where the user's plugins are."""
    check_id(id, "a plugin")
    target = (folder or config_folder() / "plugins").expanduser().absolute() / id
    if target.exists():
        raise PluginError(f"{target} already exists. Choose another name, or remove it")
    title = id.replace("-", " ").replace("_", " ").capitalize()
    target.mkdir(parents=True)
    for template in ("plugin", "typescript") if typescript else ("plugin",):
        with as_file(files("visualizair") / "templates" / template) as source:
            shutil.copytree(
                source,
                target,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("node_modules", "__pycache__"),
            )
    for file in target.rglob("*"):
        if file.is_file():
            text = file.read_text(encoding="utf-8")
            file.write_text(text.replace(_ID, id).replace(_TITLE, title), encoding="utf-8")
    return target
