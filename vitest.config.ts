import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: { include: ['web/**/*.test.{ts,tsx}'], exclude: ['web/e2e/**', '**/node_modules/**'] },
});
