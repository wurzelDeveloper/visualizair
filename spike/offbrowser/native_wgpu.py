#!/usr/bin/env python3
"""O2: native GPU track rendering with wgpu-py (wgpu-native on Vulkan), offscreen, own WGSL shader.

  env/bin/python native_wgpu.py --gpu intel --data synth_r2M_all_20s --scenarios S1,S2,S3,S4

One GPU buffer of 20 bytes per vertex (lon, lat, t, alt_ft as float32 + a uint32 with the category
and an end-of-flight flag). Each line segment is one instance of a 4-vertex triangle strip; the same
buffer is bound twice, the second time one vertex further on, so an instance sees both of its ends.
The vertex shader projects to Web Mercator, widens the segment to --width pixels and collapses it when
the time / altitude / category uniforms filter its start vertex out (what deck.gl's DataFilterExtension
does per segment). Blending is source-over with alpha 24/255, as in the browser harness.

Every frame is closed by copying one pixel of the target to a buffer and mapping it, so the frame
time includes the GPU's work ("sync=pixel", the equivalent of gl.finish() + 1 px readPixels in bench.js).
--sync full reads the whole 1920x1080 image back each frame; --sync none only submits (not a result).
"""
import argparse
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

SHADER = """
struct U {
  center: vec2<f32>,      // Mercator units (0..1), y southward
  scale: f32,             // pixels per Mercator unit
  half_width: f32,        // pixels
  viewport: vec2<f32>,    // pixels
  t_range: vec2<f32>,
  alt_range: vec2<f32>,
  cat_mask: u32,
  _pad: u32,
  color: vec4<f32>,
};
@group(0) @binding(0) var<uniform> u: U;

struct VIn {
  @builtin(vertex_index) vi: u32,
  @location(0) a_ll: vec2<f32>,
  @location(1) a_ta: vec2<f32>,
  @location(2) a_meta: u32,
  @location(3) b_ll: vec2<f32>,
};

const PI: f32 = 3.14159265358979;

fn merc(ll: vec2<f32>) -> vec2<f32> {
  let x = ll.x / 360.0 + 0.5;
  let y = 0.5 - log(tan(PI / 4.0 + ll.y * PI / 360.0)) / (2.0 * PI);
  return vec2<f32>(x, y);
}

@vertex
fn vs(v: VIn) -> @builtin(position) vec4<f32> {
  let cat = v.a_meta & 0xffu;
  let last = (v.a_meta >> 8u) & 1u;
  let keep = last == 0u
    && v.a_ta.x >= u.t_range.x && v.a_ta.x <= u.t_range.y
    && v.a_ta.y >= u.alt_range.x && v.a_ta.y <= u.alt_range.y
    && ((u.cat_mask >> cat) & 1u) == 1u;
  if (!keep) { return vec4<f32>(0.0, 0.0, 0.0, 0.0); }
  let pa = (merc(v.a_ll) - u.center) * u.scale;   // pixels from the screen centre, y down
  let pb = (merc(v.b_ll) - u.center) * u.scale;
  var d = pb - pa;
  let len = length(d);
  if (len > 1e-6) { d = d / len; } else { d = vec2<f32>(1.0, 0.0); }
  let nrm = vec2<f32>(-d.y, d.x);
  let side = f32(v.vi & 1u) * 2.0 - 1.0;
  let end = f32((v.vi >> 1u) & 1u);
  let p = mix(pa, pb, end) + nrm * side * u.half_width;
  return vec4<f32>(p.x / (u.viewport.x * 0.5), -p.y / (u.viewport.y * 0.5), 0.0, 1.0);
}

@fragment
fn fs() -> @location(0) vec4<f32> {
  return u.color;
}
"""

STRIDE = 20


def pack_vertices(d):
    """(lon, lat, t, alt_ft) float32 + uint32 meta = category | end_of_flight << 8; 20 bytes per vertex."""
    nv = d['n_vertices']
    rec = np.empty(nv, dtype=np.dtype([('lon', '<f4'), ('lat', '<f4'), ('t', '<f4'), ('alt', '<f4'), ('meta', '<u4')]))
    rec['lon'] = d['xyz'][:, 0]
    rec['lat'] = d['xyz'][:, 1]
    rec['t'] = d['t']
    rec['alt'] = d['alt']
    off = np.asarray(d['offsets'], dtype=np.int64)
    meta = np.repeat(d['cat'].astype(np.uint32), np.diff(off))
    meta[off[1:] - 1] |= np.uint32(256)
    rec['meta'] = meta
    return rec


def nvidia_used_mib():
    try:
        o = subprocess.run(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5).stdout.strip()
        return int(o.splitlines()[0])
    except Exception:
        return None


class Renderer:
    def __init__(self, gpu, msaa=1, width=C.WIDTH, chunk_vertices=None):
        import wgpu
        from wgpu.backends.wgpu_native.extras import set_instance_extras
        self.wgpu = wgpu
        set_instance_extras(backends=['Vulkan'])
        adapters = wgpu.gpu.enumerate_adapters_sync()
        self.all_adapters = [dict(a.info) for a in adapters]
        want = {'intel': 'intel', 'nvidia': 'nvidia', 'software': 'llvmpipe'}[gpu]
        pick = [a for a in adapters if want in (a.info.get('device', '') + ' ' + a.info.get('description', '')).lower() and a.info.get('backend_type') == 'Vulkan']
        if not pick:
            raise SystemExit(f'no Vulkan adapter matching {want!r}; found: {self.all_adapters}')
        self.adapter = pick[0]
        self.info = dict(self.adapter.info)
        lim = self.adapter.limits
        self.adapter_limits = {k: lim[k] for k in ('max-buffer-size', 'max-vertex-buffers', 'max-texture-dimension-2d') if k in lim}
        mbs = int(lim.get('max-buffer-size', 256 << 20))
        self.device = self.adapter.request_device_sync(required_limits={'max-buffer-size': mbs})
        self.max_buffer = mbs
        self.msaa = msaa
        self.half_width = width / 2
        self.chunk_vertices = chunk_vertices
        dev = self.device
        fmt = wgpu.TextureFormat.rgba8unorm
        self.target = dev.create_texture(size=(C.W, C.H, 1), format=fmt, usage=wgpu.TextureUsage.RENDER_ATTACHMENT | wgpu.TextureUsage.COPY_SRC)
        self.target_view = self.target.create_view()
        self.ms_view = None
        if msaa > 1:
            self.ms_tex = dev.create_texture(size=(C.W, C.H, 1), format=fmt, sample_count=msaa, usage=wgpu.TextureUsage.RENDER_ATTACHMENT)
            self.ms_view = self.ms_tex.create_view()
        self.ubuf = dev.create_buffer(size=64, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self.px_buf = dev.create_buffer(size=256, usage=wgpu.BufferUsage.COPY_DST | wgpu.BufferUsage.MAP_READ)
        self.full_buf = dev.create_buffer(size=C.W * C.H * 4, usage=wgpu.BufferUsage.COPY_DST | wgpu.BufferUsage.MAP_READ)
        shader = dev.create_shader_module(code=SHADER)
        bgl = dev.create_bind_group_layout(entries=[{'binding': 0, 'visibility': wgpu.ShaderStage.VERTEX | wgpu.ShaderStage.FRAGMENT, 'buffer': {'type': wgpu.BufferBindingType.uniform}}])
        self.bind = dev.create_bind_group(layout=bgl, entries=[{'binding': 0, 'resource': {'buffer': self.ubuf, 'offset': 0, 'size': 64}}])
        inst = wgpu.VertexStepMode.instance
        self.pipeline = dev.create_render_pipeline(
            layout=dev.create_pipeline_layout(bind_group_layouts=[bgl]),
            vertex={'module': shader, 'entry_point': 'vs', 'buffers': [
                {'array_stride': STRIDE, 'step_mode': inst, 'attributes': [
                    {'format': wgpu.VertexFormat.float32x2, 'offset': 0, 'shader_location': 0},
                    {'format': wgpu.VertexFormat.float32x2, 'offset': 8, 'shader_location': 1},
                    {'format': wgpu.VertexFormat.uint32, 'offset': 16, 'shader_location': 2}]},
                {'array_stride': STRIDE, 'step_mode': inst, 'attributes': [
                    {'format': wgpu.VertexFormat.float32x2, 'offset': 0, 'shader_location': 3}]}]},
            primitive={'topology': wgpu.PrimitiveTopology.triangle_strip, 'cull_mode': wgpu.CullMode.none},
            depth_stencil=None,
            multisample={'count': msaa, 'mask': 0xFFFFFFFF, 'alpha_to_coverage_enabled': False},
            fragment={'module': shader, 'entry_point': 'fs', 'targets': [{
                'format': fmt,
                'blend': {'color': {'src_factor': wgpu.BlendFactor.src_alpha, 'dst_factor': wgpu.BlendFactor.one_minus_src_alpha, 'operation': wgpu.BlendOperation.add},
                          'alpha': {'src_factor': wgpu.BlendFactor.one, 'dst_factor': wgpu.BlendFactor.one_minus_src_alpha, 'operation': wgpu.BlendOperation.add}},
                'write_mask': wgpu.ColorWrite.ALL}]})
        self.chunks = []
        self.u = np.zeros(1, dtype=np.dtype([('center', '<f4', 2), ('scale', '<f4'), ('hw', '<f4'), ('vp', '<f4', 2), ('t', '<f4', 2), ('alt', '<f4', 2),
                                             ('mask', '<u4'), ('pad', '<u4'), ('color', '<f4', 4)]))
        assert self.u.nbytes == 64, self.u.nbytes
        self.u['hw'] = self.half_width
        self.u['vp'] = (C.W, C.H)
        self.u['color'] = (C.COLOR[0] / 255, C.COLOR[1] / 255, C.COLOR[2] / 255, C.ALPHA / 255)

    def upload(self, rec):
        """Upload the vertex records; chunks overlap by one vertex so no segment is lost at a chunk border."""
        wgpu = self.wgpu
        nv = len(rec)
        per = self.chunk_vertices or min(nv, self.max_buffer // STRIDE - 1)
        self.chunks = []
        raw = rec.view(np.uint8).reshape(-1)
        a = 0
        while a < nv - 1:
            b = min(nv, a + per)
            buf = self.device.create_buffer(size=(b - a) * STRIDE, usage=wgpu.BufferUsage.VERTEX | wgpu.BufferUsage.COPY_DST)
            # write in slices of at most 256 MB to keep staging memory small
            step = (256 << 20) // STRIDE
            for s in range(a, b, step):
                e = min(b, s + step)
                self.device.queue.write_buffer(buf, (s - a) * STRIDE, raw[s * STRIDE:e * STRIDE])
            self.chunks.append((buf, b - a))
            a = b - 1
        self.gpu_bytes = sum(n for _, n in self.chunks) * STRIDE
        return len(self.chunks)

    def set_state(self, cam, t_range=(-1.0, C.DAY + 1), alt_range=(-1e7, 1e7), cats=(0, 1, 2, 3, 4)):
        u = self.u
        u['center'] = (float(C.merc_x(cam['lon'])), float(C.merc_y(cam['lat'])))
        u['scale'] = 512.0 * 2.0 ** cam['zoom']
        u['t'] = t_range
        u['alt'] = alt_range
        u['mask'] = sum(1 << c for c in cats)
        self.device.queue.write_buffer(self.ubuf, 0, u.tobytes())

    def frame(self, sync='pixel'):
        """Draw one frame. Returns the full image (H, W, 4) when sync == 'full', else None."""
        wgpu = self.wgpu
        enc = self.device.create_command_encoder()
        att = {'view': self.ms_view or self.target_view, 'resolve_target': self.target_view if self.ms_view else None,
               'clear_value': (C.BG[0] / 255, C.BG[1] / 255, C.BG[2] / 255, 1.0), 'load_op': wgpu.LoadOp.clear, 'store_op': wgpu.StoreOp.store}
        rp = enc.begin_render_pass(color_attachments=[att])
        rp.set_pipeline(self.pipeline)
        rp.set_bind_group(0, self.bind)
        for buf, n in self.chunks:
            rp.set_vertex_buffer(0, buf, 0, (n - 1) * STRIDE)
            rp.set_vertex_buffer(1, buf, STRIDE, (n - 1) * STRIDE)
            rp.draw(4, n - 1, 0, 0)
        rp.end()
        if sync == 'pixel':
            enc.copy_texture_to_buffer({'texture': self.target, 'mip_level': 0, 'origin': (C.W // 2, C.H // 2, 0)},
                                       {'buffer': self.px_buf, 'offset': 0, 'bytes_per_row': 256, 'rows_per_image': 1}, (1, 1, 1))
        elif sync == 'full':
            enc.copy_texture_to_buffer({'texture': self.target, 'mip_level': 0, 'origin': (0, 0, 0)},
                                       {'buffer': self.full_buf, 'offset': 0, 'bytes_per_row': C.W * 4, 'rows_per_image': C.H}, (C.W, C.H, 1))
        self.device.queue.submit([enc.finish()])
        if sync == 'pixel':
            self.px_buf.map_sync(wgpu.MapMode.READ, 0, 4)
            self.px_buf.unmap()
        elif sync == 'full':
            self.full_buf.map_sync(wgpu.MapMode.READ)
            img = np.frombuffer(self.full_buf.read_mapped(), dtype=np.uint8).reshape(C.H, C.W, 4).copy()
            self.full_buf.unmap()
            return img
        return None


def run_timed(r, dur, per_frame, sync, max_frames=200000):
    ms = []
    t0 = time.perf_counter()
    last = t0
    while True:
        el = last - t0
        if (el >= dur and len(ms) >= 2) or len(ms) >= max_frames:
            break
        per_frame(min(1.0, el / dur))
        r.frame(sync)
        now = time.perf_counter()
        ms.append((now - last) * 1000)
        last = now
    out = C.summarize_ms(ms)
    out['seconds'] = round(last - t0, 2)
    return out


def coverage(img):
    bg = np.array(C.BG + (255,), dtype=np.int16)
    diff = np.abs(img.astype(np.int16) - bg).sum(axis=2) > 6
    return round(float(diff.mean()), 4)


def save_png(img, path):
    from PIL import Image
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.fromarray(img[:, :, :3]).save(path, compress_level=3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--gpu', choices=['intel', 'nvidia', 'software'], default='intel')
    ap.add_argument('--data', default='synth_r2M_all_20s')
    ap.add_argument('--scenarios', default='S1,S2,S3,S4')
    ap.add_argument('--msaa', type=int, default=1)
    ap.add_argument('--width', type=float, default=C.WIDTH)
    ap.add_argument('--sync', choices=['pixel', 'full', 'none'], default='pixel')
    ap.add_argument('--dur', type=float, default=10)
    ap.add_argument('--durS1', type=float, default=5)
    ap.add_argument('--rep', type=int, default=1)
    ap.add_argument('--decimate', type=int, default=1)
    ap.add_argument('--chunk', type=int, default=0, help='vertices per GPU buffer (0 = as large as the device allows)')
    ap.add_argument('--tag', default=None)
    ap.add_argument('--no-lock', action='store_true', help='smoke tests only: do not take the measurement lock')
    ap.add_argument('--out', default=os.path.join(C.HERE, 'results', 'native'))
    a = ap.parse_args()
    tag = a.tag or f"{a.gpu}-msaa{a.msaa}-{a.sync}"
    R = {'tool': 'wgpu-py raw', 'params': vars(a), 'scenarios': {}, 'load': {}}
    import wgpu
    R['versions'] = {'wgpu': wgpu.__version__, 'python': sys.version.split()[0], 'numpy': np.__version__}

    t = time.perf_counter()
    d = C.load_arrow(a.data)
    if a.decimate > 1:
        d = C.decimate(d, a.decimate)
    d = C.replicate(d, a.rep)
    R['load']['read_s'] = round(time.perf_counter() - t, 3)
    t = time.perf_counter()
    rec = pack_vertices(d)
    R['load']['pack_s'] = round(time.perf_counter() - t, 3)
    nv, nf = d['n_vertices'], d['n_flights']
    R['load'].update(vertices=nv, flights=nf, segments=nv - nf, host_bytes=int(rec.nbytes))
    lock, R['lock_wait_s'] = C.acquire_lock(not a.no_lock)
    R['locked'] = lock is not None
    t_locked = time.perf_counter()
    nv_base = nvidia_used_mib() if a.gpu == 'nvidia' else None

    t = time.perf_counter()
    try:
        r = Renderer(a.gpu, a.msaa, a.width, a.chunk or None)
    except Exception as e:
        R['fatal'] = 'device: ' + str(e)[:400]
        print(R['fatal'])
        C.dump(os.path.join(a.out, tag, f"{d['name'].replace('/', '_')}.json"), R)
        return 1
    R['adapter'] = r.info
    R['all_adapters'] = r.all_adapters
    R['adapter_limits'] = r.adapter_limits
    R['software'] = r.info.get('adapter_type') == 'CPU' or 'llvmpipe' in str(r.info).lower()
    R['target'] = {'size': [C.W, C.H], 'format': 'rgba8unorm', 'msaa': a.msaa, 'device_pixel_ratio': 1}
    R['load']['device_s'] = round(time.perf_counter() - t, 3)
    print(f"adapter: {r.info.get('device')} | {r.info.get('adapter_type')} | {r.info.get('backend_type')} | {r.info.get('description')}", flush=True)
    name = d['name'].replace('/', '_')
    try:
        t = time.perf_counter()
        nch = r.upload(rec)
        r.set_state(C.COUNTRY)
        img = r.frame('full')
        R['load']['upload_first_frame_s'] = round(time.perf_counter() - t, 3)
        R['load']['gpu_buffer_bytes'] = r.gpu_bytes
        R['load']['buffers'] = nch
        R['load']['total_s'] = round(R['load']['read_s'] + R['load']['pack_s'] + R['load']['device_s'] + R['load']['upload_first_frame_s'], 3)
        R['load']['first_frame_coverage'] = coverage(img)
        del rec
        print(f"{name}: {nv} vertices in {nch} buffer(s), {r.gpu_bytes / 1e6:.0f} MB; load {R['load']}", flush=True)

        def shot(scn):
            im = r.frame('full')
            p = os.path.join(C.HERE, 'shots', 'native', tag, f'{name}__{scn}.png')
            save_png(im, p)
            return p, coverage(im)

        for scn in a.scenarios.split(','):
            if scn == 'S1':
                r.set_state(C.COUNTRY)
                res = run_timed(r, a.durS1, lambda u: r.set_state(C.COUNTRY), a.sync)
                res['what'] = 'static country view, full day, redrawn every frame'
                res['screenshot'], res['coverage'] = shot('S1')
            elif scn == 'S2':
                res = run_timed(r, a.dur, lambda u: r.set_state(C.zoom_path(u)), a.sync)
                res['what'] = 'pan and zoom, country -> Frankfurt (zoom 10.5) -> country, full day'
                r.set_state(C.zoom_path(0.5))
                res['screenshot'], res['coverage'] = shot('S2')
            elif scn == 'S3':
                res = run_timed(r, a.dur, lambda u: r.set_state(C.COUNTRY, C.s3_window(u)), a.sync)
                res['what'] = '30-minute window swept over the day by shader uniform, country view'
                r.set_state(C.COUNTRY, C.s3_window(0.5))
                res['screenshot'], res['coverage'] = shot('S3')
            elif scn == 'S4':
                res = run_timed(r, a.dur, lambda u: r.set_state(C.COUNTRY, C.s3_window(u), C.S4_ALT, C.S4_CATS), a.sync)
                res['what'] = 'S3 plus altitude band 10,000-30,000 ft and categories 1,2'
                r.set_state(C.COUNTRY, C.s3_window(0.5), C.S4_ALT, C.S4_CATS)
                res['screenshot'], res['coverage'] = shot('S4')
            elif scn == 'S2hub':
                r.set_state(C.HUB)
                res = run_timed(r, a.durS1, lambda u: r.set_state(C.HUB), a.sync)
                res['what'] = 'static hub view (Frankfurt, zoom 10.5), full day'
                res['screenshot'], res['coverage'] = shot('S2hub')
            else:
                continue
            R['scenarios'][scn] = res
            print(f"  {scn}: fps median {res.get('fps_median')} p5 {res.get('fps_p5')} | ms median {res.get('ms_median')} p95 {res.get('ms_p95')} | frames {res.get('frames')} | coverage {res.get('coverage')}", flush=True)
    except Exception as e:
        R['fatal'] = f'{type(e).__name__}: {str(e)[:600]}'
        print('FATAL', R['fatal'], flush=True)
    R['memory'] = {'rss_mb': C.rss_mb(), 'peak_rss_mb': C.peak_rss_mb()}
    if nv_base is not None:
        u = nvidia_used_mib()
        R['memory']['nvidia_used_delta_mib'] = None if u is None else u - nv_base
    R['locked_s'] = round(time.perf_counter() - t_locked, 1)
    C.release_lock(lock)
    print(f"  memory: {R['memory']}", flush=True)
    C.dump(os.path.join(a.out, tag, f'{name}.json'), R)
    return 0


if __name__ == '__main__':
    sys.exit(main())
