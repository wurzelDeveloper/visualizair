"""Shared helpers for the tangram spike harness (Playwright, headless Chromium with a real GPU)."""
import json, os, subprocess, time
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent.parent
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(HERE.parent / "browsers"))
G = ["--enable-gpu", "--ignore-gpu-blocklist", "--enable-precise-memory-info",
     "--js-flags=--expose-gc", "--disable-background-timer-throttling",
     "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"]
UNCAPPED = ["--disable-frame-rate-limit", "--disable-gpu-vsync"]
GPUS = {
    # ANGLE on the system OpenGL ES driver through EGL (what desktop Chrome on Linux uses by default is ANGLE-GL).
    "intel": (["--use-gl=angle", "--use-angle=gl-egl"],
              {"__EGL_VENDOR_LIBRARY_FILENAMES": "/usr/share/glvnd/egl_vendor.d/50_mesa.json"}),
    "nvidia": (["--use-gl=angle", "--use-angle=gl-egl"],
               {"__NV_PRIME_RENDER_OFFLOAD": "1", "__GLX_VENDOR_LIBRARY_NAME": "nvidia",
                "__EGL_VENDOR_LIBRARY_FILENAMES": "/usr/share/glvnd/egl_vendor.d/10_nvidia.json"}),
    "intel-vk": (["--use-angle=vulkan", "--enable-features=Vulkan"],
                 {"VK_ICD_FILENAMES": "/usr/share/vulkan/icd.d/intel_icd.x86_64.json",
                  "VK_DRIVER_FILES": "/usr/share/vulkan/icd.d/intel_icd.x86_64.json"}),
    "swiftshader": ([], {}),
}

RENDERER_JS = """() => {
  const c = document.createElement('canvas'); const gl = c.getContext('webgl2');
  if (!gl) return {error: 'no webgl2'};
  const e = gl.getExtension('WEBGL_debug_renderer_info');
  return {renderer: e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
          vendor: e ? gl.getParameter(e.UNMASKED_VENDOR_WEBGL) : null,
          maxVertexAttribs: gl.getParameter(gl.MAX_VERTEX_ATTRIBS), ua: navigator.userAgent};
}"""


MARK = f"--vz-tangram-spike-marker={os.getpid()}-{int(time.time()*1000)}"


def browser_pid():
    """PID of the browser process this harness launched (found by a unique marker switch)."""
    import psutil
    for pr in psutil.process_iter(["pid", "cmdline"]):
        cl = pr.info["cmdline"] or []
        if MARK in cl and not any(c.startswith("--type=") for c in cl):
            return pr.info["pid"]
    return None


def launch(p, gpu="intel", uncapped=False, extra_args=(), width=1920, height=1080, dpr=1, heap_mb=None):
    args, env = GPUS[gpu]
    extra_args = list(extra_args) + [MARK]
    e = dict(os.environ); e.update(env)
    a = list(G) + list(args) + (UNCAPPED if uncapped else []) + list(extra_args)
    if heap_mb:
        a = [x for x in a if not x.startswith("--js-flags")] + [f"--js-flags=--expose-gc --max-old-space-size={heap_mb}"]
    b = p.chromium.launch(channel="chromium", headless=True, args=a, env=e)
    ctx = b.new_context(viewport={"width": width, "height": height}, device_scale_factor=dpr)
    page = ctx.new_page()
    return b, ctx, page


def other_browsers():
    """Count foreign chrome/firefox renderer processes (other agents share this machine's GPU)."""
    out = subprocess.run(["bash", "-c", "ps -eo pid,pcpu,args | grep -E 'chrome|firefox' | grep -v -E 'grep|steam' | wc -l"],
                         capture_output=True, text=True).stdout.strip()
    return int(out or 0)


def proc_tree_rss(pid):
    """RSS in MB per chrome process type for the browser tree rooted at pid."""
    import psutil
    res = {}
    try:
        root = psutil.Process(pid)
        for pr in [root] + root.children(recursive=True):
            try:
                cmd = " ".join(pr.cmdline())
                typ = "browser"
                for t in ("renderer", "gpu-process", "utility", "zygote"):
                    if f"--type={t}" in cmd:
                        typ = t
                res[typ] = res.get(typ, 0) + pr.memory_info().rss / 1e6
            except Exception:
                pass
    except Exception:
        pass
    return {k: round(v, 1) for k, v in res.items()}


def read_marker(proc, prefixes, timeout=60):
    """Read the server's stdout until a line starts with one of `prefixes` (its log lines share stdout)."""
    import select
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([proc.stdout], [], [], 1.0)
        if not r:
            if proc.poll() is not None: return f"server exited with {proc.returncode}"
            continue
        line = proc.stdout.readline()
        if not line: return "server closed stdout"
        if line.strip().startswith(tuple(prefixes)): return line.strip()
    return f"no answer within {timeout} s"
