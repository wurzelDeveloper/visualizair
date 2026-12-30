import { type ChildProcess, spawn } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test as base, expect, type Page, type Request } from '@playwright/test';
import type { Camera } from '@visualizair/sdk';
import { cameraFor } from '../sdk/src/state';
import { remove, VISUALIZAIR, WORK } from './paths';

export interface Server {
  /** With the token, as the terminal shows it. */
  address: string;
  origin: string;
  style: string;
  /** Its folder for plugins. */
  plugins: string;
  /** The folder of the user, in which everything is that this server keeps. */
  settings: string;
}

interface Place {
  /** Of a server that has ended: this one goes on with what that has kept. It stays when this one ends. */
  settings?: string;
  /** Where the command is given. */
  cwd?: string;
}

/** As if nobody had used the program before. The server reads what was open last anew for each page. */
export const forgetLast = ({ settings }: Server): void => remove(join(settings, 'visualizair', 'last'));

/**
 * For the next test: when a page closes, it keeps its view, and on a slow computer that arrives after `forgetLast`. Ends
 * that, and waits for what is on its way.
 */
export async function keepsNothing(page: Page, work: () => Promise<void>): Promise<void> {
  const saves = new Set<Request>();
  const isSave = (request: Request) => request.method() === 'PUT' && request.url().endsWith('/api/last');
  page.on('request', (request) => isSave(request) && saves.add(request));
  page.on('requestfinished', (request) => saves.delete(request));
  page.on('requestfailed', (request) => saves.delete(request));
  await work();
  if (page.isClosed()) return;
  await page.evaluate(() => {
    const send = window.fetch;
    window.fetch = (to, init) =>
      String(to).endsWith('/api/last') && init?.method === 'PUT'
        ? new Promise(() => undefined)
        : send(to, init);
  });
  await expect.poll(() => saves.size).toBe(0);
}

/** The real server on a free port, with its own style file and an empty folder for saved views. */
export async function startServer(
  folders: string[],
  options: string[] = [],
  environment: Record<string, string> = {},
  { settings: kept, cwd }: Place = {},
): Promise<Server & { stop(signal?: NodeJS.Signals): Promise<void> }> {
  const settings = kept ?? mkdtempSync(join(tmpdir(), 'visualizair-e2e-'));
  const style = join(settings, 'style.toml');
  writeFileSync(style, 'version = 1\n');
  // The folder that the server uses by itself.
  const plugins = join(settings, 'visualizair', 'plugins');
  mkdirSync(plugins, { recursive: true });
  // Without --port the server looks for a free one itself, starting at its usual port.
  const child = spawn(VISUALIZAIR, ['serve', ...folders, '--no-open', '--style', style, ...options], {
    cwd,
    env: {
      ...process.env,
      XDG_DATA_HOME: settings,
      XDG_CONFIG_HOME: settings,
      XDG_CACHE_HOME: settings,
      LOCALAPPDATA: settings,
      ...environment,
    },
  });
  const address = await printedAddress(child);
  const stop = async (signal?: NodeJS.Signals) => {
    const ended = new Promise((resolve) => child.once('exit', resolve));
    child.kill(signal);
    await ended;
    if (!kept) remove(settings);
  };
  return { address, origin: new URL(address).origin, style, plugins, settings, stop };
}

function printedAddress(child: ChildProcess): Promise<string> {
  return new Promise((resolve, reject) => {
    let output = '';
    const read = (data: Buffer) => {
      output += data.toString();
      const address = /http:\S+token=\S+/.exec(output);
      if (address) resolve(address[0]);
    };
    child.stdout!.on('data', read);
    child.stderr!.on('data', read);
    child.on('exit', (code, signal) =>
      reject(new Error(`The server ended with ${code ?? signal}:\n${output}`)),
    );
  });
}

/** The box of the recording "day", see make_dataset.py. */
const BOX: [number, number, number, number] = [8, 49.2, 12, 52.985];

export class ViewerPage {
  /** Where the map looks, if that is not the whole recording. */
  private camera: Pick<Camera, 'longitude' | 'latitude' | 'zoom'> | null = null;

  constructor(readonly page: Page) {}

  async loaded(): Promise<void> {
    await expect(this.page.locator('.load-status')).toContainText('points, every position');
  }

  /** The map has moved by itself, for example to a file that was added. Waits for its end, for `at` and all that use it. */
  async moved(): Promise<void> {
    // The page keeps its view twice a second.
    const kept = () => this.page.evaluate(() => sessionStorage.getItem('visualizair.view'));
    await expect(async () => {
      const before = await kept();
      await this.page.waitForTimeout(700);
      expect(await kept()).toBe(before);
      this.camera = JSON.parse(before!).camera;
    }).toPass();
  }

  /** Where a place is on the screen while the map looks from above. */
  async at(longitude: number, latitude: number): Promise<{ x: number; y: number }> {
    const map = (await this.page.locator('.map').boundingBox())!;
    const camera = this.camera ?? cameraFor(BOX, map.width, map.height);
    const pixels = (512 * 2 ** camera.zoom) / 360;
    const north = (degrees: number) =>
      (Math.log(Math.tan(Math.PI / 4 + (degrees * Math.PI) / 360)) * 180) / Math.PI;
    return {
      x: map.x + map.width / 2 + (longitude - camera.longitude) * pixels,
      y: map.y + map.height / 2 - (north(latitude) - north(camera.latitude)) * pixels,
    };
  }

  /** The name that the map shows for the flight at a place, or null if none is drawn there. */
  async flightAt(longitude: number, latitude: number): Promise<string | null> {
    const { x, y } = await this.at(longitude, latitude);
    // From outside: the map only looks again when the pointer moves.
    await this.page.mouse.move(x + 30, y + 30);
    await this.page.mouse.move(x, y);
    const label = this.page.locator('.hover-label strong');
    // On a busy computer the answer takes longer. Afterwards a label of the place before has time to go.
    await label.waitFor({ timeout: 1500 }).catch(() => undefined);
    await this.page.waitForTimeout(200);
    // In one question: it may go between two.
    return (await label.allTextContents())[0] ?? null;
  }

  async click(longitude: number, latitude: number, modifier?: 'ControlOrMeta'): Promise<void> {
    const { x, y } = await this.at(longitude, latitude);
    if (modifier) await this.page.keyboard.down(modifier);
    await this.page.mouse.click(x, y);
    if (modifier) await this.page.keyboard.up(modifier);
  }

  count = () => this.page.locator('.flight-count p');
  /** For a click or a drag on the timeline: a share of its width, and the height that is not covered by handles. */
  async timeline(share: number): Promise<{ x: number; y: number }> {
    const plot = (await this.page.locator('.timeline-plot').boundingBox())!;
    return { x: plot.x + share * plot.width, y: plot.y + 20 };
  }

  tab = (name: 'Filters' | 'Flights' | 'Labels' | 'Airspace' | 'Analyses') =>
    this.page.getByRole('tab', { name }).click();
  /** Opens the form of an analysis from the list. */
  async form(title: string): Promise<void> {
    await this.tab('Analyses');
    // From the form of another one.
    const back = this.page.getByRole('button', { name: 'Back', exact: true });
    if (await back.isVisible()) await back.click();
    const another = this.page.getByRole('button', { name: 'Another analysis' });
    if (await another.isVisible()) await another.click();
    await this.page.getByRole('button', { name: new RegExp(`^${title}`) }).click();
  }
  run = () => this.page.getByRole('button', { name: 'Run', exact: true }).click();
  /** What the page shows of an analysis. */
  result = (title: string) => this.page.locator('.result-card').filter({ hasText: title });

  details = () => this.page.getByRole('complementary', { name: 'Selected flight' });
  row = (callsign: string) => this.page.getByRole('row').filter({ hasText: callsign });
}

interface Fixtures {
  /** The recording "day", open and loaded. */
  viewer: ViewerPage;
  /** Errors of the browser in this test. They fail it, unless the test empties the list. */
  problems: string[];
}

export const test = base.extend<Fixtures, { server: Server }>({
  server: [
    async ({}, use) => {
      const server = await startServer([join(WORK, 'datasets')]);
      await use(server);
      await server.stop();
    },
    { scope: 'worker' },
  ],
  problems: async ({ page, browserName }, use) => {
    const problems: string[] = [];
    page.on('pageerror', (error) => problems.push(String(error)));
    page.on('console', (message) => {
      // Firefox also reports what a library only tries: whether it may turn text into a program. It may not.
      if (/blocked a JavaScript eval/.test(message.text())) return;
      // For every picture Playwright adds a style of its own, and WebKit refuses it as the page demands.
      if (browserName === 'webkit' && /^Refused to apply a stylesheet/.test(message.text())) return;
      if (message.type() === 'error') problems.push(message.text());
    });
    await use(problems);
    expect(problems).toEqual([]);
  },
  viewer: async ({ page, server, problems }, use) => {
    void problems;
    writeFileSync(server.style, 'version = 1\n');
    forgetLast(server);
    await page.goto(server.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    await keepsNothing(page, () => use(viewer));
  },
});

/** Safari on a Mac passes over buttons and boxes, unless Option is held, too. */
export const tabKey = (page: Page): string =>
  process.platform === 'darwin' && page.context().browser()?.browserType().name() === 'webkit'
    ? 'Alt+Tab'
    : 'Tab';

/** Puts a plugin of the tests into the folder of a server, and gives its place. */
export function addPlugin(server: Server, name = 'lab'): string {
  const folder = join(server.plugins, name);
  cpSync(join(import.meta.dirname, 'plugins', name), folder, { recursive: true });
  return folder;
}

export { expect };
