import { execFileSync } from 'node:child_process';
import {
  cpSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  renameSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Browser, Page } from '@playwright/test';
import { Downloads, FILES } from './downloads';
import { expect, startServer, test as base, ViewerPage } from './fixtures';
import { PYTHON, remove, WORK } from './paths';

type Running = Awaited<ReturnType<typeof startServer>>;
interface Start {
  folders?: string[];
  options?: string[];
  environment?: Record<string, string>;
  cwd?: string;
}

/** What a browser says about the connection for events, in the words of each of them. */
const EVENTS = /\bws:\/\/\S+\/api\/events\b/;

/** And about points and views that were on their way when the server ended. The next one may refuse them, too. */
const GONE = /^Failed to load resource: (net::ERR_|Could not connect|The network connection|.* 409\b)/;

/** One user with several starts of the program. Each start has its own server, and a browser that knows nothing. */
class Home {
  readonly settings = mkdtempSync(join(tmpdir(), 'visualizair-home-'));
  readonly last = join(this.settings, 'visualizair', 'last');
  private server: Running | null = null;
  private page: Page | null = null;
  /** The open page has lost its server once. */
  private isReplaced = false;

  constructor(
    private readonly browser: Browser,
    private readonly problems: string[],
  ) {}

  /** Ends what ran before, and opens the page. */
  async start(start: Start, prepare?: (page: Page) => Promise<unknown>): Promise<ViewerPage> {
    await this.stop();
    this.isReplaced = false;
    await this.serve(start);
    const context = await this.browser.newContext();
    this.page = await context.newPage();
    this.page.on('pageerror', (error) => this.problems.push(String(error)));
    this.page.on('console', (message) => {
      // While the page waits for its next server, the browser reports each try to reach the events again. On Windows a
      // refusal takes seconds, so that the report may come when the server has long been there.
      if (this.isReplaced && (EVENTS.test(message.text()) || GONE.test(message.text()))) return;
      if (message.type() === 'error') this.problems.push(message.text());
    });
    await prepare?.(this.page);
    await this.page.goto(this.address);
    return new ViewerPage(this.page);
  }

  /** Another server for the page that is open. */
  async replace(start: Start): Promise<void> {
    this.isReplaced = true;
    await this.server?.stop();
    await this.serve(start);
  }

  private async serve({ folders = [], options = [], environment = {}, cwd }: Start): Promise<void> {
    const { settings } = this;
    this.server = await startServer(folders, options, environment, { settings, cwd: cwd ?? settings });
  }

  get address(): string {
    return this.server!.address;
  }

  async stop(): Promise<void> {
    await this.page?.context().close();
    await this.server?.stop();
    [this.page, this.server] = [null, null];
  }

  /** What is kept of the place that is open, as soon as it has this text. */
  async kept(text: string | RegExp): Promise<void> {
    const all = () =>
      existsSync(this.last)
        ? readdirSync(this.last)
            .filter((name) => name.endsWith('.json'))
            .map((name) => readFileSync(join(this.last, name), 'utf8'))
            .join('\n')
        : '';
    await expect.poll(all).toMatch(text);
  }
}

const test = base.extend<{ home: Home; downloads: Downloads }>({
  home: async ({ browser, problems }, use) => {
    const home = new Home(browser, problems);
    await use(home);
    await home.stop();
    remove(home.settings);
  },
  downloads: async ({}, use) => {
    const downloads = await Downloads.start();
    await use(downloads);
    downloads.stop();
  },
});

/** Most of these start the program two or three times. */
test.setTimeout(90_000);

const DATASETS = join(WORK, 'datasets');
const NOTE = 'Continued with the filters of last time.';
const search = (page: Page) => page.getByRole('searchbox', { name: 'Search flights' });
const end = (page: Page) => page.getByRole('textbox', { name: 'End of the time window' });
const menu = (page: Page) => page.locator('.topbar button.dataset');
const alone = (page: Page) => page.getByRole('button', { name: /^Airspace only No flights/ });
const set = (page: Page, title: string) => page.locator('.aero-set').filter({ hasText: title });
/** The page keeps its view when it is left. Closing the whole browser at that moment would take the request with it. */
async function leave(page: Page): Promise<void> {
  await page.goto('about:blank');
  await page.waitForTimeout(500);
}

async function filter(viewer: ViewerPage): Promise<void> {
  const { page } = viewer;
  await search(page).fill('tst');
  await end(page).fill('13:00');
  await end(page).press('Enter');
}

test('goes on after a restart with recording, filter, time and map, in another browser', async ({ home }) => {
  let viewer = await home.start({ folders: [DATASETS] });
  await viewer.loaded();
  // Not the first by name: that would be open anyway.
  await menu(viewer.page).click();
  await viewer.page.getByRole('button', { name: /^evening/ }).click();
  await expect(viewer.count()).toHaveText('3 flights on the map');
  await menu(viewer.page).click();
  await viewer.page.getByRole('button', { name: /^landings/ }).click();
  await expect(viewer.count()).toHaveText('9 flights on the map');
  const whole = await end(viewer.page).inputValue();
  await search(viewer.page).fill('a*');
  await viewer.page.getByRole('button', { name: '3D', exact: true }).click();
  await viewer.page.getByRole('button', { name: 'Dark or light' }).click();
  await viewer.page.getByRole('button', { name: 'Light', exact: true }).click();
  await viewer.page.getByRole('button', { name: 'Hour', exact: true }).click();
  const hour = await end(viewer.page).inputValue();
  expect(hour).not.toBe(whole);
  const map = (await viewer.page.locator('.map').boundingBox())!;
  await viewer.page.mouse.move(map.x + 300, map.y + 200);
  await viewer.page.mouse.wheel(0, -600);
  await viewer.moved();
  const camera = (page: Page) =>
    page.evaluate(() => JSON.parse(sessionStorage.getItem('visualizair.view')!).camera);
  const before = await camera(viewer.page);
  await leave(viewer.page);

  viewer = await home.start({ folders: [DATASETS] });
  await expect(viewer.page.getByText(NOTE)).toBeVisible();
  await expect(viewer.page).toHaveURL(/#landings$/);
  await expect(search(viewer.page)).toHaveValue('a*');
  await expect(end(viewer.page)).toHaveValue(hour);
  await expect(viewer.page.getByRole('button', { name: '3D', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
  await expect(viewer.page.locator('html')).toHaveAttribute('data-mode', 'light');
  await viewer.moved();
  const after = await camera(viewer.page);
  for (const key of ['longitude', 'latitude', 'zoom', 'pitch'])
    expect(after[key]).toBeCloseTo(before[key], 5);

  // The way out: everything of the recording again, and what is set for all of them stays.
  await viewer.page.getByRole('button', { name: 'Start fresh' }).click();
  await expect(viewer.page.getByText(NOTE)).toHaveCount(0);
  await expect(search(viewer.page)).toHaveValue('');
  await expect(end(viewer.page)).toHaveValue(whole);
  await expect(viewer.page.locator('html')).toHaveAttribute('data-mode', 'light');
  await leave(viewer.page);
  viewer = await home.start({ folders: [DATASETS] });
  await viewer.loaded();
  await expect(viewer.page).toHaveURL(/#landings$/);
  await expect(viewer.page.getByText(NOTE)).toHaveCount(0);
});

test('keeps the filters of each recording, and has a fresh start in the menu', async ({ home }) => {
  const viewer = await home.start({ folders: [DATASETS] });
  const { page } = viewer;
  await viewer.loaded();
  await filter(viewer);
  // At once, before it could be written after two seconds.
  await menu(page).click();
  await page.getByRole('button', { name: /^evening/ }).click();
  await expect(viewer.count()).toHaveText('3 flights on the map');
  await expect(page.getByText(NOTE)).toHaveCount(0);
  await menu(page).click();
  await page.getByRole('button', { name: /^day/ }).click();
  await expect(search(page)).toHaveValue('tst');
  await expect(end(page)).toHaveValue('2026-05-01 13:00:00');
  await expect(page.getByText(NOTE)).toBeVisible();
  // Whoever changes the filters needs no message about those of last time.
  await page.getByRole('button', { name: 'All', exact: true }).click();
  await expect(page.getByText(NOTE)).toHaveCount(0);
  await expect(search(page)).toHaveValue('tst');

  await filter(viewer);
  await page.reload();
  await expect(search(page)).toHaveValue('tst');
  await viewer.loaded();
  await expect(page.getByText(NOTE)).toHaveCount(0);
  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('button', { name: /^Start fresh/ }).click();
  await expect(viewer.count()).toHaveText('43 flights on the map');
  await expect(page.locator(':popover-open')).toHaveCount(0);
});

test('starts without a folder where a recording was open last, and with --fresh does not', async ({
  home,
}) => {
  const elsewhere = mkdtempSync(join(tmpdir(), 'visualizair-elsewhere-'));
  let viewer = await home.start({ folders: [DATASETS] });
  await viewer.loaded();
  await filter(viewer);
  await home.kept(/"tst"/);

  viewer = await home.start({ cwd: elsewhere });
  await expect(search(viewer.page)).toHaveValue('tst');
  await expect(viewer.page).toHaveURL(/#day$/);
  await menu(viewer.page).click();
  await expect(viewer.page.getByRole('button', { name: /^evening/ })).toBeVisible();

  viewer = await home.start({ cwd: elsewhere, options: ['--fresh'] });
  await expect(viewer.page.getByRole('heading', { name: 'No recording here yet' })).toBeVisible();
  viewer = await home.start({ folders: [DATASETS], options: ['--fresh'] });
  await viewer.loaded();
  await expect(viewer.count()).toHaveText('43 flights on the map');
  await expect(viewer.page.getByText(NOTE)).toHaveCount(0);

  // Only looking at it takes nothing away, however long it lasts.
  await viewer.page.waitForTimeout(2600);
  await leave(viewer.page);
  viewer = await home.start({ folders: [DATASETS] });
  await expect(search(viewer.page)).toHaveValue('tst');
  await expect(viewer.page.getByText(NOTE)).toBeVisible();
  remove(elsewhere);
});

test('starts as if nothing were kept when that is damaged, and says when nothing can be kept', async ({
  home,
  problems,
}) => {
  mkdirSync(home.last, { recursive: true });
  writeFileSync(join(home.last, 'start.json'), '{"version": 1, "place":');
  let viewer = await home.start({ folders: [DATASETS] });
  await viewer.loaded();
  await expect(viewer.count()).toHaveText('43 flights on the map');
  await home.stop();

  // A file where the folder should be, also for whoever may write everywhere.
  remove(home.last);
  writeFileSync(home.last, '');
  viewer = await home.start({ folders: [DATASETS] });
  await viewer.loaded();
  const note = viewer.page.getByText('The view cannot be kept for the next start');
  await expect(note).toBeVisible();
  await expect(note).toHaveCount(0);
  await search(viewer.page).fill('tst');
  await viewer.page.waitForTimeout(2600);
  await expect(note).toHaveCount(0);
  await expect(viewer.count()).toHaveText('40 of 43 flights on the map');
  await leave(viewer.page);
  expect(problems.filter((text) => !text.includes('500'))).toEqual([]);
  problems.length = 0; // the browser reports the refused requests
});

test('keeps the filters if they cannot be read once, and says so', async ({ home, problems }) => {
  let viewer = await home.start({ folders: [DATASETS] });
  await viewer.loaded();
  await filter(viewer);
  await home.kept(/"tst"/);
  await home.stop();
  viewer = await home.start({ folders: [DATASETS] }, (page) =>
    page.route(/\/api\/last/, (route) =>
      route.request().method() === 'GET' ? route.fulfill({ status: 503, body: '{}' }) : route.continue(),
    ),
  );
  // The message goes after a few seconds, and on a busy computer all the points take longer to come.
  await expect(viewer.page.getByText('filters and settings of last time could not be read')).toBeVisible({
    timeout: 30_000,
  });
  await viewer.loaded();
  await expect(viewer.count()).toHaveText('43 flights on the map');
  await viewer.page.waitForTimeout(2600);
  await leave(viewer.page);
  expect(problems.filter((text) => !text.includes('503'))).toEqual([]);
  problems.length = 0;
  viewer = await home.start({ folders: [DATASETS] });
  await expect(search(viewer.page)).toHaveValue('tst');
});

test('says that the playback stands, and that an analysis is no filter', async ({ home }) => {
  let viewer = await home.start({ folders: [DATASETS] });
  await viewer.loaded();
  await viewer.page.keyboard.press('Space');
  await viewer.page.waitForTimeout(1500);
  await leave(viewer.page);
  viewer = await home.start({ folders: [DATASETS] });
  const stands = viewer.page.getByText('The playback stands where you left it, on 1 May at 00:0');
  await expect(stands).toBeVisible();
  await viewer.page.getByRole('button', { name: 'Start fresh' }).click();
  await expect(stands).toHaveCount(0);
  await expect(viewer.count()).toHaveText('43 flights on the map');

  await viewer.form('Density map');
  await viewer.run();
  await expect(viewer.page.getByText('Tracks are hidden')).toBeVisible({ timeout: 20_000 });
  await home.kept(/"showTracks": false/);
  await leave(viewer.page);
  viewer = await home.start({ folders: [DATASETS] });
  await expect(viewer.page.getByText('Tracks are hidden')).toBeVisible({ timeout: 20_000 });
  await expect(viewer.page.locator('.notice')).toHaveCount(0);
});

test('a result from a notebook does not take the filters away', async ({ home }) => {
  const { page } = await (async () => {
    const viewer = await home.start({ folders: [DATASETS] });
    await viewer.loaded();
    await filter(viewer);
    await menu(viewer.page).click();
    await viewer.page.getByRole('button', { name: /^evening/ }).click();
    await expect(viewer.count()).toHaveText('3 flights on the map');
    return viewer;
  })();
  const code = `
import sys
import visualizair as vz

vz.run("density.map", vz.open(sys.argv[1])).show()
`;
  const { settings } = home;
  execFileSync(PYTHON, ['-c', code, join(DATASETS, 'day')], {
    env: { ...process.env, XDG_DATA_HOME: settings, XDG_CACHE_HOME: settings, LOCALAPPDATA: settings },
  });
  await expect(page).toHaveURL(/#day$/, { timeout: 20_000 });
  await expect(page.locator('.result-card')).toContainText('From a notebook');
  await expect(search(page)).toHaveValue('tst');
  await expect(page.getByText(NOTE)).toBeVisible();
});

test('does not mix up two recordings of the same name, in the same tab and in an open page', async ({
  home,
}) => {
  const folders = ['a', 'b'].map((name) => mkdtempSync(join(tmpdir(), `visualizair-${name}-`)));
  cpSync(join(DATASETS, 'day'), join(folders[0]!, 'day'), { recursive: true });
  cpSync(join(DATASETS, 'evening'), join(folders[1]!, 'day'), { recursive: true });
  const environment = { VISUALIZAIR_TOKEN: 'the-same-token-every-time' };
  const start = (folder: number, port?: string): Start => ({
    ...{ folders: [folders[folder]!], environment, options: port ? ['--port', port] : [] },
  });
  let viewer = await home.start(start(1));
  await viewer.loaded();
  await search(viewer.page).fill('ev');
  await home.kept(/"ev"/);

  viewer = await home.start(start(0));
  await viewer.loaded();
  await filter(viewer);
  await home.kept(/"tst"/);
  const port = new URL(viewer.page.url()).port;
  await home.replace(start(1, port));
  // The page notices by itself that the server is there again.
  await expect(search(viewer.page)).toHaveValue('ev', { timeout: 30_000 });
  await search(viewer.page).fill('eve');
  await home.kept(/"eve"/);
  await home.kept(/"tst"/);

  await home.replace(start(0, port));
  await viewer.page.goto(home.address);
  await expect(search(viewer.page)).toHaveValue('tst');
  // The page may still be loading points, and the server would have to say that their files are gone.
  await home.stop();
  for (const folder of folders) remove(folder);
});

test('fits an old view to a recording that was imported again', async ({ home }) => {
  const folder = mkdtempSync(join(tmpdir(), 'visualizair-again-'));
  cpSync(join(DATASETS, 'day'), join(folder, 'mine'), { recursive: true });
  let viewer = await home.start({ folders: [folder] });
  await viewer.loaded();
  await end(viewer.page).fill('13:00');
  await end(viewer.page).press('Enter');
  await viewer.click(9, 51);
  await expect(viewer.details()).toBeVisible();
  await leave(viewer.page);
  await home.stop();
  // Of another day, with other flights.
  remove(join(folder, 'mine'));
  cpSync(join(WORK, 'more/days'), join(folder, 'mine'), { recursive: true });
  viewer = await home.start({ folders: [folder] });
  await viewer.loaded();
  const { page } = viewer;
  await expect(page.getByText('Continued with')).toBeVisible();
  await page.getByRole('button', { name: 'Start fresh' }).click();
  await expect(viewer.count()).toHaveText('8 flights on the map');
  await home.stop();
  remove(folder);
});

test('explores airspaces without any recording, and goes on there after a restart', async ({
  home,
  downloads,
}) => {
  const empty = mkdtempSync(join(tmpdir(), 'visualizair-empty-'));
  const start: Start = {
    folders: [empty],
    options: ['--import-from', FILES],
    environment: { VISUALIZAIR_TEST_DOWNLOADS: downloads.address },
  };
  let viewer = await home.start(start);
  let { page } = viewer;
  await page.getByRole('button', { name: 'Explore airspaces' }).click();
  await expect(page).toHaveURL(/#~airspace$/);
  await expect(menu(page)).toHaveText('Airspace only');
  await expect(page.getByText('Choose a country in the side panel and download it')).toBeVisible();
  // Nothing that is about flights.
  for (const name of ['Filters', 'Flights', 'Analyses'])
    await expect(page.getByRole('tab', { name })).toHaveCount(0);
  await expect(search(page)).toHaveCount(0);
  await expect(page.locator('.timeline')).toHaveCount(0);

  await page.getByRole('searchbox', { name: 'Search countries' }).fill('Germa');
  await page.getByRole('checkbox', { name: 'Germany' }).check();
  await page.getByRole('button', { name: 'Download Germany' }).click();
  await expect(set(page, 'openAIP Germany').getByRole('checkbox')).toBeChecked();
  await expect(set(page, 'openAIP Germany')).not.toContainText('recording');
  const airspaces = page.getByRole('region', { name: 'Airspaces', exact: true }).locator('.entries');
  await expect(airspaces).toHaveText('ControlledRestricted and military');
  await expect(page.locator('.attribution')).toContainText('Airspaces: openAIP (CC BY-NC 4.0)');
  await expect(page.locator('.attribution')).not.toContainText('Data:');

  // The card, by click and by key, without what is for flights.
  await page.keyboard.press('f');
  await viewer.moved();
  await viewer.click(9.8, 51.12);
  const card = page.getByRole('complementary', { name: 'Airspaces here' });
  await expect(card.locator('.names strong')).toHaveText(['TESTSTADT', 'TESTSTADT']);
  await card.locator('li > button').last().click();
  await expect(card.getByRole('button', { name: 'Go to' })).toBeVisible();
  await expect(card.getByRole('button', { name: 'Only flights through it' })).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(card).toHaveCount(0);

  // Keys for flights do nothing.
  for (const key of [' ', '[', ']', '/', 't', 'g']) await page.keyboard.press(key);
  await expect(page.locator('.notice')).toHaveCount(0);
  await page.keyboard.press('?');
  await expect(page.getByRole('dialog', { name: 'Help' })).not.toContainText('Play');
  await page.keyboard.press('Escape');

  const highest = page.getByRole('textbox', { name: 'Highest altitude in feet' });
  await highest.fill('1,000');
  await highest.press('Enter');
  await page.getByRole('button', { name: '3D', exact: true }).click();
  await viewer.moved();
  await leave(page);

  viewer = await home.start(start);
  ({ page } = viewer);
  await expect(page).toHaveURL(/#~airspace$/);
  await expect(set(page, 'openAIP Germany').getByRole('checkbox')).toBeChecked();
  await expect(page.getByRole('textbox', { name: 'Highest altitude in feet' })).toHaveValue('1000');
  await expect(page.getByRole('button', { name: '3D', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText('Continued with the altitude band of last time.')).toBeVisible();
  await page.getByRole('button', { name: 'Start fresh' }).click();
  await expect(page.getByRole('textbox', { name: 'Highest altitude in feet' })).toHaveValue('');

  // A recording that arrives does not open by itself, but the menu has it, and leads back.
  cpSync(join(DATASETS, 'day'), join(empty, 'day'), { recursive: true });
  await expect(async () => {
    await menu(page).click();
    await expect(page.getByRole('button', { name: /^day/ })).toBeVisible({ timeout: 500 });
  }).toPass();
  await expect(menu(page)).toHaveText('Airspace only');
  await page.keyboard.press('Escape');
  await page
    .locator('.notice', { hasText: 'new recording: “day”' })
    .getByRole('button', { name: 'Open it' })
    .click();
  await viewer.loaded();
  await expect(page).toHaveURL(/#day$/);
  await expect(page.getByRole('tab', { name: 'Filters' })).toBeVisible();
  await expect(set(page, 'openAIP Germany')).toHaveCount(0);
  await menu(page).click();
  await alone(page).click();
  await expect(page.locator('.timeline')).toHaveCount(0);
  await expect(page.getByText('43 flights')).toHaveCount(0);
  await expect(set(page, 'openAIP Germany')).toBeVisible();

  // The same after a reload, and as a link.
  await page.reload();
  await expect(menu(page)).toHaveText('Airspace only');
  await home.stop();
  remove(empty);
});

test('imports a recording from the airspaces, and opens it', async ({ home }) => {
  const folder = mkdtempSync(join(tmpdir(), 'visualizair-import-'));
  const incoming = join(WORK, 'incoming');
  const { page } = await home.start({ folders: [folder], options: ['--import-from', incoming] });
  await page.getByRole('button', { name: 'Explore airspaces' }).click();
  await menu(page).click();
  await expect(page.getByText('There is no recording here yet.')).toBeVisible();
  await page.getByRole('button', { name: 'Import files…' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('checkbox', { name: /receiver\.csv/ }).check();
  await dialog.getByRole('button', { name: 'Continue' }).click();
  await dialog.getByLabel(/^Which unit has 'alt'/).selectOption('ft');
  await dialog.getByRole('button', { name: 'Import' }).click();
  await expect(page).toHaveURL(/#receiver$/);
  await expect(page.locator('.timeline')).toBeVisible();
  await home.stop();
  remove(folder);
});

test('fits the airspaces alone into a small window', async ({ home }) => {
  const viewer = await home.start({ folders: [DATASETS], options: ['--offline', '--import-from', FILES] });
  const { page } = viewer;
  await page.setViewportSize({ width: 640, height: 360 });
  await menu(page).click();
  await alone(page).click();
  await page.keyboard.press('3');
  await expect(page.getByRole('button', { name: 'Views' })).toBeVisible();
  const outside = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.topbar button')]
      .map((element) => element.getBoundingClientRect())
      .filter(({ left, right }) => left < 0 || right > innerWidth),
  );
  expect(outside).toEqual([]);
});

test('shows new days of the open recording, and keeps what is changed afterwards', async ({
  home,
  problems,
}) => {
  const folder = join(home.settings, 'recordings');
  cpSync(join(DATASETS, 'evening'), join(folder, 'rec'), { recursive: true });
  const viewer = await home.start({ folders: [folder] });
  let { page } = viewer;
  await viewer.loaded();
  const before = await end(page).inputValue();
  // As an import does it.
  cpSync(join(DATASETS, 'day'), join(folder, '.new'), { recursive: true });
  remove(join(folder, 'rec'));
  renameSync(join(folder, '.new'), join(folder, 'rec'));
  await expect(end(page)).not.toHaveValue(before, { timeout: 20_000 });
  // What the page asked for while the files were changing is refused, and the browser reports it. Mistakes of the page count.
  const mistakes = problems.filter((text) => !text.startsWith('Failed to load resource'));
  problems.splice(0, problems.length, ...mistakes);
  const all = page.getByRole('button', { name: 'All', exact: true });
  await expect(all).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: 'Dark or light' }).click();
  await page.getByRole('button', { name: 'Light', exact: true }).click();
  await home.kept('"theme": "light"');
  const whole = await end(page).inputValue();
  await leave(page);

  ({ page } = await home.start({ folders: [folder] }));
  await expect(end(page)).toHaveValue(whole);
  await expect(page.locator('html')).toHaveAttribute('data-mode', 'light');
  await expect(page.getByText(NOTE)).toHaveCount(0);
});
