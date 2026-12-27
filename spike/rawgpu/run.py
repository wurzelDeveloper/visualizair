#!/usr/bin/env python3
"""Drive the raw-renderer benchmark page in headless Chromium (Playwright) on a chosen GPU.
Adapted from ../bench/run_bench.py: same Chromium flags, same GPU selection, same memory sampler.

  env/bin/python run.py --gpu intel --data synth_r2M_all_20s --variants line,quad --hosts none,map

One fresh browser per (data set, variant, host). Results: results/<tag>/<name>.json,
screenshots: shots/<tag>/<name>__<scenario>.png
Every run whose timings are reported must be started under the shared lock:
  flock ../gpu.lock env/bin/python run.py ...
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', os.path.normpath(os.path.join(HERE, '..', 'browsers')))

from playwright.sync_api import sync_playwright  # noqa: E402

NV_ICD = '/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json'
IN_ICD = '/usr/share/vulkan/icd.d/intel_icd.x86_64.json'
GPU = {
    ('intel', 'gl-egl'): (['--use-gl=angle', '--use-angle=gl-egl'],
                          {'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'}),
    ('nvidia', 'gl-egl'): (['--use-gl=angle', '--use-angle=gl-egl'],
                           {'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia',
                            '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/10_nvidia.json'}),
    ('intel', 'vulkan'): (['--use-angle=vulkan', '--enable-features=Vulkan'],
                          {'VK_ICD_FILENAMES': IN_ICD, 'VK_DRIVER_FILES': IN_ICD}),
    ('nvidia', 'vulkan'): (['--use-angle=vulkan', '--enable-features=Vulkan'],
                           {'VK_ICD_FILENAMES': NV_ICD, 'VK_DRIVER_FILES': NV_ICD}),
    # WebGPU (Dawn on Vulkan). Found by webgpu_probe.py: with --enable-unsafe-webgpu --enable-features=Vulkan and
    # every Vulkan driver visible, powerPreference low-power gives the Intel adapter and high-performance the
    # NVIDIA one (the page gets pp=... from here). Exposing only the NVIDIA ICD gave no hardware adapter.
    ('intel', 'webgpu'): (['--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-gl=angle', '--use-angle=gl-egl'],
                          {'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'}),
    ('nvidia', 'webgpu'): (['--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-gl=angle', '--use-angle=gl-egl'],
                           {'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'}),
    # WebGPU on NVIDIA with the whole browser on NVIDIA (compositor through NVIDIA EGL), all Vulkan drivers visible
    ('nvidia', 'webgpu-nvgl'): (['--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-gl=angle', '--use-angle=gl-egl'],
                                {'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia',
                                 '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/10_nvidia.json'}),
    ('nvidia', 'webgpu-nvvk'): (['--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-angle=vulkan'],
                                {'ANGLE_PREFERRED_DEVICE': 'NVIDIA'}),
    ('intel', 'webgpu-vk'): (['--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-angle=vulkan'],
                             {'VK_ICD_FILENAMES': IN_ICD, 'VK_DRIVER_FILES': IN_ICD}),
    ('software', 'swiftshader'): ([], {}),
}
COMMON = ['--enable-gpu', '--ignore-gpu-blocklist', '--enable-precise-memory-info',
          '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
          '--disable-backgrounding-occluded-windows', '--js-flags=--expose-gc']
UNCAPPED = ['--disable-frame-rate-limit', '--disable-gpu-vsync']


def descendants(root_pid):
    kids = {}
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        try:
            with open(f'/proc/{d}/stat') as f:
                s = f.read()
            ppid = int(s[s.rindex(')') + 2:].split()[1])
            kids.setdefault(ppid, []).append(int(d))
        except (OSError, ValueError):
            pass
    out, todo = [], [root_pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(kids.get(p, []))
    return out


def find_browser(marker):
    for d in os.listdir('/proc'):
        if d.isdigit():
            try:
                with open(f'/proc/{d}/cmdline', 'rb') as f:
                    c = f.read()
                if marker.encode() in c and b'--type=' not in c:
                    return int(d)
            except OSError:
                pass
    return None


def proc_kind(pid):
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as f:
            c = f.read().decode(errors='replace')
    except OSError:
        return None
    m = re.search(r'--type=([a-z\-]+)', c)
    return m.group(1) if m else 'browser'


def rss_kb(pid):
    try:
        with open(f'/proc/{pid}/status') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def drm_mem_kb(pid):
    """Sum of drm-total-* over the DRM clients this process holds (i915/xe fdinfo), in KiB."""
    seen, total = set(), 0
    try:
        fds = os.listdir(f'/proc/{pid}/fdinfo')
    except OSError:
        return 0
    for fd in fds:
        try:
            with open(f'/proc/{pid}/fdinfo/{fd}') as f:
                txt = f.read()
        except OSError:
            continue
        if 'drm-client-id' not in txt:
            continue
        cid = re.search(r'drm-client-id:\s*(\d+)', txt)
        key = cid.group(1) if cid else fd
        if key in seen:
            continue
        seen.add(key)
        for m in re.finditer(r'drm-total-[\w\-]+:\s*(\d+)\s*(KiB|MiB|B)?', txt):
            v = int(m.group(1))
            total += v * 1024 if m.group(2) == 'MiB' else (v // 1024 if m.group(2) in (None, 'B') else v)
    return total


def nvidia_used_mib():
    try:
        o = subprocess.run(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'],
                           capture_output=True, text=True, timeout=5).stdout.strip()
        return int(o.splitlines()[0])
    except Exception:
        return None


class Sampler(threading.Thread):
    """Peak and last resident memory per Chromium process type, and GPU memory, sampled twice a second."""

    def __init__(self, marker, gpu, nv_base):
        super().__init__(daemon=True)
        self.marker, self.gpu, self.nv_base = marker, gpu, nv_base
        self.stop = threading.Event()
        self.peak = {'renderer_rss_mb': 0, 'gpu_process_rss_mb': 0, 'gpu_process_drm_total_mb': 0, 'nvidia_used_delta_mib': None}
        self.last = {}

    def run(self):
        root = None
        n = 0
        while not self.stop.is_set():
            if root is None:
                root = find_browser(self.marker)
            if root:
                cur = {'renderer_rss_mb': 0, 'gpu_process_rss_mb': 0, 'gpu_process_drm_total_mb': 0}
                for pid in descendants(root):
                    k = proc_kind(pid)
                    if k == 'renderer':
                        cur['renderer_rss_mb'] = max(cur['renderer_rss_mb'], rss_kb(pid) // 1024)
                    elif k == 'gpu-process':
                        cur['gpu_process_rss_mb'] = rss_kb(pid) // 1024
                        cur['gpu_process_drm_total_mb'] = drm_mem_kb(pid) // 1024
                if cur['renderer_rss_mb']:
                    self.last = cur
                for k, v in cur.items():
                    self.peak[k] = max(self.peak[k], v)
            if self.gpu == 'nvidia' and n % 2 == 0 and self.nv_base is not None:
                u = nvidia_used_mib()
                if u is not None:
                    self.peak['nvidia_used_delta_mib'] = max(self.peak['nvidia_used_delta_mib'] or 0, u - self.nv_base)
                    self.last_nv = u - self.nv_base
            n += 1
            self.stop.wait(0.5)


def run_one(pw, a, data, variant, host, extra):
    args_gpu, env_gpu = GPU[(a.gpu, a.backend)]
    marker = '--bench-marker=' + uuid.uuid4().hex
    args = COMMON + args_gpu + ([] if a.capped else UNCAPPED) + [x for x in a.flag if x] + [marker]
    env = dict(os.environ)
    env.update(env_gpu)
    q = {'data': data, 'api': a.api, 'variant': variant, 'host': host, 'scenarios': a.scenarios, 'autorun': '1', 'tag': a.tag}
    if a.api == 'webgpu':
        q['pp'] = 'high-performance' if a.gpu == 'nvidia' else 'low-power'
    q.update(extra)
    url = f'http://127.0.0.1:{a.port}/{a.page}?' + urllib.parse.urlencode(q)
    suffix = ''.join(f"_{k}{v}" for k, v in sorted(extra.items()))
    base = re.sub(r'[^A-Za-z0-9_.\-]', '_', f"{data}__{'deck10-' if a.page != 'index.html' else ''}{a.api}-{variant}__{host}{suffix}")
    shot_dir = os.path.join(HERE, 'shots', a.tag)
    res_dir = os.path.join(HERE, 'results', a.tag)
    os.makedirs(shot_dir, exist_ok=True)
    os.makedirs(res_dir, exist_ok=True)
    out = {'runner': {'gpu': a.gpu, 'backend': a.backend, 'chromium_args': args, 'env': env_gpu, 'url': url,
                      'viewport': [a.width, a.height], 'device_scale_factor': a.dpr, 'capped': a.capped}}
    nv_base = nvidia_used_mib() if a.gpu == 'nvidia' else None
    sampler = Sampler(marker, a.gpu, nv_base)
    console = []
    t0 = time.time()
    browser = None
    try:
        browser = pw.chromium.launch(channel='chromium', headless=True, args=args, env=env)
        out['runner']['browser'] = 'Chromium ' + browser.version + ' (Playwright build, new headless mode)'
        ctx = browser.new_context(viewport={'width': a.width, 'height': a.height}, device_scale_factor=a.dpr)
        page = ctx.new_page()
        crashed = {'v': False}
        page.on('crash', lambda: crashed.__setitem__('v', True))
        page.on('console', lambda m: console.append(f'{m.type}: {m.text}'[:600]) if m.type in ('error', 'warning') else None)
        page.on('pageerror', lambda e: console.append(f'pageerror: {e}'[:600]))
        shots = []

        def do_shot(name):
            p = os.path.join(shot_dir, re.sub(r'[^A-Za-z0-9_.\-]', '_', name + suffix) + '.png')
            page.screenshot(path=p, timeout=120000)
            shots.append(p)
            return True

        page.expose_function('__benchShot', do_shot)
        sampler.start()
        page.goto(url, timeout=60000)
        deadline = time.time() + a.timeout
        done = False
        while time.time() < deadline:
            if crashed['v']:
                break
            try:
                done = page.evaluate('window.__benchDone === true', )
            except Exception as e:  # page gone
                console.append('evaluate failed: ' + str(e)[:200])
                crashed['v'] = True
                break
            if done:
                break
            time.sleep(0.5)
        if done:
            out.update(page.evaluate('window.__benchResults'))
            time.sleep(1.2)  # let the sampler see the steady state after the run
        else:
            out['fatal'] = 'renderer crashed' if crashed['v'] else f'timeout after {a.timeout} s'
            try:
                out['partial'] = page.evaluate('window.__benchResults')
            except Exception:
                pass
        out['runner']['screenshots'] = shots
    except Exception as e:
        out['fatal'] = 'runner: ' + str(e)[:400]
    finally:
        sampler.stop.set()
        if sampler.is_alive():
            sampler.join(2)
        try:
            if browser:
                browser.close()
        except Exception:
            pass
    out['runner']['process_peaks'] = sampler.peak
    out['runner']['process_end'] = dict(sampler.last, nvidia_used_delta_mib=getattr(sampler, 'last_nv', None))
    out['runner']['wall_s'] = round(time.time() - t0, 1)
    out['runner']['console'] = console[:40]
    with open(os.path.join(res_dir, base + '.json'), 'w') as f:
        json.dump(out, f, indent=1)
    return out


def brief(out):
    src = out if not out.get('fatal') else out.get('partial', {})
    env = src.get('env', {})
    ld = src.get('load', {})
    s = []
    if out.get('fatal'):
        s.append('FATAL ' + out['fatal'])
    s.append(f"floor {(env.get('floor') or {}).get('work_ms_median')} ms | {env.get('renderer', '?')[:70]} | {env.get('canvasPx')} | {ld.get('vertices')} v | load {ld.get('total_ms')} ms (fetch {ld.get('fetch_ms')}, parse {ld.get('parse_ms')}, build {ld.get('build_ms')}, compile {ld.get('compile_ms')}, upload {ld.get('upload_ms')}, first {ld.get('first_draw_ms')}) | gpu {round((ld.get('gpu_buffer_bytes') or 0) / 1e6)} MB | idle {env.get('rafBaselineHz')} Hz")
    for k, v in src.get('scenarios', {}).items():
        if 'fps_median' in v:
            cov = v.get('coverage') or v.get('coverage_hub') or {}
            od = v.get('overdraw') or v.get('overdraw_hub') or {}
            s.append(f"  {k}: fps med {v['fps_median']} p5 {v['fps_p5']} | draw ms med {v['work_ms']['median']} p95 {v['work_ms']['p95']} | gpu ms {(v.get('gpu_time_ms') or {}).get('median')} | frames {v['frames']} | cover {cov.get('fraction')} | frags {od.get('fragments')}" + (f" | submitted {v.get('mean_vertices_submitted')}" if 'mean_vertices_submitted' in v else '') + (f" | catcheck {v.get('category_check')}" if 'category_check' in v else ''))
        elif 'pick_ms' in v:
            s.append(f"  {k}: pick ms med {v['pick_ms']['median']} p95 {v['pick_ms']['p95']} hit {v['hit']}/{v['picks']}")
        else:
            s.append(f'  {k}: {v}')
    if src.get('errors'):
        s.append('  errors: ' + ' | '.join(e[:300] for e in src['errors'][:4]))
    if src.get('checks'):
        s.append('  checks: ' + json.dumps(src['checks']))
    s.append('  peaks: ' + json.dumps(out['runner']['process_peaks']) + ' end: ' + json.dumps(out['runner'].get('process_end')) + f" heap {src.get('memory', {}).get('after_run', {}).get('usedJSHeapSize')}")
    if out['runner'].get('console'):
        s.append('  console: ' + ' | '.join(out['runner']['console'][:3])[:500])
    return '\n'.join(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--gpu', choices=['intel', 'nvidia', 'software'], default='intel')
    ap.add_argument('--backend', choices=['gl-egl', 'vulkan', 'webgpu', 'webgpu-nvgl', 'webgpu-nvvk', 'webgpu-vk', 'swiftshader'], default=None)
    ap.add_argument('--api', choices=['webgl2', 'webgpu'], default='webgl2')
    ap.add_argument('--data', default='synth_r2M_all_20s')
    ap.add_argument('--variants', default='line,quad')
    ap.add_argument('--hosts', default='none')
    ap.add_argument('--scenarios', default='S1,S2,S3,S4,S5')
    ap.add_argument('--dpr', type=float, default=1)
    ap.add_argument('--width', type=int, default=1920)
    ap.add_argument('--height', type=int, default=1080)
    ap.add_argument('--tag', default=None)
    ap.add_argument('--extra', default='', help='extra URL parameters, e.g. "aa=1&rep=2"')
    ap.add_argument('--flag', action='append', default=[], help='extra Chromium flag, repeatable')
    ap.add_argument('--capped', action='store_true', help='leave the 60 Hz frame limit on')
    ap.add_argument('--timeout', type=int, default=300)
    ap.add_argument('--port', type=int, default=47731)
    ap.add_argument('--page', default='index.html', help='index.html (raw renderer) or deck10.html (deck.gl 10 PathLayer)')
    a = ap.parse_args()
    if a.backend is None:
        a.backend = 'swiftshader' if a.gpu == 'software' else ('webgpu' if a.api == 'webgpu' else 'gl-egl')
    if a.tag is None:
        a.tag = f"{a.gpu}-{a.backend}-dpr{a.dpr:g}" + ('' if (a.width, a.height) == (1920, 1080) else f'-{a.width}x{a.height}')
    extra = dict(urllib.parse.parse_qsl(a.extra))
    with sync_playwright() as pw:
        for data in a.data.split(','):
            for variant in a.variants.split(','):
                for host in a.hosts.split(','):
                    print(f'=== {a.tag} | {data} | {a.api} {variant} | {host} {a.extra}', flush=True)
                    out = run_one(pw, a, data, variant, host, extra)
                    print(brief(out), flush=True)


if __name__ == '__main__':
    sys.exit(main())
