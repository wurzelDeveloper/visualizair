import { defineConfig } from '@playwright/test';
import tracks from '../../../tracks/test/playwright.config.ts';

const port = 47822;

/** npx playwright test --config web/sdk/test/aero/playwright.config.ts */
export default defineConfig({
  ...tracks,
  testDir: '.',
  outputDir: '../../../../test-results/aero',
  webServer: {
    command: `npx vite --config web/sdk/test/aero/vite.config.ts --host 127.0.0.1 --port ${port} --strictPort`,
    cwd: '../../../..',
    url: `http://127.0.0.1:${port}`,
  },
  use: { ...tracks.use, baseURL: `http://127.0.0.1:${port}` },
});
