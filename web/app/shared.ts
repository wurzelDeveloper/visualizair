import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Plugin } from 'vite';

const file = (path: string) => fileURLToPath(new URL(path, import.meta.url));

/**
 * What the web module of a plugin may import, and the file in `src/shared` that passes it on. The page itself uses the
 * same copies: a layer of a plugin has to be a layer for the map too.
 */
const SHARED: Record<string, string> = {
  '@deck.gl/core': 'deck-core',
  '@deck.gl/layers': 'deck-layers',
  '@luma.gl/core': 'luma-core',
  '@luma.gl/engine': 'luma-engine',
  'apache-arrow': 'arrow',
  '@visualizair/sdk': 'sdk',
};
const NAMES = Object.values(SHARED);

/** For `build.rolldownOptions.input`, beside the page. */
export const sharedEntries = Object.fromEntries(NAMES.map((name) => [name, file(`src/shared/${name}.ts`)]));

/** Fixed names, because the import map and plugins name them. Everything else has its content in the name. */
export const entryName = ({ name }: { name: string }) =>
  NAMES.includes(name) ? 'shared/[name].js' : 'assets/[name]-[hash].js';

/** Tells the browser where the names in `SHARED` lead. The server allows this one inline script by its hash. */
export function importMap(): Plugin {
  return {
    name: 'import-map',
    transformIndexHtml: {
      order: 'post',
      handler(_html, { server }) {
        const address = (name: string) => (server ? `/src/shared/${name}.ts` : `/shared/${name}.js`);
        const imports = Object.fromEntries(Object.entries(SHARED).map(([from, to]) => [from, address(to)]));
        return [
          {
            tag: 'script',
            attrs: { type: 'importmap' },
            children: JSON.stringify({ imports }),
            injectTo: 'head-prepend',
          },
        ];
      },
    },
  };
}

/** Puts the types of the plugin interface beside the page, for authors of plugins in TypeScript. */
export function pluginTypes(files: Record<string, string>): Plugin {
  return {
    name: 'plugin-types',
    apply: 'build',
    generateBundle() {
      for (const [fileName, path] of Object.entries(files))
        this.emitFile({
          type: 'asset',
          fileName: `types/${fileName}`,
          source: readFileSync(file(path), 'utf8'),
        });
    },
  };
}
