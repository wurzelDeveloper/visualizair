#!/usr/bin/env python3
"""O2 (quick): the same tracks through pygfx (the scene-graph engine on top of wgpu-py), offscreen on Vulkan.

  env/bin/python native_pygfx.py --gpu intel --data synth_r2M_all_20s

One gfx.Line object, NaN rows between flights, LineMaterial thickness 1.5 px, colour (90,200,255) alpha 24/255,
blended, no depth test. pygfx has no time/altitude/category filter uniforms in its stock line material, so
only S1 (static) and S2 (pan/zoom) are measured. The renderer draws into a 1920x1080 rgba8unorm texture; each
frame ends with a one-pixel read-back of that texture (as in native_wgpu.py), so the GPU's work is inside the
frame time. S1full repeats S1 with the whole image read back every frame.
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--gpu', choices=['intel', 'nvidia'], default='intel')
    ap.add_argument('--data', default='synth_r2M_all_20s')
    ap.add_argument('--decimate', type=int, default=1)
    ap.add_argument('--dur', type=float, default=10)
    ap.add_argument('--durS1', type=float, default=5)
    ap.add_argument('--aa', type=int, default=0, help='1: the line material anti-aliases its edges')
    ap.add_argument('--no-lock', action='store_true')
    ap.add_argument('--out', default=os.path.join(C.HERE, 'results', 'pygfx'))
    a = ap.parse_args()
    import wgpu
    from wgpu.backends.wgpu_native.extras import set_instance_extras
    set_instance_extras(backends=['Vulkan'])
    import pygfx as gfx
    from pygfx.renderers.wgpu.engine.update import ensure_wgpu_object

    R = {'tool': 'pygfx', 'versions': {'pygfx': gfx.__version__, 'wgpu': wgpu.__version__}, 'params': vars(a), 'scenarios': {}, 'load': {}}
    want = a.gpu
    adapters = wgpu.gpu.enumerate_adapters_sync()
    pick = [x for x in adapters if want in (x.info.get('device', '')).lower() and x.info.get('backend_type') == 'Vulkan']
    if not pick:
        raise SystemExit('adapter not found')
    gfx.renderers.wgpu.select_adapter(pick[0])
    try:
        gfx.renderers.wgpu.set_wgpu_limits(**{'max-buffer-size': int(pick[0].limits['max-buffer-size'])})
    except Exception as e:  # keep going with the default limit; large sets will then fail and be reported
        R['limits_error'] = str(e)[:200]

    d = C.load_arrow(a.data)
    if a.decimate > 1:
        d = C.decimate(d, a.decimate)
    name = d['name'].replace('/', '_')
    t = time.perf_counter()
    nv, nf = d['n_vertices'], d['n_flights']
    off = np.asarray(d['offsets'], dtype=np.int64)
    fl = np.repeat(np.arange(nf, dtype=np.int64), np.diff(off))
    dst = np.arange(nv, dtype=np.int64) + fl
    pos = np.full((nv + nf, 3), np.nan, np.float32)
    # Mercator pixels at zoom 12 relative to the country centre keeps float32 exact enough; y up for the camera
    cx, cy = float(C.merc_x(C.COUNTRY['lon'])), float(C.merc_y(C.COUNTRY['lat']))
    K = 512.0 * 2 ** 12
    pos[dst, 0] = (C.merc_x(d['xyz'][:, 0]) - cx) * K
    pos[dst, 1] = -(C.merc_y(d['xyz'][:, 1]) - cy) * K
    pos[dst, 2] = 0
    R['load'].update(vertices=nv, flights=nf, prepare_s=round(time.perf_counter() - t, 3))

    lock, R['lock_wait_s'] = C.acquire_lock(not a.no_lock)
    R['locked'] = lock is not None
    try:
        t = time.perf_counter()
        target = gfx.Texture(dim=2, size=(C.W, C.H, 1), format='rgba8unorm', usage=wgpu.TextureUsage.COPY_SRC)
        renderer = gfx.renderers.WgpuRenderer(target, pixel_ratio=1, ppaa='none')
        scene = gfx.Scene()
        scene.add(gfx.Background.from_color(tuple(c / 255 for c in C.BG) + (1.0,)))
        mat = gfx.LineMaterial(thickness=C.WIDTH, color=(C.COLOR[0] / 255, C.COLOR[1] / 255, C.COLOR[2] / 255, C.ALPHA / 255), aa=bool(a.aa),
                               alpha_mode='blend', depth_test=False, depth_write=False)
        line = gfx.Line(gfx.Geometry(positions=pos), mat)
        scene.add(line)
        camera = gfx.OrthographicCamera(C.W, C.H, maintain_aspect=False)

        def set_cam(cam):
            x0, x1, y0, y1 = C.viewport(cam)
            camera.show_rect((x0 - cx) * K, (x1 - cx) * K, -(y1 - cy) * K, -(y0 - cy) * K, view_dir=(0, 0, -1))

        set_cam(C.COUNTRY)
        renderer.render(scene, camera)
        dev = renderer.device
        wtex = ensure_wgpu_object(target)

        def sync_pixel():
            dev.queue.read_texture({'texture': wtex, 'origin': (C.W // 2, C.H // 2, 0), 'mip_level': 0}, {'offset': 0, 'bytes_per_row': 256}, (1, 1, 1))

        def read_full():
            m = dev.queue.read_texture({'texture': wtex, 'origin': (0, 0, 0), 'mip_level': 0}, {'offset': 0, 'bytes_per_row': C.W * 4}, (C.W, C.H, 1))
            return np.frombuffer(m, np.uint8).reshape(C.H, C.W, 4)

        img = read_full()
        R['load']['first_frame_s'] = round(time.perf_counter() - t, 3)
        R['adapter'] = dict(dev.adapter.info)
        R['target'] = {'size': list(img.shape[:2][::-1]), 'pixel_ratio': 1, 'ppaa': 'none', 'line_aa': bool(a.aa)}
        print(f"adapter: {R['adapter'].get('device')} | {R['adapter'].get('adapter_type')} | {R['adapter'].get('backend_type')} | image {img.shape}", flush=True)
        print(f"{name}: {nv} vertices; load {R['load']}", flush=True)

        def run(dur, per_frame, sync=sync_pixel):
            ms = []
            t0 = time.perf_counter()
            last = t0
            while not ((last - t0) >= dur and len(ms) >= 2):
                per_frame(min(1.0, (last - t0) / dur))
                renderer.render(scene, camera)
                sync()
                now = time.perf_counter()
                ms.append((now - last) * 1000)
                last = now
            return C.summarize_ms(ms)

        def shot(scn):
            renderer.render(scene, camera)
            im = read_full()
            from PIL import Image
            p = os.path.join(C.HERE, 'shots', 'pygfx', a.gpu, f'{name}__{scn}.png')
            os.makedirs(os.path.dirname(p), exist_ok=True)
            Image.fromarray(im[:, :, :3]).save(p, compress_level=3)
            bg = im[0, 0, :3].astype(np.int16)  # pygfx writes linear colour into the unorm target, so take the background from the image
            return p, round(float((np.abs(im[:, :, :3].astype(np.int16) - bg).sum(axis=2) > 6).mean()), 4)

        set_cam(C.COUNTRY)
        r = run(a.durS1, lambda u: None)
        r['what'] = 'static country view, full day'
        r['screenshot'], r['coverage'] = shot('S1')
        R['scenarios']['S1'] = r
        print(f"  S1: fps median {r['fps_median']} p5 {r['fps_p5']} ms median {r['ms_median']} frames {r['frames']} coverage {r['coverage']}", flush=True)
        r = run(a.durS1, lambda u: None, read_full)
        r['what'] = 'S1 with the whole 1920x1080 image read back to the CPU every frame'
        R['scenarios']['S1full'] = r
        print(f"  S1full: fps median {r['fps_median']} p5 {r['fps_p5']} ms median {r['ms_median']} frames {r['frames']}", flush=True)
        r = run(a.dur, lambda u: set_cam(C.zoom_path(u)))
        r['what'] = 'pan and zoom country -> Frankfurt -> country'
        set_cam(C.zoom_path(0.5))
        r['screenshot'], r['coverage'] = shot('S2')
        R['scenarios']['S2'] = r
        print(f"  S2: fps median {r['fps_median']} p5 {r['fps_p5']} ms median {r['ms_median']} frames {r['frames']} coverage {r['coverage']}", flush=True)
    except Exception as e:
        R['fatal'] = f'{type(e).__name__}: {str(e)[:500]}'
        print('FATAL', R['fatal'], flush=True)
    C.release_lock(lock)
    R['memory'] = dict(rss_mb=C.rss_mb(), peak_rss_mb=C.peak_rss_mb())
    C.dump(os.path.join(a.out, a.gpu, name + '.json'), R)


if __name__ == '__main__':
    main()
