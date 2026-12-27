"""Does headless Chromium expose WebGPU on the Intel and on the NVIDIA GPU? Tries documented flag combinations."""
import json, os, sys
os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'browsers')))
from playwright.sync_api import sync_playwright
JS = """async () => {
  const out = {secure: window.isSecureContext, hasGpu: !!navigator.gpu};
  const c = document.createElement('canvas'); const gl = c.getContext('webgl2');
  if (gl) { const e = gl.getExtension('WEBGL_debug_renderer_info'); out.webgl = e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER); }
  if (!navigator.gpu) return out;
  out.preferredFormat = navigator.gpu.getPreferredCanvasFormat();
  out.adapters = {};
  for (const pp of ['high-performance', 'low-power', 'fallback']) {
    try {
      const a = await navigator.gpu.requestAdapter(pp === 'fallback' ? {forceFallbackAdapter: true} : {powerPreference: pp});
      if (!a) { out.adapters[pp] = null; continue; }
      const i = a.info || {};
      out.adapters[pp] = {vendor: i.vendor, architecture: i.architecture, device: i.device, description: i.description, isFallbackAdapter: i.isFallbackAdapter,
        maxBufferSize: a.limits.maxBufferSize, maxTextureDimension2D: a.limits.maxTextureDimension2D, nFeatures: a.features.size};
      if (pp === 'high-performance') { try { const d = await a.requestDevice(); out.device = 'ok'; d.destroy(); } catch (e) { out.device = String(e); } }
    } catch (e) { out.adapters[pp] = 'error: ' + e; }
  }
  return out;
}"""
G = ['--enable-gpu', '--ignore-gpu-blocklist']
NV_ICD = '/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json'
IN_ICD = '/usr/share/vulkan/icd.d/intel_icd.x86_64.json'
NV_EGL = {'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia', '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/10_nvidia.json'}
IN_EGL = {'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'}
W = ['--enable-unsafe-webgpu']
COMBOS = {
  'no-flags': ([], {}),
  'gpu-flags-only': (G, {}),
  'unsafe-webgpu': (G + W, {}),
  'unsafe-webgpu+features-Vulkan': (G + W + ['--enable-features=Vulkan'], {}),
  'intel: unsafe-webgpu, angle gl-egl (mesa)': (G + W + ['--use-gl=angle', '--use-angle=gl-egl'], IN_EGL),
  'intel: unsafe-webgpu, angle gl-egl, Vulkan feature, intel ICD': (G + W + ['--use-gl=angle', '--use-angle=gl-egl', '--enable-features=Vulkan'], dict(IN_EGL, VK_ICD_FILENAMES=IN_ICD, VK_DRIVER_FILES=IN_ICD)),
  'intel: unsafe-webgpu, angle vulkan, intel ICD': (G + W + ['--use-angle=vulkan', '--enable-features=Vulkan'], {'VK_ICD_FILENAMES': IN_ICD, 'VK_DRIVER_FILES': IN_ICD}),
  'intel: angle vulkan, intel ICD, no unsafe flag': (G + ['--use-angle=vulkan', '--enable-features=Vulkan'], {'VK_ICD_FILENAMES': IN_ICD, 'VK_DRIVER_FILES': IN_ICD}),
  'nvidia: unsafe-webgpu, angle gl-egl (nvidia)': (G + W + ['--use-gl=angle', '--use-angle=gl-egl'], NV_EGL),
  'nvidia: unsafe-webgpu, angle gl-egl, Vulkan feature, nvidia ICD': (G + W + ['--use-gl=angle', '--use-angle=gl-egl', '--enable-features=Vulkan'], dict(NV_EGL, VK_ICD_FILENAMES=NV_ICD, VK_DRIVER_FILES=NV_ICD)),
  'nvidia: unsafe-webgpu, angle vulkan, nvidia ICD': (G + W + ['--use-angle=vulkan', '--enable-features=Vulkan'], {'VK_ICD_FILENAMES': NV_ICD, 'VK_DRIVER_FILES': NV_ICD}),
  'nvidia: angle vulkan, nvidia ICD, no unsafe flag': (G + ['--use-angle=vulkan', '--enable-features=Vulkan'], {'VK_ICD_FILENAMES': NV_ICD, 'VK_DRIVER_FILES': NV_ICD}),
  'both ICDs: unsafe-webgpu, angle vulkan': (G + W + ['--use-angle=vulkan', '--enable-features=Vulkan'], {}),
}
port = 47731
res = {}
with sync_playwright() as p:
    for name in (sys.argv[1:] or list(COMBOS)):
        args, env = COMBOS[name]
        e = dict(os.environ); e.update(env)
        try:
            b = p.chromium.launch(channel='chromium', headless=True, args=args, env=e)
            pg = b.new_page(); pg.goto(f'http://127.0.0.1:{port}/probe.html')
            r = pg.evaluate(JS)
            res[name] = {'browser': b.version, 'args': args, 'env': env, 'result': r}
            print(name, '|', b.version, '|', json.dumps(r), flush=True)
            b.close()
        except Exception as ex:
            res[name] = {'args': args, 'env': env, 'error': str(ex)[:300]}
            print(name, 'FAILED', str(ex)[:300], flush=True)
json.dump(res, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results', 'webgpu_probe.json'), 'w'), indent=1)
