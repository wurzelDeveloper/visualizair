import { defineConfig } from '@playwright/test';

const port = 47820;

/** npx playwright test --config web/tracks/test/playwright.config.ts */
export default defineConfig({
  testDir: '.',
  testMatch: '*.gpu.ts',
  outputDir: '../../../test-results/tracks',
  timeout: 30_000,
  workers: 1,
  reporter: 'list',
  webServer: {
    command: `npx vite --config web/tracks/test/vite.config.ts --host 127.0.0.1 --port ${port} --strictPort`,
    cwd: '../../..',
    url: `http://127.0.0.1:${port}`,
  },
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: 'chromium',
    viewport: { width: 400, height: 300 },
    launchOptions: {
      args: ['--use-gl=angle', '--use-angle=gl-egl', '--enable-gpu', '--ignore-gpu-blocklist'],
    },
  },
});
