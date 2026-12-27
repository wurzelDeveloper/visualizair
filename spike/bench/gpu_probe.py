"""Probe which Chromium flag/env combinations give hardware WebGL2 in headless mode."""
import json, os, sys, time
from playwright.sync_api import sync_playwright

JS = """() => {
  const c = document.createElement('canvas'); const gl = c.getContext('webgl2');
  if (!gl) return {error: 'no webgl2'};
  const e = gl.getExtension('WEBGL_debug_renderer_info');
  return {renderer: e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
          vendor: e ? gl.getParameter(e.UNMASKED_VENDOR_WEBGL) : null,
          maxAttribs: gl.getParameter(gl.MAX_VERTEX_ATTRIBS), ua: navigator.userAgent};
}"""
COMBOS = {
  'default': ([], {}),
  'angle-vulkan': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-angle=vulkan', '--enable-features=Vulkan'], {}),
  'angle-gl-egl': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-gl=angle', '--use-angle=gl-egl'], {}),
  'angle-gl': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-gl=angle', '--use-angle=gl'], {}),
  'angle-gles-egl': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-gl=angle', '--use-angle=gles-egl'], {}),
  'nv-vulkan-icd': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-angle=vulkan', '--enable-features=Vulkan'],
                    {'VK_ICD_FILENAMES': '/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json', 'VK_DRIVER_FILES': '/usr/share/vulkan/icd.d/nvidia_icd.x86_64.json'}),
  'intel-vulkan-icd': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-angle=vulkan', '--enable-features=Vulkan'],
                    {'VK_ICD_FILENAMES': '/usr/share/vulkan/icd.d/intel_icd.x86_64.json', 'VK_DRIVER_FILES': '/usr/share/vulkan/icd.d/intel_icd.x86_64.json'}),
  'nv-egl': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-gl=angle', '--use-angle=gl-egl'],
             {'__NV_PRIME_RENDER_OFFLOAD': '1', '__GLX_VENDOR_LIBRARY_NAME': 'nvidia', '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/10_nvidia.json'}),
  'mesa-egl': (['--enable-gpu', '--ignore-gpu-blocklist', '--use-gl=angle', '--use-angle=gl-egl'],
             {'__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json'}),
}
which = sys.argv[1:] or list(COMBOS)
with sync_playwright() as p:
    for name in which:
        args, env = COMBOS[name]
        e = dict(os.environ); e.update(env)
        for ch in (['chromium'] if '--shell' not in sys.argv else [None]):
            try:
                b = p.chromium.launch(channel=ch, headless=True, args=args, env=e)
                pg = b.new_page()
                pg.goto('about:blank')
                r = pg.evaluate(JS)
                print(name, '|', b.version, '|', json.dumps(r), flush=True)
                b.close()
            except Exception as ex:
                print(name, 'FAILED', str(ex)[:300], flush=True)
