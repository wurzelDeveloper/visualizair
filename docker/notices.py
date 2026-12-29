"""Prints the licences of everything that others wrote in the image: for THIRD-PARTY-NOTICES.txt.

Made from what is really installed, so it cannot be out of date. A package without a licence text ends the build, and so
does a library in a folder `*.libs` that LIBRARIES does not know.
"""

import re
import sys
from collections import defaultdict
from importlib.metadata import Distribution, distributions
from pathlib import Path

LINE = "=" * 100
LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice|authors)", re.IGNORECASE)

#: Libraries that others have put into their packages, by package. None: the package has the licence, or none is needed.
#: Otherwise the text is in `licences`, taken from the source of the library.
LIBRARIES = {
    "numpy": {"libscipy_openblas64_": None},
    "pyproj": {
        "libproj": None,
        "libsqlite3": None,  # public domain
        "libcurl": "curl.txt",
        "libnghttp2": "nghttp2.txt",
        "libtiff": "libtiff.txt",
    },
    "shapely": {"libgeos": None, "libgeos_c": None},
}

INTRODUCTION = """visualizAIR is under the Apache License 2.0, see /LICENSE. This image also contains programs, fonts and data of others:

1. the Python packages below, in /opt/visualizair;
2. the programs, fonts and map data of the page, at the end of this text;
3. Python (/usr/local/lib/python3.13/LICENSE.txt) and Debian. The licences of the Debian packages are in the image, in
   /usr/share/doc/*/copyright.
"""


def main() -> None:
    print(INTRODUCTION)
    libraries = _texts_of_libraries()
    missing = []
    found = {found.metadata["Name"]: found for found in distributions(path=[_site_packages()])}
    for name in sorted(found, key=str.lower):
        if name.startswith("visualizair"):
            continue
        texts = _texts(found[name])
        licence = _licence(found[name])
        if not texts and not licence:
            missing.append(name)
        _section(
            f"{name} {found[name].version}: {licence or 'see below'}", "\n\n".join(texts + libraries[name])
        )
    if missing:
        sys.exit(f"No licence found for {', '.join(missing)}")
    print(f"\n\n{LINE}\nThe page\n{LINE}\n")
    page = found["visualizair-server"].locate_file("visualizair_server/static/THIRD-PARTY-NOTICES.txt")
    print(Path(page).read_text("utf-8"))


def _site_packages() -> str:
    return next(path for path in sys.path if path.endswith("site-packages"))


def _licence(package: Distribution) -> str:
    """The short name, from whichever field the author has used."""
    metadata = package.metadata
    classifiers = [
        value.rsplit(" :: ", 1)[-1]
        for value in metadata.get_all("Classifier", [])
        if value.startswith("License :: ")
    ]
    old = (metadata.get("License") or "").partition("\n")[0]  # some put the whole text there
    return metadata.get("License-Expression") or ", ".join(classifiers) or old


def _texts(package: Distribution) -> list[str]:
    files = [
        file
        for file in package.files or ()
        if ".dist-info" in file.parts[0] and ("licenses" in file.parts or LICENCE_FILE.search(file.name))
    ]
    return [
        Path(package.locate_file(file)).read_text("utf-8", "replace").strip() for file in sorted(set(files))
    ]


def _texts_of_libraries() -> dict[str, list[str]]:
    texts = defaultdict(list)
    for file in sorted(Path(_site_packages()).glob("*.libs/*")):
        package = file.parent.name.removesuffix(".libs")
        library = re.split(r"-[0-9a-f]{8}|\.so", file.name)[0]  # libcurl-27c1359b.so.4.8.0
        known = LIBRARIES.get(package, {})
        if library not in known:
            sys.exit(
                f"{package} contains {library}. Look up its licence and add it to LIBRARIES in docker/notices.py"
            )
        if known[library]:
            text = Path(__file__).with_name("licences").joinpath(known[library]).read_text("utf-8")
            texts[package].append(f"{library}, which is part of this package:\n\n{text.strip()}")
    return texts


def _section(title: str, text: str) -> None:
    print(f"{LINE}\n{title}\n{LINE}\n\n{text}\n")


main()
