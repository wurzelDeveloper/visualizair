/** What the scripts that measure in a real browser have in common. */
import { readFileSync } from 'node:fs';
import { chromium } from '@playwright/test';

const DRIVERS = {
  intel: { __EGL_VENDOR_LIBRARY_FILENAMES: '/usr/share/glvnd/egl_vendor.d/50_mesa.json' },
  nvidia: {
    __NV_PRIME_RENDER_OFFLOAD: '1',
    __GLX_VENDOR_LIBRARY_NAME: 'nvidia',
    __EGL_VENDOR_LIBRARY_FILENAMES: '/usr/share/glvnd/egl_vendor.d/10_nvidia.json',
  },
};

/**
 * Headless Chromium on a real graphics card. `gpu` chooses one on a Linux computer with two of them. With
 * `free: true` it draws as fast as it can instead of waiting for a screen.
 */
export function launch({ gpu = 'intel', free = false } = {}) {
  if (!DRIVERS[gpu]) throw new Error(`--gpu is one of ${Object.keys(DRIVERS).join(', ')}`);
  return chromium.launch({
    channel: 'chromium',
    args: [
      // Windows and macOS have interfaces of their own for the graphics card, and Chromium chooses them itself.
      ...(process.platform === 'linux' ? ['--use-gl=angle', '--use-angle=gl-egl'] : []),
      ...['--enable-gpu', '--ignore-gpu-blocklist'],
      ...['--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
      ...(free ? ['--disable-frame-rate-limit', '--disable-gpu-vsync'] : []),
    ],
    env: { ...process.env, ...(process.platform === 'linux' && DRIVERS[gpu]) },
  });
}

/** Waits until other programs leave the processor alone: they share its power budget with the graphics card. */
export async function quiet() {
  if (process.platform !== 'linux') return;
  const read = () => readFileSync('/proc/stat', 'utf8').split('\n')[0].split(/\s+/).slice(1).map(Number);
  for (let attempt = 0; attempt < 60; attempt++) {
    const before = read();
    await new Promise((resolve) => setTimeout(resolve, 1000));
    const spent = read().map((value, i) => value - before[i]);
    const busy = 1 - (spent[3] + spent[4]) / spent.reduce((a, b) => a + b);
    if (busy < 0.08) return;
  }
  console.log('The computer stays busy: the results are too low.');
}

export const median = (numbers) => numbers.toSorted((a, b) => a - b)[numbers.length >> 1];
