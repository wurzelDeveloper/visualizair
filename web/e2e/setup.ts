import { execFileSync } from 'node:child_process';
import { rmSync } from 'node:fs';
import { join } from 'node:path';
import { build } from 'vite';
import { PYTHON, REPOSITORY, WORK } from './paths';

/** Builds the page as it is delivered and imports the recordings with the real engine. */
export default async function setup(): Promise<void> {
  rmSync(WORK, { recursive: true, force: true });
  execFileSync(PYTHON, [join(import.meta.dirname, 'make_dataset.py'), WORK], { stdio: 'inherit' });
  await build({ configFile: join(REPOSITORY, 'web/app/vite.config.ts'), logLevel: 'warn' });
}
