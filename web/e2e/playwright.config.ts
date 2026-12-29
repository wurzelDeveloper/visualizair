import { defineConfig } from '@playwright/test';

/** `E2E_BROWSER=webkit npm run test:e2e` runs the tests in the engine of Safari, `firefox` in Firefox. */
const browser = (process.env.E2E_BROWSER ?? 'chromium') as 'chromium' | 'firefox' | 'webkit';
const chromium = browser === 'chromium';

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
    browserName: browser,
    channel: chromium ? 'chromium' : undefined,
    viewport: { width: 1280, height: 720 },
    colorScheme: 'dark',
    screenshot: 'only-on-failure',
    // Only Chromium knows these names and options.
    permissions: chromium ? ['clipboard-read', 'clipboard-write'] : [],
    launchOptions: {
      // With a graphics card if there is one, otherwise the browser calculates the picture itself.
      args: chromium ? ['--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'] : [],
      // Firefox would refuse that. On Linux it also needs a screen for it, also if nothing is shown: `xvfb-run`.
      firefoxUserPrefs: { 'webgl.force-enabled': true },
    },
  },
});
