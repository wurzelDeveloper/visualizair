"""Spike probe plugin. Backend: serves the flat buffers of one render Arrow file as raw bytes.
Frontend: dist-frontend/index.js, a hand-written ES module (no Vue, no Vite, no pnpm)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pyarrow.ipc as ipc
import tangram_core
from fastapi import APIRouter
from fastapi.responses import Response

router = APIRouter(prefix="/vzprobe", tags=["vzprobe"])
DEFAULT = "data/out/real/render/real_r1M_L2_subset.arrow"  # relative to the working directory; set "arrow" in the config


@dataclass
class ProbeConfig:
    arrow: str = DEFAULT


def _bbox(text: str) -> list[float]:
    """The render files store the box as JSON or as a plain comma-separated list."""
    try:
        v = json.loads(text)
        if isinstance(v, dict):
            v = [v[k] for k in ("lon_min", "lat_min", "lon_max", "lat_max")]
        return [float(x) for x in v]
    except Exception:
        try:
            return [float(x) for x in text.replace("[", "").replace("]", "").split(",")]
        except Exception:
            return [5.5, 47.0, 15.5, 55.5]


@lru_cache(maxsize=2)
def load(path: str) -> dict:
    tb = ipc.open_file(path).read_all()
    meta = {k.decode(): v.decode() for k, v in tb.schema.metadata.items()}
    pos = tb["positions"].combine_chunks()
    off = pos.offsets.to_numpy().astype(np.uint32)
    xyz = pos.values.values.to_numpy()
    t = tb["timestamps"].combine_chunks().values.to_numpy()
    return {
        "meta": {"n_flights": tb.num_rows, "n_vertices": int(off[-1]), "origin": float(meta["day_origin_epoch_s"]),
                 "dataset": meta.get("dataset"), "level": meta.get("level"), "bbox": _bbox(meta.get("bbox_lon_lat", ""))},
        "positions": xyz.astype(np.float32).tobytes(), "start": off.tobytes(), "t": t.astype(np.float32).tobytes(),
    }


def _cfg(state: tangram_core.BackendState) -> str:
    return (state.config.plugins.get("tangram_vzprobe") or {}).get("arrow", DEFAULT)


@router.get("/meta")
async def meta(state: tangram_core.InjectBackendState) -> dict:
    return load(_cfg(state))["meta"]


@router.get("/{name}.bin")
async def buf(name: str, state: tangram_core.InjectBackendState) -> Response:
    d = load(_cfg(state))
    if name not in ("positions", "start", "t"):
        return Response(status_code=404)
    return Response(content=d[name], media_type="application/octet-stream")


plugin = tangram_core.Plugin(frontend_path="dist-frontend", routers=[router], config_class=ProbeConfig)
