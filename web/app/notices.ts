import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import type { Plugin } from 'vite';

/** These come as finished bundles, so what they contain cannot be seen in the list of modules. */
const BUNDLES = ['maplibre-gl'];
const LICENCE_FILE = /^(licen[cs]e|copying|notice)/i;

interface Package {
  name: string;
  version: string;
  license?: string;
  author?: string | { name?: string };
  dependencies?: Record<string, string>;
}

/**
 * Writes THIRD-PARTY-NOTICES.txt beside the page: the licences of everything that is delivered with it. Almost all of
 * them ask for that. Made from what the build really contains, so it cannot be out of date.
 */
export function thirdPartyNotices(others: { title: string; file: string }[]): Plugin {
  return {
    name: 'third-party-notices',
    apply: 'build',
    generateBundle(_options, bundle) {
      const folders = new Set<string>();
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== 'chunk') continue;
        for (const id of Object.keys(chunk.modules)) {
          const folder = packageFolder(id);
          if (folder) folders.add(folder);
        }
      }
      for (const folder of [...folders]) {
        if (BUNDLES.includes(read(folder).name)) addDependencies(folder, folders);
      }
      const sections = [...folders]
        .map((folder) => ({ folder, info: read(folder) }))
        .sort((a, b) => a.info.name.localeCompare(b.info.name))
        .map(({ folder, info }) => section(`${info.name} ${info.version}`, licenceOf(folder, info)));
      const extra = others.map(({ title, file }) => section(title, readFileSync(file, 'utf8')));
      this.emitFile({
        type: 'asset',
        fileName: 'THIRD-PARTY-NOTICES.txt',
        source: `The page of visualizAIR contains the following programs, fonts and map data of others.\n\n${[
          ...sections,
          ...extra,
        ].join('\n')}`,
      });
    },
  };
}

/** The folder of the npm package that a module belongs to, or null for a module of this project. */
function packageFolder(id: string): string | null {
  const file = id.replace(/^\0/, '').split('?')[0]!;
  const at = file.lastIndexOf('/node_modules/');
  if (at < 0) return null;
  const [first = '', second = ''] = file.slice(at + '/node_modules/'.length).split('/');
  const folder = join(file.slice(0, at), 'node_modules', first.startsWith('@') ? join(first, second) : first);
  return existsSync(join(folder, 'package.json')) ? folder : null;
}

const read = (folder: string): Package =>
  JSON.parse(readFileSync(join(folder, 'package.json'), 'utf8')) as Package;

function addDependencies(folder: string, folders: Set<string>): void {
  for (const name of Object.keys(read(folder).dependencies ?? {})) {
    if (name.startsWith('@types/')) continue; // no program
    const found = findPackage(name, folder);
    if (!found || folders.has(found)) continue;
    folders.add(found);
    addDependencies(found, folders);
  }
}

/** Where Node would find a package, without asking for a file that the package may not offer. */
function findPackage(name: string, from: string): string | null {
  const places = createRequire(join(from, 'package.json')).resolve.paths(name) ?? [];
  return (
    places.map((place) => join(place, name)).find((place) => existsSync(join(place, 'package.json'))) ?? null
  );
}

function licenceOf(folder: string, { name, license, author }: Package): string {
  const files = readdirSync(folder, { withFileTypes: true })
    .filter((entry) => entry.isFile() && LICENCE_FILE.test(entry.name))
    .map((entry) => entry.name);
  if (files.length > 0) return files.map((file) => readFileSync(join(folder, file), 'utf8')).join('\n');
  const holder = typeof author === 'string' ? author : author?.name;
  const summary = `${license ?? 'Licence not stated'}. ${holder ? `By ${holder}. ` : ''}https://www.npmjs.com/package/${name}`;
  return license === 'MIT' ? `${summary}\n\n${MIT}` : summary;
}

/** For packages that name the licence but forgot its text. */
const MIT = `Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.`;

const section = (title: string, text: string) =>
  `${'='.repeat(100)}\n${title}\n${'='.repeat(100)}\n\n${text.trim()}\n`;
