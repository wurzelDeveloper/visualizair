/**
 * The viewer alone, to try and measure it: `npx vite web/sdk/dev` with VISUALIZAIR_SERVER and VISUALIZAIR_TOKEN set.
 * `?dataset=NAME` opens a dataset. check.mjs drives this page. Not part of the product.
 */
import { Api, createViewer, type LoadProgress, readSession, sessionOf, type Viewer } from '../src/index.ts';
import { equal } from '../src/store.ts';

const container = document.getElementById('map')!;
const requests: string[] = [];
const errors: string[] = [];
let progress: LoadProgress | null = null;

/** Writes down which chunks are asked for. */
class LoggingApi extends Api {
  override chunk(...parameters: Parameters<Api['chunk']>): ReturnType<Api['chunk']> {
    requests.push(`${parameters[1]} ${parameters[2]}`);
    return super.chunk(...parameters);
  }
}

async function create(): Promise<Viewer> {
  const viewer = await createViewer(container, new LoggingApi());
  viewer.on('error', ({ message, detail }) => errors.push(`${message}: ${detail ?? ''}`));
  viewer.on('progress', (value) => (progress = value));
  return viewer;
}

const page = {
  viewer: await create(),
  create,
  requests,
  errors,
  /** For the check of saved views. */
  saved: { sessionOf, readSession, equal },
  progress: () => progress,
  /** Resolves when everything that fits the budget is on the map and drawn. */
  async loaded(): Promise<void> {
    while (progress?.fraction !== 1) await new Promise((resolve) => setTimeout(resolve, 20));
    await page.frames(5);
  },
  async frames(count: number): Promise<void> {
    for (let i = 0; i < count; i++) await new Promise((resolve) => requestAnimationFrame(resolve));
  },
};
export type DevPage = typeof page;
Object.assign(window, { page });

const dataset = new URLSearchParams(location.search).get('dataset');
if (dataset) await page.viewer.openDataset(dataset);
document.documentElement.dataset.ready = '';
