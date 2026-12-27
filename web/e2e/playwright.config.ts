import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: '.',
  outputDir: '../../test-results',
  globalSetup: './setup.ts',
  timeout: 30_000,
  expect: { timeout: 8000 },
  // All tests of a run share the graphics card, and the page is measured by what it draws.
  workers: 1,
  reporter: 'list',
  use: {
    channel: 'chromium',
    viewport: { width: 1280, height: 720 },
    colorScheme: 'dark',
    screenshot: 'only-on-failure',
    permissions: ['clipboard-read', 'clipboard-write'],
    launchOptions: {
      // With a graphics card if there is one, otherwise the browser calculates the picture itself.
      args: ['--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'],
    },
  },
});
