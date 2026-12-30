import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Page } from '@playwright/test';
import { Downloads, FILES } from './downloads';
import { addPlugin, expect, startServer, tabKey, test as base, ViewerPage } from './fixtures';
import { PYTHON, remove, WORK } from './paths';

interface Slow {
  viewer: ViewerPage;
  /** Exports wait from now on, until `go`. */
  hold(): void;
  go(): void;
  /** From now on there is no room on the disk. */
  fill(): void;
  /** What is in the folder for exports, without that of this server. */
  files(): string[];
  /** Ends the server, as if its terminal was closed. */
  stop(): Promise<void>;
}

/** The recording "day" in a server whose exports take as long as the test wants. */
const test = base.extend<{ slow: Slow }>({
  slow: async ({ page, problems }, use) => {
    void problems;
    const folder = mkdtempSync(join(tmpdir(), 'visualizair-exports-'));
    const server = await startServer([join(WORK, 'datasets/day')], [], {
      VISUALIZAIR_TEST_EXPORTS: folder,
      XDG_CACHE_HOME: folder,
    });
    addPlugin(server, 'slowexport');
    await page.goto(server.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    const exports = join(folder, 'visualizair', process.platform === 'win32' ? 'cache/exports' : 'exports');
    let running = true;
    const stop = async () => {
      if (running) await server.stop();
      running = false;
    };
    await use({
      viewer,
      stop,
      hold: () => writeFileSync(join(folder, 'hold'), ''),
      go: () => rmSync(join(folder, 'hold')),
      fill: () => writeFileSync(join(folder, 'full'), ''),
      files: () =>
        readdirSync(exports, { recursive: true, encoding: 'utf8' }).filter((name) => /[\\/]/.test(name)),
    });
    await page.goto('about:blank'); // otherwise it reports that the server is gone
    await stop();
    remove(folder);
  },
});

const dialog = (page: Page) => page.getByRole('dialog', { name: 'Export flights' });
const amount = (page: Page) => dialog(page).locator('.amount');
const start = (page: Page) => dialog(page).getByRole('button', { name: 'Export', exact: true });
const above = (page: Page) => page.getByRole('button', { name: /^Exporting \d+ %$/ });

async function open(page: Page): Promise<void> {
  await page.locator('.flight-count').getByRole('button', { name: 'Export' }).click();
  await expect(amount(page)).toContainText('The file has about');
}

/** Presses a button that saves the export, and unpacks it. */
async function contents(
  page: Page,
  press: () => Promise<void>,
): Promise<{ name: string; [file: string]: string }> {
  const waiting = page.waitForEvent('download', { timeout: 20_000 });
  await press();
  const file = await waiting;
  const folder = mkdtempSync(join(tmpdir(), 'visualizair-unpacked-'));
  try {
    execFileSync(PYTHON, ['-m', 'zipfile', '-e', await file.path(), folder]);
    const [inner] = readdirSync(folder);
    const name = file.suggestedFilename();
    expect(name).toBe(`${inner}.zip`);
    const files = readdirSync(join(folder, inner!));
    return {
      name,
      ...Object.fromEntries(files.map((f) => [f, readFileSync(join(folder, inner!, f), 'utf8')])),
    };
  } finally {
    remove(folder);
  }
}

const oneLine = (text: string) => text.replace(/\s+/g, ' ');
const rows = (csv: string) => csv.trim().split('\n').length - 1;

test('saves the whole recording in every format', async ({ page, viewer }) => {
  void viewer;
  await open(page);
  await expect(dialog(page)).toContainText('The whole recording “day”.');
  await expect(amount(page)).toHaveText(/^43 flights with about 18,000 positions\. The file has about/);
  await expect(dialog(page)).toContainText('This data may be passed on');
  await expect(dialog(page)).toContainText('Source: Invented flights. Licence: CC0-1.0');
  for (const [format, files] of [
    ['CSV', ['flights.csv', 'points.csv']],
    ['Parquet', ['flights.parquet', 'points.parquet']],
    ['GeoJSON', ['flights.geojson']],
    ['traffic', ['traffic.parquet']],
  ] as const) {
    await dialog(page)
      .getByRole('radio', { name: new RegExp(`^${format}`) })
      .check();
    const { name, ...found } = await contents(page, () => start(page).click());
    expect(name).toMatch(/^day-export-\d{4}-\d\d-\d\d-\d{4}\.zip$/);
    expect(Object.keys(found).sort()).toEqual(['README.txt', 'about.json', ...files].sort());
    if (format === 'CSV') expect(rows(found['flights.csv']!)).toBe(43);
    await expect(dialog(page)).toContainText('The export is ready');
    await dialog(page).getByRole('button', { name: 'Export something else' }).click();
  }
});

test('saves only what the filters leave, or the whole flights', async ({ page, viewer }) => {
  await page.getByRole('searchbox', { name: 'Search flights' }).fill('low2');
  await page.getByRole('textbox', { name: 'Highest altitude in feet' }).fill('1500');
  await page.keyboard.press('Enter');
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await open(page);
  await expect(dialog(page)).toContainText('What the filters leave: 1 flight, up to 1,500 ft');
  await dialog(page).getByRole('radio', { name: 'CSV' }).check();
  const part = await contents(page, () => start(page).click());
  await dialog(page).getByRole('button', { name: 'Export something else' }).click();
  await dialog(page)
    .getByRole('checkbox', { name: /^Whole flights/ })
    .check();
  const whole = await contents(page, () => start(page).click());
  expect(rows(whole['points.csv']!)).toBe(721); // 120 minutes, every 10 s
  // Up to 1,500 of 2,000 ft is the first and the last 15 % of the flight.
  expect(rows(part['points.csv']!)).toBeGreaterThan(200);
  expect(rows(part['points.csv']!)).toBeLessThan(230);

  await dialog(page).getByRole('button', { name: 'Export something else' }).click();
  await dialog(page)
    .getByRole('checkbox', { name: /^Positions/ })
    .uncheck();
  await expect(dialog(page).getByRole('checkbox', { name: /^Whole flights/ })).toHaveCount(0);
  await expect(amount(page)).toHaveText(/^1 flight\. The file/);
  const { name: _name, ...flights } = await contents(page, () => start(page).click());
  expect(Object.keys(flights).sort()).toEqual(['README.txt', 'about.json', 'flights.csv']);
});

test('says when no flight is left', async ({ page, viewer }) => {
  await page.getByRole('searchbox', { name: 'Search flights' }).fill('nobody');
  await expect(viewer.count()).toHaveText('0 of 43 flights on the map');
  await page.locator('.flight-count').getByRole('button', { name: 'Export' }).click();
  await expect(dialog(page).getByText('No flight is left by the filters')).toBeInViewport();
  await expect(start(page)).toBeDisabled();
});

test('follows a filter by an attribute of a plugin', async ({ page, problems }) => {
  void problems;
  const server = await startServer([join(WORK, 'more/days')]);
  try {
    addPlugin(server, 'moves');
    await page.goto(server.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    await page.getByRole('button', { name: 'Runway use', exact: true }).click();
    await page.getByRole('checkbox', { name: /^25C/ }).check({ timeout: 20_000 });
    await expect(viewer.count()).toContainText('3 of 8 flights on the map');
    await open(page);
    await expect(amount(page)).toHaveText(/^3 flights /);
    await dialog(page).getByRole('radio', { name: 'CSV' }).check();
    const found = await contents(page, () => start(page).click());
    expect(rows(found['flights.csv']!)).toBe(3);
    expect(oneLine(found['README.txt']!)).toContain('Runway use: 25C');
  } finally {
    await page.goto('about:blank'); // otherwise it reports that the server is gone
    await server.stop();
  }
});

test('follows a filter by an airspace', async ({ page, problems }) => {
  void problems;
  const downloads = await Downloads.start();
  const server = await startServer([join(WORK, 'datasets/day')], ['--import-from', FILES], {
    VISUALIZAIR_TEST_DOWNLOADS: downloads.address,
  });
  try {
    await page.goto(server.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    await viewer.tab('Airspace');
    await page.getByRole('searchbox', { name: 'Search countries' }).fill('Germ');
    await page.getByRole('checkbox', { name: 'Germany' }).check();
    await page.getByRole('button', { name: 'Download Germany' }).click();
    await expect(page.getByText('3 airspaces on the map')).toBeVisible();
    await viewer.click(9.8, 51.12);
    const card = page.getByRole('complementary', { name: 'Airspaces here' });
    await card.getByRole('button', { name: /CTR, class D/ }).click();
    await card.getByRole('button', { name: 'Only flights through it' }).click();
    await expect(viewer.count()).toContainText('1 of 43 flights on the map');
    await open(page);
    await expect(dialog(page)).toContainText('Through TESTSTADT');
    await dialog(page).getByRole('radio', { name: 'CSV' }).check();
    const found = await contents(page, () => start(page).click());
    expect(found['flights.csv']).toContain('LOW2');
    expect(rows(found['flights.csv']!)).toBe(1);
    expect(oneLine(found['README.txt']!)).toContain('Through TESTSTADT');
  } finally {
    await page.goto('about:blank'); // otherwise it reports that the server is gone
    await server.stop();
    downloads.stop();
  }
});

test('warns if nobody knows whether the data may be passed on', async ({ page, problems }) => {
  void problems;
  const server = await startServer([join(WORK, 'private')]);
  try {
    await page.goto(server.address);
    await new ViewerPage(page).loaded();
    await open(page);
    const terms = dialog(page).getByRole('region', { name: 'Source and licence' });
    await expect(terms).toHaveClass(/warning/);
    await expect(terms).toContainText('NOBODY HAS SAID WHETHER THIS DATA MAY BE PASSED ON.');
    const found = await contents(page, () => start(page).click());
    expect(found['README.txt']).toMatch(/^NOBODY HAS SAID WHETHER THIS DATA MAY BE PASSED ON\./);
  } finally {
    await page.goto('about:blank'); // otherwise it reports that the server is gone
    await server.stop();
  }
});

test('goes on while its window is closed and after a reload', async ({ page, slow }) => {
  slow.hold();
  await open(page);
  await start(page).click();
  await expect(dialog(page)).toContainText('Writing the positions', { timeout: 20_000 });
  await dialog(page).getByRole('button', { name: 'Close', exact: true }).last().click();
  await expect(above(page)).toBeVisible();
  // The map is not blocked meanwhile.
  await page.getByRole('searchbox', { name: 'Search flights' }).fill('low2');
  await expect(slow.viewer.count()).toHaveText('1 of 43 flights on the map');
  await page.reload();
  await expect(above(page)).toBeVisible();
  slow.go();
  await expect(page.getByText('The export is ready.')).toBeVisible({ timeout: 20_000 });
  await expect(above(page)).toHaveCount(0);
  const found = await contents(page, () => page.getByRole('button', { name: 'Save the file' }).click());
  expect(found['flights.parquet']).toBeTruthy();
  await open(page); // the form again, for the next one
});

test('can be stopped while it runs and while it waits for another one', async ({ page, slow, context }) => {
  slow.hold();
  await open(page);
  await start(page).click();
  await expect(dialog(page)).toContainText('Writing the positions', { timeout: 20_000 });

  const second = await context.newPage();
  await second.goto(page.url());
  await new ViewerPage(second).loaded();
  await open(second);
  await start(second).click();
  await expect(dialog(second)).toContainText('Waiting for another export');
  await dialog(second).getByRole('button', { name: 'Cancel the export' }).click();
  await expect(start(second)).toBeVisible();
  await second.close();

  await dialog(page).getByRole('button', { name: 'Cancel the export' }).click();
  await expect(start(page)).toBeVisible();
  await expect.poll(slow.files).toEqual([]);
  slow.go();
  await contents(page, () => start(page).click());
});

test('explains a full disk, and works again when there is room', async ({ page, slow }) => {
  slow.fill();
  await open(page);
  await start(page).click();
  await expect(dialog(page).getByRole('alert')).toContainText('The disk is full.', { timeout: 20_000 });
  await expect(dialog(page).getByRole('alert')).toContainText('Make room there');
  await expect(start(page)).toBeEnabled();
  await expect.poll(slow.files).toEqual([]);
});

test('says that the server does not answer any more', async ({ page, slow, problems }) => {
  slow.hold();
  await open(page);
  await start(page).click();
  await expect(dialog(page)).toContainText('Writing the positions', { timeout: 20_000 });
  await slow.stop();
  await expect(dialog(page)).toContainText('The server does not answer.', { timeout: 15_000 });
  await page.goto('about:blank');
  problems.length = 0; // the browser reports every request without an answer
});

test('can be used with the keyboard alone', async ({ page, viewer }) => {
  void viewer;
  const button = page.locator('.flight-count').getByRole('button', { name: 'Export' });
  await button.focus();
  await page.keyboard.press('Enter');
  await expect(dialog(page)).toBeVisible();
  const focused = page.locator(':focus');
  for (let i = 0; i < 5 && (await focused.getAttribute('type')) !== 'radio'; i++)
    await page.keyboard.press(tabKey(page));
  await page.keyboard.press('ArrowDown');
  await expect(dialog(page).getByRole('radio', { name: 'CSV' })).toBeChecked();
  await page.keyboard.press(tabKey(page));
  await expect(focused).toHaveRole('checkbox');
  await page.keyboard.press('Space');
  await expect(amount(page)).toHaveText(/^43 flights\. The file/);
  await page.keyboard.press(tabKey(page));
  await expect(start(page)).toBeFocused();
  const found = await contents(page, () => page.keyboard.press('Enter'));
  expect(Object.keys(found)).toContain('flights.csv');
  // The button that was pressed is gone, but the focus stays in the window.
  await expect(dialog(page).getByRole('heading')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog(page)).toBeHidden();
  await expect(button).toBeFocused();
});
