"""Are all packages in the same version? Needs only Python.

python scripts/check_versions.py            compares
python scripts/check_versions.py v0.1.0     also with the name of a release

Each Python package states its version in `__version__` of its `__init__.py`, and nowhere else. The packages of the page
are never published, but they carry the same number.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
PYTHON = ("visualizair", "visualizair-server", "visualizair-testdata", "visualizair-downloads")
PAGE = ("app", "sdk", "tracks")


def main() -> int:
    versions = {}
    for package in PYTHON:
        file = f"packages/{package}/src/{package.replace('-', '_')}/__init__.py"
        versions[file] = found(r'^__version__ = "(.+)"$', (ROOT / file).read_text("utf-8"), file)
    locked = json.loads((ROOT / "package-lock.json").read_text("utf-8"))["packages"]
    for package in PAGE:
        file = f"web/{package}/package.json"
        content = json.loads((ROOT / file).read_text("utf-8"))
        versions[file] = content["version"]
        versions[f"package-lock.json, {package}"] = locked[f"web/{package}"]["version"]
        for name, wanted in content["dependencies"].items():
            if name.startswith("@visualizair/"):
                versions[f"{file}, {name}"] = wanted
    if len(sys.argv) > 1:
        versions["the release"] = sys.argv[1].removeprefix("v")

    problems = []
    version = versions[next(iter(versions))]
    if len(set(versions.values())) > 1:
        problems.append("The versions differ:\n" + "\n".join(f"  {v:<14} {k}" for k, v in versions.items()))
    # The packages use parts of the engine that can change with every 0.x, so they ask for the same 0.x.
    wanted = f"visualizair=={'.'.join(version.split('.')[:2])}.*"
    for package in PYTHON[1:]:
        file = f"packages/{package}/pyproject.toml"
        if f'"{wanted}"' not in (ROOT / file).read_text("utf-8"):
            problems.append(f"{file} has to depend on {wanted}")
    print("\n".join(problems) or f"Everything is {version}.")
    return 1 if problems else 0


def found(pattern: str, text: str, file: str) -> str:
    match = re.search(pattern, text, re.MULTILINE)
    if not match:
        sys.exit(f"{file} has no line that fits {pattern}")
    return match[1]


sys.exit(main())
