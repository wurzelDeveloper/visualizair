"""Puts the files of an export into one zip file, which is what a browser can save."""

from __future__ import annotations

import time
import zipfile
from collections.abc import Callable
from pathlib import Path

#: Of these the content is compressed already. Packing it again takes long and saves nothing.
_COMPRESSED = (".parquet", ".gz", ".zip")
#: The lowest level: the files of a whole country are a gigabyte, and somebody waits for them.
_LEVEL = 1
_PART = 1 << 20


def disk_is_full_text(folder: Path) -> str:
    return (
        f"The disk is full. An export is put together in {folder} before the browser gets it. "
        "Make room there, or export less: fewer flights, or one position per 5 or 30 seconds. Earlier exports wait there "
        "for up to a day. They are removed when the server is stopped."
    )


def pack(folder: Path, target: Path, name: str, progress: Callable[[float], None]) -> None:
    """Moves all files in ``folder`` into the zip file ``target``, below a folder ``name``.

    Each file is deleted as soon as it is packed, so that the disk does not need the room of all of them twice.
    """
    files = sorted(
        (file for file in folder.rglob("*") if file.is_file()), key=lambda file: file.stat().st_size
    )
    total = sum(file.stat().st_size for file in files) or 1
    done = 0
    with zipfile.ZipFile(target, "x", compresslevel=_LEVEL) as archive:
        for file in files:
            entry = zipfile.ZipInfo(f"{name}/{file.relative_to(folder).as_posix()}", time.localtime()[:6])
            entry.compress_type = zipfile.ZIP_STORED if file.suffix in _COMPRESSED else zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            with file.open("rb") as source, archive.open(entry, "w", force_zip64=True) as packed:
                while part := source.read(_PART):
                    packed.write(part)
                    done += len(part)
                    progress(done / total)
            file.unlink()
