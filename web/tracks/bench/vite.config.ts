import { createReadStream, existsSync } from 'node:fs';
import { join, normalize } from 'node:path';
import { defineConfig, type Connect } from 'vite';

/** Serves the files of a folder below a path. */
function folder(root: string): Connect.NextHandleFunction {
  return (request, response, next) => {
    const file = join(root, normalize(decodeURIComponent(request.url!.split('?')[0]!)));
    if (!existsSync(file)) return next();
    if (file.endsWith('.gz')) response.setHeader('Content-Encoding', 'gzip');
    createReadStream(file).pipe(response);
  };
}

/** The map that the server package brings along. */
const BASEMAP = join(
  import.meta.dirname,
  '../../../packages/visualizair-server/src/visualizair_server/basemap',
);

export default defineConfig({
  root: import.meta.dirname,
  clearScreen: false,
  optimizeDeps: { include: ['@deck.gl/core', '@deck.gl/maplibre', '@luma.gl/core', '@luma.gl/engine'] },
  plugins: [
    {
      name: 'bench-data',
      configureServer(server) {
        server.middlewares.use('/data', folder(process.env.TRACKS_DATA!));
        server.middlewares.use('/basemap', folder(BASEMAP));
      },
    },
  ],
});
