"""``visualizair plugin new``: copy a template that works, under the name of the new plugin."""

from __future__ import annotations

from importlib.resources import as_file, files
from pathlib import Path

from .define import check_id
from .errors import PluginError
from .folders import plugins_folder
from .names import check_not_built_in

#: The template is a plugin itself, so that its files can be tested and edited as they are.
_ID, _TITLE = "my-plugin", "My plugin"
_NOT_COPIED = {"node_modules", "__pycache__"}


def create_plugin(id: str, folder: Path | None = None, typescript: bool = False) -> Path:
    """Create the folder ``id`` with a working example in ``folder``, by default where the user's plugins are."""
    check_id(id, "a plugin")
    check_not_built_in(id)
    target = (folder or plugins_folder()).expanduser().absolute() / id
    if target.exists():
        raise PluginError(f"{target} already exists. Choose another name, or remove it")
    title = id.replace("-", " ").replace("_", " ").capitalize()
    try:
        target.mkdir(parents=True)
    except PermissionError as error:
        raise PluginError(
            f"{target.parent} cannot be written. Choose another folder with --in. In a container, a folder of your"
            ' computer can be written if it is started with --user "$(id -u):$(id -g)" (Docker) or --userns=keep-id (Podman)'
        ) from error
    for template in ("plugin", "typescript") if typescript else ("plugin",):
        with as_file(files("visualizair") / "templates" / template) as source:
            for file in sorted(source.rglob("*")):
                part = file.relative_to(source)
                if file.is_file() and not _NOT_COPIED & set(part.parts):
                    text = file.read_text(encoding="utf-8")
                    copy = target / part
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    # Not with shutil: it copies the SELinux label too, and in a volume that keeps other containers out.
                    copy.write_text(text.replace(_ID, id).replace(_TITLE, title), encoding="utf-8")
    return target
