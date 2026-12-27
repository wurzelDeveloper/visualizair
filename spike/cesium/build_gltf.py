#!/usr/bin/env python3
"""Pack a render-ready Arrow file (one row per flight) into glTF 2.0 for CesiumJS.

  build_gltf.py IN.arrow OUTDIR [--frame ecef|merc] [--chunk N] [--tiles] [--max-flights N]

Output (all in OUTDIR, NAME = <arrow base name>_<frame>):
  NAME.gltf            one mesh, one LINES primitive per chunk (uint32 indices, two per segment)
  NAME_<k>.bin         the buffers of chunk k
  NAME.meta.json       counts, centre, timings, byte sizes
  with --tiles:  NAME_tiles/tileset.json + one .gltf/.bin pair per chunk (3D Tiles 1.1, refine ADD)

Per-vertex attributes: POSITION (float32 x3), _T_SEC (float32, seconds since day origin),
_ALT_FT (float32, barometric feet), _CAT (uint8 category), _FEATURE_ID_0 (float32 flight row index).
EXT_mesh_features + EXT_structural_metadata make each flight a pickable feature.

Frames:
  ecef  positions are earth-centred earth-fixed metres relative to the centre of the box
        (load with modelMatrix = translation(centre), upAxis Z, forwardAxis X)        -> SCENE3D
  merc  positions are (Web-Mercator x - x0, Web-Mercator y - y0, altitude m) in a local frame
        (load with modelMatrix = eastNorthUpToFixedFrame(centre), upAxis Z, forwardAxis X); in
        SCENE2D / Columbus view with a WebMercatorProjection this lands exactly on the map
        without Cesium's projectTo2D pass                                              -> 2D, CV only
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import pyarrow as pa

A = 6378137.0
F = 1 / 298.257223563
E2 = F * (2 - F)
CENTER_LON, CENTER_LAT = 10.5, 51.25


def ecef(lon_deg, lat_deg, h):
    lon = np.radians(lon_deg, dtype=np.float64)
    lat = np.radians(lat_deg, dtype=np.float64)
    s, c = np.sin(lat), np.cos(lat)
    n = A / np.sqrt(1 - E2 * s * s)
    return (n + h) * c * np.cos(lon), (n + h) * c * np.sin(lon), (n * (1 - E2) + h) * s


def merc(lon_deg, lat_deg):
    lon = np.radians(lon_deg, dtype=np.float64)
    lat = np.radians(lat_deg, dtype=np.float64)
    return A * lon, A * np.log(np.tan(np.pi / 4 + lat / 2))


def pad4(b):
    return b + b'\0' * ((4 - len(b) % 4) % 4)


def build_chunk(name, k, xyz_local, ts, alt, catv, fid, idx, n_flights_total, cat_table, color, outdir, other=None, side=None):
    """Write NAME_k.bin and return (file name, {key: (offset, length)}, total bytes)."""
    parts = [('pos', xyz_local.astype('<f4', copy=False).tobytes()), ('t', ts.astype('<f4', copy=False).tobytes()),
             ('alt', alt.astype('<f4', copy=False).tobytes()), ('cat', pad4(catv.astype('u1', copy=False).tobytes())),
             ('fid', fid.astype('<f4', copy=False).tobytes()), ('idx', idx.astype('<u4', copy=False).tobytes())]
    if other is not None:
        parts += [('other', other.astype('<f4', copy=False).tobytes()), ('side', side.astype('<f4', copy=False).tobytes())]
    offs, off = {}, 0
    binname = f'{name}_{k}.bin'
    with open(os.path.join(outdir, binname), 'wb') as f:
        for key, b in parts:
            offs[key] = (off, len(b))
            f.write(b)
            off += len(b)
    return binname, offs, off


def gltf_doc(chunks, n_flights_total, cat_table_view, color, extra_buffers):
    """chunks: list of dict(bin, offs, total, nv, nidx, pmin, pmax). Returns a glTF JSON object."""
    buffers, views, accessors, prims = [], [], [], []
    for ch in chunks:
        bi = len(buffers)
        buffers.append({'uri': ch['bin'], 'byteLength': ch['total']})
        v0 = len(views)
        o = ch['offs']
        nv = ch['nv']
        views += [
            {'buffer': bi, 'byteOffset': o['pos'][0], 'byteLength': 12 * nv, 'target': 34962},
            {'buffer': bi, 'byteOffset': o['t'][0], 'byteLength': 4 * nv, 'target': 34962},
            {'buffer': bi, 'byteOffset': o['alt'][0], 'byteLength': 4 * nv, 'target': 34962},
            {'buffer': bi, 'byteOffset': o['cat'][0], 'byteLength': nv, 'target': 34962},
            {'buffer': bi, 'byteOffset': o['fid'][0], 'byteLength': 4 * nv, 'target': 34962},
            {'buffer': bi, 'byteOffset': o['idx'][0], 'byteLength': 4 * ch['nidx'], 'target': 34963},
        ]
        a0 = len(accessors)
        accessors += [
            {'bufferView': v0, 'componentType': 5126, 'count': nv, 'type': 'VEC3', 'min': ch['pmin'], 'max': ch['pmax']},
            {'bufferView': v0 + 1, 'componentType': 5126, 'count': nv, 'type': 'SCALAR'},
            {'bufferView': v0 + 2, 'componentType': 5126, 'count': nv, 'type': 'SCALAR'},
            {'bufferView': v0 + 3, 'componentType': 5121, 'count': nv, 'type': 'SCALAR'},
            {'bufferView': v0 + 4, 'componentType': 5126, 'count': nv, 'type': 'SCALAR'},
            {'bufferView': v0 + 5, 'componentType': 5125, 'count': ch['nidx'], 'type': 'SCALAR'},
        ]
        attrs = {'POSITION': a0, '_T_SEC': a0 + 1, '_ALT_FT': a0 + 2, '_CAT': a0 + 3, '_FEATURE_ID_0': a0 + 4}
        if 'other' in o:
            views += [{'buffer': bi, 'byteOffset': o['other'][0], 'byteLength': 12 * nv, 'target': 34962},
                      {'buffer': bi, 'byteOffset': o['side'][0], 'byteLength': 4 * nv, 'target': 34962}]
            accessors += [{'bufferView': v0 + 6, 'componentType': 5126, 'count': nv, 'type': 'VEC3'},
                          {'bufferView': v0 + 7, 'componentType': 5126, 'count': nv, 'type': 'SCALAR'}]
            attrs['_OTHER'] = a0 + 6
            attrs['_SIDE'] = a0 + 7
        prims.append({
            'mode': 4 if 'other' in o else 1,
            'attributes': attrs,
            'indices': a0 + 5,
            'material': 0,
            'extensions': {'EXT_mesh_features': {'featureIds': [{'featureCount': n_flights_total, 'attribute': 0, 'propertyTable': 0}]}},
        })
    # property table: one uint8 category per flight
    bi = len(buffers)
    buffers.append(extra_buffers)
    views.append({'buffer': bi, 'byteOffset': 0, 'byteLength': n_flights_total})
    return {
        'asset': {'version': '2.0', 'generator': 'spike build_gltf.py'},
        'extensionsUsed': ['EXT_mesh_features', 'EXT_structural_metadata', 'KHR_materials_unlit'],
        'scene': 0,
        'scenes': [{'nodes': [0]}],
        'nodes': [{'mesh': 0}],
        'meshes': [{'primitives': prims}],
        'materials': [{'doubleSided': True, 'pbrMetallicRoughness': {'baseColorFactor': color, 'metallicFactor': 0, 'roughnessFactor': 1},
                       'alphaMode': 'BLEND', 'extensions': {'KHR_materials_unlit': {}}}],
        'buffers': buffers,
        'bufferViews': views,
        'accessors': accessors,
        'extensions': {'EXT_structural_metadata': {
            'schema': {'id': 'tracks', 'classes': {'flight': {'properties': {'category': {'type': 'SCALAR', 'componentType': 'UINT8'}}}}},
            'propertyTables': [{'class': 'flight', 'count': n_flights_total, 'properties': {'category': {'values': len(views) - 1}}}],
        }},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('arrow')
    ap.add_argument('outdir')
    ap.add_argument('--frame', choices=['ecef', 'merc'], default='ecef')
    ap.add_argument('--chunk', type=int, default=8_000_000, help='max vertices per primitive / buffer')
    ap.add_argument('--tiles', action='store_true', help='also write a 3D Tiles tileset, one tile per chunk')
    ap.add_argument('--max-flights', type=int, default=0)
    ap.add_argument('--suffix', default='')
    ap.add_argument('--wide', action='store_true', help='two triangles per segment (4 vertices, _OTHER and _SIDE attributes) for pixel-wide lines expanded in the CustomShader')
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    t0 = time.time()
    with pa.memory_map(a.arrow) as src:
        tbl = pa.ipc.open_file(src).read_all()
    pos = tbl.column('positions').chunk(0)
    n = len(pos) if not a.max_flights else min(a.max_flights, len(pos))
    offsets = pos.offsets.to_numpy()[: n + 1].astype(np.int64)
    nv = int(offsets[n])
    xyz = pos.values.values.to_numpy(zero_copy_only=True)[: 3 * nv].reshape(-1, 3)
    ts = tbl.column('timestamps').chunk(0).values.to_numpy(zero_copy_only=True)[:nv]
    alt = tbl.column('alt_ft').chunk(0).values.to_numpy(zero_copy_only=True)[:nv]
    cat = tbl.column('category').chunk(0).to_numpy()[:n]
    t_read = time.time() - t0

    t1 = time.time()
    counts = np.diff(offsets)
    fid = np.repeat(np.arange(n, dtype=np.float32), counts)
    catv = np.repeat(cat.astype(np.uint8), counts)
    lon, lat, h = xyz[:, 0], xyz[:, 1], xyz[:, 2].astype(np.float64)
    if a.frame == 'ecef':
        cx, cy, cz = ecef(np.float64(CENTER_LON), np.float64(CENTER_LAT), 0.0)
        x, y, z = ecef(lon, lat, h)
        local = np.empty((nv, 3), dtype=np.float32)
        local[:, 0] = x - cx
        local[:, 1] = y - cy
        local[:, 2] = z - cz
        center = [float(cx), float(cy), float(cz)]
    else:
        mx0, my0 = merc(np.float64(CENTER_LON), np.float64(CENTER_LAT))
        mx, my = merc(lon, lat)
        local = np.empty((nv, 3), dtype=np.float32)
        local[:, 0] = mx - mx0
        local[:, 1] = my - my0
        local[:, 2] = h
        center = [float(mx0), float(my0), 0.0]
    t_proj = time.time() - t1

    t2 = time.time()
    name = os.path.basename(a.arrow)[:-6] + '_' + a.frame + ('_wide' if a.wide else '') + a.suffix
    color = [90 / 255, 200 / 255, 1.0, 24 / 255]
    # chunk boundaries on flights
    bounds = [0]
    while bounds[-1] < n:
        f0 = bounds[-1]
        f1 = int(np.searchsorted(offsets, offsets[f0] + a.chunk, side='right')) - 1
        f1 = max(f1, f0 + 1)
        bounds.append(min(f1, n))
    chunks = []
    cat_bin = name + '_cat.bin'
    with open(os.path.join(a.outdir, cat_bin), 'wb') as f:
        f.write(pad4(cat.astype('u1').tobytes()))
    cat_buffer = {'uri': cat_bin, 'byteLength': len(pad4(cat.astype('u1').tobytes()))}
    total_bytes = cat_buffer['byteLength']
    for k in range(len(bounds) - 1):
        f0, f1 = bounds[k], bounds[k + 1]
        v0, v1 = int(offsets[f0]), int(offsets[f1])
        m = v1 - v0
        # indices: (i, i+1) for every vertex that is not the last of its flight
        last = np.zeros(m, dtype=bool)
        last[(offsets[f0 + 1: f1 + 1] - v0 - 1)] = True
        starts = np.nonzero(~last)[0].astype(np.uint32)
        idx = np.empty(2 * len(starts), dtype=np.uint32)
        idx[0::2] = starts
        idx[1::2] = starts + 1
        loc = local[v0:v1]
        if a.wide:
            # 4 vertices per segment: (start,-1) (start,+1) (end,+1) (end,-1); the shader offsets each
            # vertex sideways by side * perpendicular(direction to the other end) * half the width
            s0 = starts.astype(np.int64)
            own = np.stack([s0, s0, s0 + 1, s0 + 1], axis=1).reshape(-1)
            oth = np.stack([s0 + 1, s0 + 1, s0, s0], axis=1).reshape(-1)
            side = np.tile(np.array([-1, 1, 1, -1], dtype=np.float32), len(s0))
            base = (4 * np.arange(len(s0), dtype=np.uint32))[:, None]
            widx = (base + np.array([0, 1, 2, 2, 1, 3], dtype=np.uint32)[None, :]).reshape(-1)
            wloc = loc[own]
            binname, offs, total = build_chunk(name, k, wloc, ts[v0:v1][own], alt[v0:v1][own], catv[v0:v1][own], fid[v0:v1][own], widx, n, None, color, a.outdir,
                                               other=loc[oth], side=side)
            m, idx, loc = len(own), widx, wloc
        else:
            binname, offs, total = build_chunk(name, k, loc, ts[v0:v1], alt[v0:v1], catv[v0:v1], fid[v0:v1], idx, n, None, color, a.outdir)
        chunks.append({'bin': binname, 'offs': offs, 'total': total, 'nv': m, 'nidx': len(idx),
                       'pmin': [float(v) for v in loc.min(axis=0)], 'pmax': [float(v) for v in loc.max(axis=0)],
                       'flights': [f0, f1]})
        total_bytes += total
    doc = gltf_doc(chunks, n, None, color, cat_buffer)
    with open(os.path.join(a.outdir, name + '.gltf'), 'w') as f:
        json.dump(doc, f)
    t_write = time.time() - t2

    tiles = None
    if a.tiles:
        td = os.path.join(a.outdir, name + '_tiles')
        os.makedirs(td, exist_ok=True)
        children = []
        for k, ch in enumerate(chunks):
            for fn in (ch['bin'], cat_bin):
                dst = os.path.join(td, fn)
                if not os.path.exists(dst):
                    os.link(os.path.join(a.outdir, fn), dst)
            with open(os.path.join(td, f'{name}_{k}.gltf'), 'w') as f:
                json.dump(gltf_doc([ch], n, None, color, cat_buffer), f)
            children.append({'boundingVolume': {'region': [np.radians(5.4), np.radians(46.9), np.radians(15.6), np.radians(55.6), -500, 40000]},
                             'geometricError': 0, 'content': {'uri': f'{name}_{k}.gltf'}})
        # The glTF is written Z-up in the local frame; a tile transform (applied after Cesium's own
        # y-up-to-z-up rotation) cannot undo that, so the page loads the tileset with a modelMatrix
        # and asset.gltfUpAxis = "Z" (a Cesium-specific field).
        ts_json = {'asset': {'version': '1.1', 'gltfUpAxis': 'Z'}, 'geometricError': 1e6,
                   'root': {'boundingVolume': {'region': [float(np.radians(5.4)), float(np.radians(46.9)), float(np.radians(15.6)), float(np.radians(55.6)), -500, 40000]},
                            'geometricError': 1e5, 'refine': 'ADD',
                            'children': [{**c, 'boundingVolume': {'region': [float(v) for v in c['boundingVolume']['region']]}} for c in children]}}
        with open(os.path.join(td, 'tileset.json'), 'w') as f:
            json.dump(ts_json, f)
        tiles = name + '_tiles/tileset.json'

    meta = {'name': name, 'source': os.path.basename(a.arrow), 'frame': a.frame, 'flights': n, 'vertices': nv, 'segments': nv - n,
            'wide': a.wide, 'gpu_vertices': sum(c['nv'] for c in chunks), 'chunks': len(chunks), 'center_lon_lat': [CENTER_LON, CENTER_LAT], 'center_xyz': center,
            'bytes_total': total_bytes, 'bytes_per_vertex': round(total_bytes / nv, 2), 'tileset': tiles,
            'build_s': {'read_arrow': round(t_read, 3), 'project_and_expand': round(t_proj, 3), 'write': round(t_write, 3), 'total': round(time.time() - t0, 3)}}
    with open(os.path.join(a.outdir, name + '.meta.json'), 'w') as f:
        json.dump(meta, f, indent=1)
    print(json.dumps(meta))


if __name__ == '__main__':
    sys.exit(main())
