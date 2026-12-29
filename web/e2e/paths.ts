import { rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

export const REPOSITORY = join(import.meta.dirname, '../..');
/** The recordings of the test run; made again for every run. */
export const WORK = join(tmpdir(), 'visualizair-e2e-data');

const scripts = join(
  REPOSITORY,
  'packages/visualizair-server/.venv',
  process.platform === 'win32' ? 'Scripts' : 'bin',
);
export const PYTHON = join(scripts, 'python');
export const VISUALIZAIR = join(scripts, 'visualizair');

/**
 * Windows deletes nothing that is in use, and the last processes of a server end a moment after it. The waiting is done
 * here, because some versions of Node hardly wait between the retries of `rmSync`.
 */
export function remove(folder: string): void {
  const end = Date.now() + 10_000;
  for (;;) {
    try {
      return rmSync(folder, { recursive: true, force: true });
    } catch (error) {
      const code = (error as NodeJS.ErrnoException).code ?? '';
      if (!['EBUSY', 'EPERM', 'EACCES', 'ENOTEMPTY'].includes(code) || Date.now() > end) throw error;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 200);
    }
  }
}
