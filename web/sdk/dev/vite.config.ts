import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import { importMap } from '../../app/shared.ts';

const target = process.env.VISUALIZAIR_SERVER ?? 'http://127.0.0.1:8765';
const proxy = {
  target,
  changeOrigin: true,
  ws: true,
  // The server accepts only its own page or a program that knows the token.
  headers: { origin: target, authorization: `Bearer ${process.env.VISUALIZAIR_TOKEN ?? ''}` },
};

export default defineConfig({
  root: import.meta.dirname,
  cacheDir: '../../../node_modules/.vite/sdk-dev',
  clearScreen: false,
  // Plugins find the shared modules as in the page.
  plugins: [importMap()],
  resolve: { alias: { '/src/shared': fileURLToPath(new URL('../../app/src/shared', import.meta.url)) } },
  // Found now and not while the page runs, which would load it a second time.
  optimizeDeps: {
    include: [
      ...['@deck.gl/core', '@deck.gl/layers', '@deck.gl/maplibre'],
      ...['@luma.gl/core', '@luma.gl/engine', 'apache-arrow'],
    ],
  },
  server: { host: '127.0.0.1', port: 5181, strictPort: true, proxy: { '/api': proxy, '/basemap': proxy } },
});
