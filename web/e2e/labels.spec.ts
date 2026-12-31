import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, readdirSync, readFileSync, renameSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Browser, Page } from '@playwright/test';
import { addPlugin, expect, startServer, test as base, ViewerPage } from './fixtures';
import { PYTHON, remove, WORK } from './paths';

interface Person {
  page: Page;
  viewer: ViewerPage;
}

interface Office {
  /** A browser of its own for each person, all on the same server. */
  enter(name?: string): Promise<Person>;
  /** Ends the server at once, without any chance to write something. */
  kill(): Promise<void>;
  /** Starts it again with everything that is on the disk, under the same address. */
  start(): Promise<void>;
  /** All labels of all people in the only set, as they are in the files. */
  labels(): { by: string; column: string; value: unknown; how: string; seen: string[] | null }[];
  /** With the label sets. */
  folder: string;
  /** Puts a recording of this test in the place of "day", as an import does it. */
  replace(): void;
  /** Adds a plugin of the tests before the next start. */
  add(plugin: string): void;
}

const TOKEN = 'an-invented-token-for-the-tests';

/** The recording "day" on a server without any labels. */
const test = base.extend<{ office: Office }>({
  office: async ({ browser, problems }, use) => {
    void problems;
    const settings = mkdtempSync(join(tmpdir(), 'visualizair-labels-'));
    const recording = join(settings, 'recordings', 'day');
    cpSync(join(WORK, 'datasets/day'), recording, { recursive: true });
    const pages: Page[] = [];
    let port: string | null = null;
    const run = () =>
      startServer([recording], port ? ['--port', port] : [], { VISUALIZAIR_TOKEN: TOKEN }, { settings });
    let server = await run();
    port = new URL(server.address).port;
    let running = true;
    const folder = join(settings, 'visualizair/labels');
    await use({
      folder,
      replace() {
        const work = join(settings, 'recordings', '.work');
        cpSync(join(WORK, 'datasets/evening'), join(work, 'new'), { recursive: true });
        const code =
          'import sys; from pathlib import Path; from visualizair.publish import publish; ' +
          'publish(*map(Path, sys.argv[1:]), True)';
        execFileSync(PYTHON, ['-c', code, join(work, 'new'), recording, work], { stdio: 'inherit' });
      },
      add: (plugin) => void addPlugin(server, plugin),
      async enter(name) {
        const page = await newPage(browser);
        pages.push(page);
        if (name)
          await page.addInitScript(
            (me) => localStorage.setItem('visualizair.labelsMe', me),
            JSON.stringify(name),
          );
        await page.goto(server.address);
        const viewer = new ViewerPage(page);
        await viewer.loaded();
        return { page, viewer };
      },
      async kill() {
        running = false;
        await server.stop('SIGKILL');
      },
      async start() {
        server = await run();
        running = true;
      },
      labels: () =>
        readdirSync(folder, { recursive: true, encoding: 'utf8' })
          .filter((name) => name.endsWith('.jsonl'))
          .flatMap((name) => readFileSync(join(folder, name), 'utf8').trim().split('\n'))
          .map((line) => JSON.parse(line))
          // The columns and their values are lines, too.
          .filter((line) => !line.type || line.type === 'label'),
    });
    for (const page of pages) {
      await page.goto('about:blank'); // otherwise it reports that the server is gone
      await page.context().close();
    }
    if (running) await server.stop();
    remove(settings);
  },
});

async function newPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  return context.newPage();
}

/** Windows moves no folder while the server reads a file in it. */
const move = (from: string, to: string) =>
  expect(() => renameSync(from, to)).toPass({ intervals: [50], timeout: 10_000 });

const card = (page: Page) => page.getByRole('region', { name: 'Labels', exact: true });
const value = (page: Page, name: string) => card(page).getByRole('button', { name, exact: true });
/** A line of the filter by "Flight rules". */
const box = (page: Page, name: string) =>
  page.getByRole('list', { name: 'Flight rules', exact: true }).getByLabel(new RegExp(`^${name}`));
const saved = (page: Page) => expect(card(page).getByRole('status').getByText('Saved')).toBeVisible();

/** A set with "Flight rules", made in the panel as somebody does it who has never seen it. */
async function firstSet({ page, viewer }: Person): Promise<void> {
  await viewer.tab('Labels');
  await page.getByLabel('Name of the set').fill('Rules at day');
  await page.getByRole('button', { name: 'Create the set' }).click();
  await page.getByRole('button', { name: 'Flight rules' }).click();
  await page.getByRole('button', { name: 'Add the column' }).click();
  await expect(page.getByText('43 without a label')).toBeVisible();
}

async function open({ page, viewer }: Person, callsign: string): Promise<void> {
  await viewer.tab('Flights');
  await viewer.row(callsign).click();
  await expect(viewer.details().getByRole('heading', { name: callsign })).toBeVisible();
  void page;
}

test('labels with the keyboard alone, from nothing to the second flight', async ({ office }) => {
  const { page, viewer } = await office.enter();
  const { keyboard } = page;
  // Without a set, the key opens the panel.
  await keyboard.press('l');
  await expect(page.getByRole('tab', { name: 'Labels' })).toHaveAttribute('aria-selected', 'true');
  await page.getByLabel('Your short name').focus();
  await keyboard.type('Anna');
  await keyboard.press('Enter');
  await expect(page.getByLabel('Name of the set')).toBeFocused();
  await keyboard.type('Rules');
  await keyboard.press('Enter');
  await expect(page.getByLabel('Name of the column')).toBeFocused();
  await keyboard.type('Flight rules');
  await page.getByLabel('Value 1', { exact: true }).focus();
  await keyboard.type('VFR');
  await page.getByLabel('Value 2', { exact: true }).focus();
  await keyboard.type('IFR');
  // At the last value, Enter begins another one, and does so only if this one has a name.
  await keyboard.press('Enter');
  await expect(page.getByLabel('Value 3', { exact: true })).toBeFocused();
  await keyboard.type('Cannot tell');
  await page.getByRole('button', { name: 'Add the column' }).focus();
  await keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'Add a column' })).toBeFocused();

  await page.getByRole('tab', { name: 'Labels' }).focus();
  await keyboard.press('ArrowLeft');
  await expect(page.getByRole('tab', { name: 'Flights' })).toHaveAttribute('aria-selected', 'true');
  const list = page.getByRole('grid', { name: 'Flights' });
  await list.focus();
  await keyboard.press('ArrowDown');
  await keyboard.press('Enter');
  await expect(viewer.details()).toBeVisible();
  const first = await viewer.details().getByRole('heading').first().textContent();
  await keyboard.press('l');
  await expect(value(page, 'VFR')).toBeFocused();
  await keyboard.press('ArrowRight');
  await keyboard.press('Enter');
  await saved(page);
  await expect(value(page, 'IFR')).toHaveAttribute('aria-pressed', 'true');
  // Back to the list, and on to the next one.
  await keyboard.press('l');
  await expect(list).toBeFocused();
  await keyboard.press('ArrowDown');
  await keyboard.press('Enter');
  await expect(viewer.details().getByRole('heading').first()).not.toHaveText(first!);
  await expect(value(page, 'IFR')).toHaveAttribute('aria-pressed', 'false');
  await keyboard.press('l');
  await keyboard.press('Space');
  await saved(page);
  expect(office.labels().map(({ by, value }) => [by, value])).toEqual([
    ['anna', 'ifr'],
    ['anna', 'vfr'],
  ]);
});

test('filters, colours, sorts and exports by labels, and keeps all of it when the page is loaded again', async ({
  office,
}) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await firstSet(anna);
  for (const [callsign, name] of [
    ['ACR1', 'VFR'],
    ['LOW2', 'VFR'],
    ['HOP3', 'IFR'],
  ] as const) {
    await open(anna, callsign);
    await value(page, name).click();
    await saved(page);
  }

  await viewer.tab('Filters');
  await box(page, 'VFR').click();
  await expect(viewer.count()).toHaveText('2 of 43 flights on the map');
  await expect(page.getByRole('button', { name: /^Flight rules: VFR/ })).toBeVisible();
  // One that no longer passes after its new label leaves the list, but stays in the card.
  await open(anna, 'LOW2');
  await value(page, 'IFR').click();
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await expect(viewer.row('LOW2')).toHaveCount(0);
  await expect(viewer.details().getByRole('heading', { name: 'LOW2' })).toBeVisible();
  await expect(value(page, 'IFR')).toHaveAttribute('aria-pressed', 'true');

  await viewer.tab('Filters');
  await box(page, 'VFR').click();
  await box(page, 'Without a label').click();
  await expect(viewer.count()).toHaveText('40 of 43 flights on the map');
  await box(page, 'Without a label').click();

  const legend = page.locator('.legend');
  await legend.getByRole('button', { name: 'Change colours and lines' }).click();
  await page.getByLabel('Colour by').selectOption({ label: 'Flight rules' });
  await page.keyboard.press('Escape');
  await expect(legend.getByRole('listitem').filter({ hasText: 'IFR' })).toContainText('2');
  await expect(legend.getByRole('listitem').filter({ hasText: 'No label' })).toContainText('40');

  await viewer.tab('Flights');
  await page.getByRole('button', { name: 'Choose columns' }).click();
  await page.getByRole('checkbox', { name: 'Flight rules' }).check();
  await page.keyboard.press('Escape');
  await page.getByRole('columnheader', { name: 'Flight rules' }).getByRole('button').click();
  await page.getByRole('grid', { name: 'Flights' }).press('Home');
  await expect(page.getByRole('row').nth(1)).toContainText('IFR');

  await viewer.tab('Filters');
  await box(page, 'IFR').click();
  await expect(viewer.count()).toHaveText('2 of 43 flights on the map');
  await page.reload();
  await expect(viewer.count()).toHaveText('2 of 43 flights on the map');
  await expect(page.getByRole('button', { name: /^Flight rules: IFR/ })).toBeVisible();
  await expect(legend).toContainText('Flight rules');
  await viewer.tab('Flights');
  await expect(page.getByRole('columnheader', { name: 'Flight rules' })).toBeVisible();

  await page.getByRole('button', { name: /^Flight rules: IFR/ }).click();
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Export flights' });
  await dialog.getByLabel('Only flights with a label').check();
  await expect(dialog.locator('.amount')).toContainText('3 flights with');
  await expect(dialog).toContainText('40 more flights pass the filters, but are left out');
  await expect(dialog.getByRole('listitem')).toHaveText('40 have no label');
  const checked = dialog.getByLabel('Only what two people or a decision agree on');
  await checked.check();
  await expect(dialog.getByRole('listitem')).toHaveText(
    '40 have no label; 3 are not checked by a second person',
  );
  await expect(dialog.getByText('No flight has a label that a second person has checked.')).toBeInViewport();
  await checked.uncheck();
  const download = page.waitForEvent('download');
  await dialog.getByRole('button', { name: 'Export', exact: true }).click();
  expect((await download).suggestedFilename()).toMatch(/\.zip$/);
});

test('two people label the same flights, do not see each other before, and decide where they differ', async ({
  office,
}) => {
  const anna = await office.enter('anna');
  await firstSet(anna);
  await open(anna, 'ACR1');
  await value(anna.page, 'VFR').click();
  await saved(anna.page);

  const ben = await office.enter('ben');
  await ben.viewer.tab('Labels');
  await expect(ben.page.getByText('42 without a label')).toBeVisible();
  await open(ben, 'ACR1');
  await expect(card(ben.page).getByRole('button', { name: 'Show what others said' })).toBeVisible();
  await expect(card(ben.page)).not.toContainText('anna');
  await value(ben.page, 'IFR').click();
  await expect(card(ben.page)).toContainText('2 people differ.');
  await expect(card(ben.page)).toContainText('anna: VFR');

  // The other page hears of it without being asked.
  await expect(card(anna.page)).toContainText('2 people differ.');
  await expect(card(anna.page)).toContainText('ben: IFR');
  const decide = card(anna.page).getByRole('group', { name: 'Decide: Flight rules' });
  await decide.getByRole('button', { name: 'IFR' }).click();
  await expect(card(anna.page)).toContainText('Decided by you: IFR');
  await expect(card(ben.page)).toContainText('Decided by anna: IFR');
  await ben.viewer.tab('Filters');
  await expect(box(ben.page, 'IFR')).toBeVisible();
  await box(ben.page, 'IFR').click();
  await expect(ben.viewer.count()).toHaveText('1 of 43 flights on the map');
  // Both have judged for themselves, and only the decision was made with the labels of both in view.
  const seen = office.labels().map(({ by, how, seen }) => `${by} ${how} ${seen}`);
  expect(seen.sort()).toEqual(['anna decision others', 'anna hand ', 'ben hand ']);
});

test('labels several flights after a question that names their number', async ({ office }) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await firstSet(anna);
  await open(anna, 'ACR1');
  for (const callsign of ['LOW2', 'HOP3']) await viewer.row(callsign).click({ modifiers: ['ControlOrMeta'] });
  await card(page).getByText('All 3 selected').click();
  await value(page, 'VFR').click();
  await expect(card(page)).toContainText('Label 3 flights in “Flight rules” as VFR?');
  await page.keyboard.press('Escape');
  await expect(card(page)).not.toContainText('?');
  // Escape has answered the question, and not taken the selection away.
  await expect(card(page).getByText('All 3 selected')).toBeVisible();
  expect(office.labels()).toEqual([]);
  await value(page, 'VFR').click();
  await page.keyboard.press('Enter');
  await saved(page);
  await viewer.tab('Labels');
  await expect(page.getByRole('button', { name: '3 labelled' })).toBeVisible();
});

test('a label that is shown as saved survives a killed server, and one that is not is saved later', async ({
  office,
  problems,
}) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await firstSet(anna);
  await open(anna, 'ACR1');
  await value(page, 'VFR').click();
  await saved(page);
  await office.kill();
  expect(office.labels()).toMatchObject([{ by: 'anna', value: 'vfr' }]);

  await open(anna, 'LOW2');
  await value(page, 'IFR').click();
  await expect(card(page)).toContainText('Not saved');
  await expect(page.getByText('A label is not saved. Keep this page open.')).toBeVisible();
  expect(office.labels()).toHaveLength(1);
  // Labels are not lost by going on with something else.
  await viewer.tab('Labels');
  await office.start();
  await expect(page.getByText('A label is not saved.')).toHaveCount(0, { timeout: 20_000 });
  await expect(page.getByRole('button', { name: '2 labelled' })).toBeVisible();
  await expect.poll(() => office.labels().map(({ value }) => value)).toEqual(['vfr', 'ifr']);
  await page.reload();
  await viewer.loaded();
  await open(anna, 'LOW2');
  await expect(value(page, 'IFR')).toHaveAttribute('aria-pressed', 'true');
  // The browser itself reports the time without a server.
  problems.splice(0);
});

test('goes through all flights without a label, although each leaves the list with its label', async ({
  office,
}) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await firstSet(anna);
  await viewer.tab('Filters');
  await box(page, 'Without a label').click();
  await viewer.tab('Flights');
  const list = page.getByRole('grid', { name: 'Flights' });
  const first = list.getByRole('row').nth(1);
  await expect(first).toBeVisible();
  const before = (await list.getByRole('row').allTextContents()).slice(1, 6);
  await list.focus();
  const { keyboard } = page;
  for (let i = 0; i < before.length; i++) {
    await keyboard.press('ArrowDown');
    await keyboard.press('Enter');
    const callsign = await viewer.details().getByRole('heading').first().textContent();
    expect(before[i]).toContain(callsign);
    await keyboard.press('l');
    await keyboard.press('Space');
    await saved(page);
    await expect(viewer.count()).toHaveText(`${42 - i} of 43 flights on the map`);
    await keyboard.press('l');
    await expect(list).toBeFocused();
  }
  expect(office.labels()).toHaveLength(before.length);
});

test('gives several values as one label, with the first one still hidden from what others said', async ({
  office,
}) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await viewer.tab('Labels');
  await page.getByLabel('Name of the set').fill('Events');
  await page.getByRole('button', { name: 'Create the set' }).click();
  await page.getByLabel('Name of the column').fill('Events');
  await page.getByLabel('What can be said').selectOption({ label: 'Several values at once' });
  await page.getByLabel('Value 1', { exact: true }).fill('Circuit');
  await page.getByLabel('Value 2', { exact: true }).fill('Low pass');
  await page.getByRole('button', { name: 'Add the column' }).click();
  await open(anna, 'ACR1');
  await card(page).getByText('Circuit').click();
  await card(page).getByText('Low pass').click();
  await expect(card(page).getByRole('button', { name: 'Save', exact: true })).toBeVisible();
  expect(office.labels()).toEqual([]);
  // Leaving it is enough.
  await viewer.row('LOW2').click();
  await expect.poll(() => office.labels().map(({ value }) => value)).toEqual([['circuit', 'low-pass']]);
  await expect(card(page).getByRole('checkbox', { name: 'Circuit' })).not.toBeChecked();
});

test('keeps a text to its flight when the recording is replaced under it', async ({ office, problems }) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await viewer.tab('Labels');
  await page.getByLabel('Name of the set').fill('Remarks');
  await page.getByRole('button', { name: 'Create the set' }).click();
  await page.getByLabel('Name of the column').fill('Remark');
  await page.getByLabel('What can be said').selectOption({ label: 'A text' });
  await page.getByRole('button', { name: 'Add the column' }).click();
  await open(anna, 'ACR1');
  await card(page).getByRole('textbox').fill('only true for ACR1');
  office.replace();
  await expect(viewer.count()).toHaveText('3 flights on the map', { timeout: 20_000 });
  // Another flight has its number now, and is not selected.
  await expect(viewer.details()).toHaveCount(0);
  const notice = page.getByRole('alert').filter({ hasText: 'The recording was replaced before' });
  await expect(notice).toContainText('ACR1, Remark: only true for ACR1');
  expect(office.labels()).toEqual([]);
  await notice.getByRole('button', { name: 'Give up this label' }).click();
  await expect(notice).toHaveCount(0);
  problems.splice(0); // the browser reports the refused requests
});

test('says that the folder of the set is gone, and goes on when it is back', async ({ office }) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await firstSet(anna);
  await open(anna, 'ACR1');
  await value(page, 'VFR').click();
  await saved(page);
  await viewer.tab('Labels');
  const [name] = readdirSync(office.folder);
  const away = join(office.folder, '..', 'away');
  await move(join(office.folder, name!), away);
  await expect(page.getByText('The folder of the set “Rules at day” is no longer there')).toBeVisible();
  await expect(card(page)).toHaveCount(0);
  await move(away, join(office.folder, name!));
  await expect(page.getByRole('button', { name: '1 labelled' })).toBeVisible();
  await expect(value(page, 'VFR')).toHaveAttribute('aria-pressed', 'true');
});

test('says that labels are missing when an older copy of the files takes their place', async ({ office }) => {
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await firstSet(anna);
  await open(anna, 'ACR1');
  await value(page, 'VFR').click();
  await saved(page);
  const older = join(office.folder, '..', 'older');
  cpSync(office.folder, older, { recursive: true });
  await open(anna, 'LOW2');
  await value(page, 'VFR').click();
  await saved(page);
  await viewer.tab('Labels');
  await expect(page.getByRole('button', { name: '2 labelled' })).toBeVisible();
  cpSync(older, office.folder, { recursive: true });
  await expect(page.getByRole('button', { name: '1 labelled' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Problems in the files of this set' })).toContainText(
    '1 line that was here before is missing',
  );
});

test('calculates the values of a plugin again when labels change that it reads', async ({
  office,
  problems,
}) => {
  office.add('labelled');
  await office.kill();
  await office.start();
  const anna = await office.enter('anna');
  const { page, viewer } = anna;
  await firstSet(anna);
  await open(anna, 'ACR1');
  await value(page, 'VFR').click();
  await saved(page);
  await viewer.tab('Filters');
  await page.getByRole('button', { name: 'For training', exact: true }).click();
  await page.getByRole('checkbox', { name: /^yes/ }).check({ timeout: 20_000 });
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await page.getByRole('button', { name: /^For training: yes/ }).click();
  await open(anna, 'LOW2');
  await viewer.tab('Filters');
  await page.getByRole('checkbox', { name: /^yes/ }).check();
  await value(page, 'IFR').click();
  await expect(viewer.count()).toHaveText('2 of 43 flights on the map', { timeout: 20_000 });
  problems.splice(0);
});
