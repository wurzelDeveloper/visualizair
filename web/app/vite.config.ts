import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { thirdPartyNotices } from './notices.ts';
import { entryName, importMap, pluginTypes, sharedEntries } from './shared.ts';

const server = '../../packages/visualizair-server/src/visualizair_server/';
const folder = (path: string) => fileURLToPath(new URL(path, import.meta.url));

// `npm run dev` shows the data of a running server: start `visualizair serve --no-open` and pass on what it prints in the
// variables VISUALIZAIR_SERVER, such as http://127.0.0.1:8765, and VISUALIZAIR_TOKEN. web/README.md has the commands.
const target = process.env.VISUALIZAIR_SERVER ?? 'http://127.0.0.1:8765';
const token = process.env.VISUALIZAIR_TOKEN;
const proxy = {
  target,
  changeOrigin: true,
  ws: true,
  // The server refuses requests from other origins, and here the page comes from Vite.
  headers: { Origin: target, ...(token && { Authorization: `Bearer ${token}` }) },
};

export default defineConfig({
  root: folder('.'),
  plugins: [
    react(),
    importMap(),
    pluginTypes({
      'types.ts': '../sdk/src/types.ts',
      'plugin/types.ts': '../sdk/src/plugin/types.ts',
      'aero/types.ts': '../sdk/src/aero/types.ts',
    }),
    thirdPartyNotices([
      { title: 'Background map and its font', file: folder(`${server}basemap/LICENCES.md`) },
      { title: 'Noto Sans', file: folder(`${server}basemap/glyphs/OFL.txt`) },
    ]),
  ],
  server: {
    host: '127.0.0.1',
    fs: { allow: [folder('../..')] },
    proxy: { '/api': proxy, '/basemap': proxy },
  },
  build: {
    outDir: folder(`${server}static`),
    emptyOutDir: true,
    target: 'es2023',
    // The security rules of the server allow files, not data in addresses.
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 3000,
    rolldownOptions: {
      input: { index: folder('./index.html'), ...sharedEntries },
      // Whatever a plugin imports from a shared module has to be there under its own name.
      preserveEntrySignatures: 'strict',
      output: { entryFileNames: entryName },
    },
  },
});
