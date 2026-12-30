"""Is everything in the finished packages that they need, and nothing else? Needs only Python.

python scripts/check_wheels.py dist

Looks at the wheels, and at the source packages (.tar.gz) if there are any.
"""

import sys
import tarfile
import zipfile
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

#: Wheel, and files that have been forgotten before or that nobody would miss until a user does.
NEEDED = {
    "visualizair": [
        "visualizair/bundled/",
        "visualizair/data/",
        "visualizair/profiles/visualizair.toml",
        "visualizair/style/default.toml",
        "visualizair/templates/plugin/plugin.py",
        "visualizair/templates/typescript/types/types.ts",
    ],
    "visualizair_server": [
        "visualizair_server/static/index.html",
        "visualizair_server/static/assets/",
        "visualizair_server/static/shared/deck-core.js",
        "visualizair_server/static/types/",
        "visualizair_server/static/THIRD-PARTY-NOTICES.txt",
        "visualizair_server/basemap/LICENCES.md",
        "visualizair_server/basemap/glyphs/OFL.txt",
        "visualizair_server/basemap/countries.geojson.gz",
    ],
    "visualizair_testdata": [
        "visualizair_testdata/command.py",
        "visualizair_testdata/example_day/example-day.toml",
    ],
    "visualizair_downloads": [
        "visualizair_downloads/plugin.py",
        "visualizair_downloads/transport.py",
        "visualizair_downloads/adsblol/day.py",
        "visualizair_downloads/opensky/__init__.py",
    ],
}
#: What a computer leaves behind, and sources of the page.
UNWANTED = ("node_modules/", "__pycache__/", ".venv/", ".map")

#: Everything else in the packages has to be code or on this list. A recording or an account file that somebody has left
#: between the sources would otherwise be published with them. `*` also stands for folders.
BASEMAP = ("admin1", "borders", "countries", "lakes", "places", "rivers", "roads", "urban")
CODE = (".py", ".ts", ".js", ".css", ".html", ".svg", ".toml", ".md")
KNOWN = {
    "visualizair": [
        "visualizair/data/airports.parquet",
        "visualizair/data/runways.parquet",
        "visualizair/style/style.schema.json",
        "visualizair/templates/typescript/package.json",
        "visualizair/templates/typescript/tsconfig.json",
        "tests/recurring_cases.json",
        "tests/style_cases.json",
        "tests/style_default.json",
    ],
    "visualizair_server": [
        *(f"visualizair_server/basemap/{name}.geojson.gz" for name in BASEMAP),
        "visualizair_server/basemap/glyphs/Noto Sans Regular/*.pbf.gz",
        "visualizair_server/basemap/glyphs/OFL.txt",
        "visualizair_server/static/THIRD-PARTY-NOTICES.txt",
        "scripts/tsconfig.json",
    ],
    "visualizair_testdata": [],
    "visualizair_downloads": [],
}
#: Beside the code in a source package, and what the build adds to a wheel.
AROUND = ("README.md", "LICENSE", "PKG-INFO", "pyproject.toml", "uv.lock", "hatch_build.py", ".gitignore")
DIST_INFO = ("METADATA", "WHEEL", "RECORD", "entry_points.txt", "licenses/LICENSE")


def main(folder: Path) -> int:
    problems = []
    for name, needed in NEEDED.items():
        wheels = list(folder.glob(f"{name}-*.whl"))
        if len(wheels) != 1:
            problems.append(f"{folder} has {len(wheels)} wheels of {name}, not one")
            continue
        for package in (*wheels, *folder.glob(f"{name}-*.tar.gz")):
            files = content(package)
            problems += [
                f"{package.name} lacks {n}" for n in needed if not any(f.startswith(n) for f in files)
            ]
            if not any(f.endswith("LICENSE") for f in files):
                problems.append(f"{package.name} lacks LICENSE")
            unwanted = (*UNWANTED, "tests/", "scripts/") if package.suffix == ".whl" else UNWANTED
            strange = [f for f in files if any(u in f for u in unwanted) or not is_known(f, name)]
            problems += [f"{package.name} contains {f}, which does not belong there" for f in strange]
            print(f"{package.name}: {len(files)} files, {package.stat().st_size / 1e6:.1f} MB")
    if problems:
        print("\n".join(problems))
        print(
            "Do not pass these packages on. A new file that belongs there has to be named in check_wheels.py."
        )
        return 1
    print("Complete.")
    return 0


def content(package: Path) -> list[str]:
    """The files, named as in the wheel: without the folder with the version, and without `src`."""
    if package.suffix == ".whl":
        with zipfile.ZipFile(package) as wheel:
            return wheel.namelist()
    with tarfile.open(package) as source:
        files = [member.name.partition("/")[2] for member in source if not member.isdir()]
    return [file.removeprefix("src/") for file in files]


def is_known(file: str, name: str) -> bool:
    folder, _, rest = file.partition("/")
    if not rest:
        return file in AROUND
    if folder.endswith(".dist-info"):
        return rest in DIST_INFO
    code = folder in (name, "tests", "scripts") and PurePosixPath(file).suffix in CODE
    return code or any(fnmatchcase(file, known) for known in KNOWN[name])


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
