"""Builds the page and then all Python packages into dist/.

uv run --no-project scripts/build_wheels.py

Needs Node 22.12 or newer and uv (https://docs.astral.sh/uv). With the name of a release behind it, it also compares that.
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
PACKAGES = ("visualizair", "visualizair-server", "visualizair-testdata", "visualizair-downloads")


def main(arguments: list[str]) -> int:
    # Windows starts npm by its whole name only: "npm" alone is a script for other systems there.
    npm = program("npm.cmd" if sys.platform == "win32" else "npm")
    uv = program("uv")
    run(sys.executable, "scripts/check_versions.py", *arguments)
    if not (ROOT / "node_modules").is_dir():
        run(npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    run(npm, "run", "build")
    if (ROOT / "dist").exists():
        shutil.rmtree(ROOT / "dist")
    for package in PACKAGES:
        # The wheel is made from the source package, so both are complete.
        run(uv, "build", "--out-dir", "dist", f"packages/{package}")
    run(sys.executable, "scripts/check_wheels.py", "dist")
    return 0


def program(name: str) -> str:
    return shutil.which(name) or sys.exit(
        f"{name} is missing. See the first lines of scripts/build_wheels.py."
    )


def run(*command: str) -> None:
    """The first program that fails has said why, and ends this one."""
    code = subprocess.run(command, cwd=ROOT).returncode
    if code:
        sys.exit(code)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
