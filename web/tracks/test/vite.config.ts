import { defineConfig } from 'vite';

export default defineConfig({
  root: `${import.meta.dirname}/page`,
  clearScreen: false,
  cacheDir: `${import.meta.dirname}/../node_modules/.vite-test`,
  optimizeDeps: { include: ['@deck.gl/core', '@deck.gl/maplibre', '@luma.gl/core', '@luma.gl/engine'] },
});
