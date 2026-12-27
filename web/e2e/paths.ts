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
