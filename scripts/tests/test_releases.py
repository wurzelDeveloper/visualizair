"""The programs that look at packages and image before anybody gets them.

uv run --project packages/visualizair pytest scripts/tests
"""

import io
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import build_wheels  # noqa: E402
import check_wheels  # noqa: E402

# --- Packages ---------------------------------------------------------------------------------------------------


def build(
    folder: Path, wheel: dict[str, list[str]] | None = None, source: dict[str, list[str]] | None = None
):
    """Complete packages without content, and in them the files that a test adds."""
    for name, needed in check_wheels.NEEDED.items():
        files = [f"{file}x.js" if file.endswith("/") else file for file in needed]
        with zipfile.ZipFile(folder / f"{name}-0.1.0-py3-none-any.whl", "w") as package:
            info = [f"{name}-0.1.0.dist-info/{file}" for file in check_wheels.DIST_INFO]
            for file in (*files, *info, *(wheel or {}).get(name, [])):
                package.writestr(file, "")
        with tarfile.open(folder / f"{name}-0.1.0.tar.gz", "w:gz") as package:
            inside = [f"src/{file}" for file in files]
            for file in (*inside, *check_wheels.AROUND, "tests/test_x.py", *(source or {}).get(name, [])):
                package.addfile(tarfile.TarInfo(f"{name}-0.1.0/{file}"), io.BytesIO())


def test_complete_packages(tmp_path, capsys):
    build(tmp_path)
    assert check_wheels.main(tmp_path) == 0, capsys.readouterr().out


@pytest.mark.parametrize(
    "file",
    [
        "myday/flights.parquet",
        "opensky-account.txt",
        "account.toml",
        ".env",
        "src/visualizair/my-recording.csv",
        "src/visualizair/data/hamburg.parquet",
        "tests/traces.json",
    ],
)
def test_a_stray_file_in_a_source_package(tmp_path, capsys, file):
    build(tmp_path, source={"visualizair": [file]})
    assert check_wheels.main(tmp_path) == 1
    assert f"visualizair-0.1.0.tar.gz contains {file.removeprefix('src/')}" in capsys.readouterr().out


@pytest.mark.parametrize("file", ["my-recording.csv", ".env", "tests/test_x.py", "node_modules/x.js"])
def test_a_stray_file_in_a_wheel(tmp_path, capsys, file):
    build(tmp_path, wheel={"visualizair_server": [f"visualizair_server/{file}"]})
    assert check_wheels.main(tmp_path) == 1
    assert f"any.whl contains visualizair_server/{file}" in capsys.readouterr().out


@pytest.mark.parametrize(("system", "npm"), [("linux", "npm"), ("darwin", "npm"), ("win32", "npm.cmd")])
def test_the_build_on_each_system(tmp_path, monkeypatch, system, npm):
    """The steps in their order, and that the first failure ends them."""
    ran = []

    def run(command, cwd):
        ran.append(" ".join(command))
        return subprocess.CompletedProcess(command, 7 if ran[-1].endswith("visualizair-server") else 0)

    monkeypatch.setattr(build_wheels, "ROOT", tmp_path)
    monkeypatch.setattr(build_wheels.sys, "platform", system)
    monkeypatch.setattr(build_wheels.shutil, "which", lambda name: name)
    monkeypatch.setattr(build_wheels.subprocess, "run", run)
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist/old.whl").touch()
    with pytest.raises(SystemExit, match="7"):
        build_wheels.main(["v0.1.0"])
    assert not (tmp_path / "dist").exists()
    assert ran == [
        f"{sys.executable} scripts/check_versions.py v0.1.0",
        f"{npm} ci --ignore-scripts --no-audit --no-fund",
        f"{npm} run build",
        "uv build --out-dir dist packages/visualizair",
        "uv build --out-dir dist packages/visualizair-server",
    ]


def test_a_file_that_is_missing(tmp_path, capsys):
    build(tmp_path)
    with zipfile.ZipFile(tmp_path / "visualizair_server-0.1.0-py3-none-any.whl", "w") as package:
        package.writestr("visualizair_server/x.py", "")
    assert check_wheels.main(tmp_path) == 1
    assert "lacks visualizair_server/static/index.html" in capsys.readouterr().out


# --- Licences in the image --------------------------------------------------------------------------------------


def notices(tmp_path: Path, *libraries: str) -> subprocess.CompletedProcess:
    """Runs the program with invented packages in the place of the installed ones."""
    installed = tmp_path / "site-packages"
    for name in ("pyproj", "visualizair-server"):
        info = installed / f"{name.replace('-', '_')}-1.0.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.4\nName: {name}\nVersion: 1.0\nLicense-Expression: MIT\n"
        )
    static = installed / "visualizair_server" / "static"
    static.mkdir(parents=True)
    (static / "THIRD-PARTY-NOTICES.txt").write_text("Licences of the page")
    for library in libraries:
        file = installed / library
        file.parent.mkdir(exist_ok=True)
        file.touch()
    code = f"import sys, runpy; sys.path.insert(0, {str(installed)!r}); runpy.run_path({str(ROOT / 'docker/notices.py')!r})"
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)


def test_libraries_inside_a_package_bring_their_licences(tmp_path):
    names = ("libcurl-27c1359b.so.4.8.0", "libnghttp2-d2324274.so.14.29.5", "libtiff-7452557f.so.6.3.0")
    done = notices(
        tmp_path, *(f"pyproj.libs/{name}" for name in names), "pyproj.libs/libproj-bde9a34c.so.25.9.8.1"
    )
    assert done.returncode == 0, done.stderr
    for holder in ("Daniel Stenberg", "Tatsuhiro Tsujikawa", "Sam Leffler", "Licences of the page"):
        assert holder in done.stdout


@pytest.mark.parametrize(
    "library", ["pyproj.libs/libjpeg-0123abcd.so.62", "other.libs/libcurl-27c1359b.so.4.8.0"]
)
def test_an_unknown_library_ends_the_build(tmp_path, library):
    done = notices(tmp_path, library)
    assert done.returncode != 0 and "Look up its licence" in done.stderr
