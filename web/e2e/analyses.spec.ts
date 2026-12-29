import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import type { Page } from '@playwright/test';
import { addPlugin, expect, startServer, test, ViewerPage } from './fixtures';
import { PYTHON, remove, REPOSITORY, WORK } from './paths';

const search = (page: Page) => page.getByRole('searchbox', { name: 'Search flights' });
const change = (file: string, from: string, to: string) => {
  const text = readFileSync(file, 'utf8');
  expect(text).toContain(from);
  writeFileSync(file, text.replace(from, to));
};

test('shows a density map after three clicks', async ({ page, viewer }) => {
  await page.getByRole('tab', { name: 'Analyses' }).click();
  await page.getByRole('button', { name: /^Density map/ }).click();
  await expect(page.getByText('Uses the whole recording: 43 flights.')).toBeVisible();
  await page.getByRole('button', { name: 'Run', exact: true }).click();

  const card = viewer.result('Density map');
  await expect(card.getByRole('list', { name: 'On the map' })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('region', { name: /^Colours of/ })).toContainText('min/km²');
  // The hexagons cover the tracks, so these make room.
  await expect(page.getByText('Tracks are hidden')).toBeVisible();

  const { x, y } = await viewer.at(9, 51);
  await page.mouse.move(x + 60, y + 60);
  await page.mouse.move(x, y);
  const label = page.locator('.result-label');
  await expect(label).toContainText('min/km²');
  await expect(label).toContainText('Flights');

  await card.getByRole('button', { name: /^Hide / }).click();
  await page.mouse.move(x + 3, y);
  await expect(label).toHaveCount(0);
  await expect(page.getByRole('region', { name: /^Colours of/ })).toHaveCount(0);
  await card.getByRole('button', { name: 'Close Density map' }).click();
  await expect(card).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^Density map/ })).toBeVisible();
});

test('runs again with other parameters', async ({ page, viewer }) => {
  await viewer.form('Density map');
  await viewer.run();
  const card = viewer.result('Density map');
  const width = card.locator('.tiles > div').filter({ hasText: 'Cell width' }).locator('dd');
  await expect(width).toHaveText(/km$/, { timeout: 20_000 });
  const before = await width.textContent();
  await card.getByRole('button', { name: 'Change' }).click();
  await card.getByLabel('Measure').selectOption('flights');
  await card.getByLabel('Cell width').selectOption('20 km');
  await viewer.run();
  await expect(card.locator('.settings')).toContainText('Measure: flights · Cell width: 20 km');
  await expect(width).not.toHaveText(before!, { timeout: 20_000 });
  await expect(page.getByRole('region', { name: /^Colours of/ })).not.toContainText('min/km²');
});

test('says when the filters have changed, and follows them if asked', async ({ page, viewer }) => {
  await viewer.form('Density map');
  await viewer.run();
  const card = viewer.result('Density map');
  await expect(card.locator('.basis')).toHaveText('43 flights', { timeout: 20_000 });
  await search(page).fill('low');
  await expect(card).toContainText('Filters or plugin changed.');
  await expect(card.locator('.basis')).toHaveText('43 flights');
  await card.getByRole('button', { name: 'Run again' }).click();
  await expect(card.locator('.basis')).toHaveText('1 flight; “low”', { timeout: 20_000 });
  await expect(card).not.toContainText('Filters or plugin changed.');

  await card.getByRole('checkbox', { name: 'Keep up to date with the filters' }).check();
  await search(page).fill('');
  await expect(card.locator('.basis')).toHaveText('43 flights', { timeout: 20_000 });
  const start = page.getByRole('textbox', { name: 'Start of the time window' });
  await start.fill('13:00');
  await start.press('Enter');
  await expect(card.locator('.basis')).toContainText('13:00 to 22:37', { timeout: 20_000 });
});

test('shows the place of a row on the map', async ({ page, viewer }) => {
  await viewer.form('Density map');
  await viewer.run();
  const card = viewer.result('Density map');
  await expect(card).toContainText('Choose a row to see it on the map.', { timeout: 20_000 });
  const row = card.getByRole('row').nth(1);
  const longitude = (await row.getByRole('gridcell').nth(-2).textContent())!;
  await row.click();
  await expect(row).toHaveAttribute('aria-selected', 'true');
  // It went there, and near enough to see the cell.
  const map = (await page.locator('.map').boundingBox())!;
  const left = (await page.locator('.sidebar').boundingBox())!.width;
  const top = (await page.locator('.topbar').boundingBox())!.height;
  const label = page.locator('.result-label');
  await expect(async () => {
    await page.mouse.move(map.x + left + 30, map.y + map.height / 2);
    const bottom = (await page.locator('.timeline').boundingBox())!.y;
    await page.mouse.move((left + map.x + map.width) / 2, (top + bottom) / 2);
    await expect(label).toContainText(longitude, { timeout: 500 });
  }).toPass({ timeout: 10_000 });
  await row.click();
  await expect(row).toHaveAttribute('aria-selected', 'false');
});

test('can be used with the keyboard alone', async ({ page, viewer }) => {
  await viewer.form('Density map');
  await expect(page.getByRole('heading', { name: 'Density map' })).toBeFocused();
  await page.getByRole('button', { name: 'Run', exact: true }).press('Enter');
  await expect(page.getByRole('heading', { name: 'Density map' })).toBeFocused();
  const card = viewer.result('Density map');
  const opener = card.getByRole('button', { name: /^Open the table .* below the map$/ }).first();
  await opener.press('Enter', { timeout: 20_000 });
  const drawer = page.locator('.drawer');
  await expect(drawer).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await expect(opener).toBeFocused();
  await card.getByRole('button', { name: 'Close Density map' }).press('Enter');
  await expect(page.getByRole('button', { name: /^Arrivals and departures/ })).toBeVisible();
  await expect(page.locator('.analyses button').first()).toBeFocused();
});

test('warns before it saves a picture of a result with other filters', async ({ page, viewer }) => {
  await viewer.form('Density map');
  await viewer.run();
  await expect(viewer.result('Density map').locator('.basis')).toHaveText('43 flights', { timeout: 20_000 });
  const open = page.getByRole('button', { name: 'Save the map as a picture' });
  const menu = page.getByRole('dialog', { name: 'Save the map as a picture' });
  await open.click();
  await expect(menu).not.toContainText('have changed');
  await page.keyboard.press('Escape');
  await search(page).fill('low');
  await open.click();
  await expect(menu).toContainText('Density map: filters or plugin have changed.');
  await menu.getByRole('button', { name: 'Run again' }).click();
  await expect(menu).not.toContainText('have changed', { timeout: 20_000 });
  const download = page.waitForEvent('download');
  await menu.getByRole('button', { name: 'Save' }).click();
  expect((await download).suggestedFilename()).toMatch(/\.png$/);
});

test('explains the colours that a result gives to the tracks', async ({ page, viewer, server }) => {
  addPlugin(server);
  await viewer.form('High flights');
  await viewer.run();
  const legend = page.getByRole('region', { name: 'Legend', exact: true });
  await expect(legend).toContainText('Altitude');
  const show = viewer.result('High flights').getByRole('button', { name: 'Show Top of the flight' });
  await show.click({ timeout: 20_000 });
  await expect(legend).toContainText('Coloured by Top of the flight');
  await expect(legend.locator('.ramp')).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Colours of Top of the flight: Top' })).toContainText('ft');
});

test('shows the flights of an airport, and all again', async ({ page, viewer }) => {
  await page.getByRole('button', { name: 'Open another one' }).click();
  await page.getByRole('button', { name: /landings/ }).click();
  await expect(viewer.count()).toHaveText('9 flights on the map');
  await viewer.form('Arrivals and departures');
  await viewer.run();
  const card = viewer.result('Arrivals and departures');
  const munich = card.getByRole('row').filter({ hasText: 'EDDM' }).first();
  await munich.click({ timeout: 20_000 });
  const chips = page.getByRole('list', { name: 'Active filters' });
  await expect(chips).toContainText('EDDM: Movements · 7 flights');
  await expect(viewer.count()).toHaveText('7 of 9 flights on the map');
  await expect(munich).toHaveAttribute('aria-selected', 'true');
  // A chosen row is a filter for the map. The table it comes from stays right.
  await expect(card).not.toContainText('Filters or plugin changed.');
  await chips.getByRole('button').click();
  await expect(viewer.count()).toHaveText('9 flights on the map');
  await expect(munich).toHaveAttribute('aria-selected', 'false');

  await card.getByRole('button', { name: 'Open the table Airports below the map' }).click();
  const large = page.getByRole('region', { name: 'Airports', exact: true });
  await large.getByRole('columnheader', { name: 'Airport', exact: true }).getByRole('button').click();
  await expect(large.getByRole('row').nth(1)).toContainText('EDDF');
  await large.getByRole('columnheader', { name: 'Airport', exact: true }).getByRole('button').click();
  await expect(large.getByRole('row').nth(1)).toContainText('EDDM');
  const download = page.waitForEvent('download');
  await large.getByRole('button', { name: 'Save the table' }).click();
  await page.getByRole('link', { name: /CSV/ }).click();
  expect(readFileSync(await (await download).path(), 'utf8')).toContain('EDDH');
  // Where the numbers come from has no place in a CSV file, so it can be saved beside it.
  const source = page.waitForEvent('download');
  await large.getByRole('button', { name: 'Save the table' }).click();
  await page.getByRole('button', { name: 'Source and licence, as text' }).click();
  expect((await source).suggestedFilename()).toBe('Arrivals and departures airports source.txt');
  expect(readFileSync(await (await source).path(), 'utf8')).toContain(
    'Source: Invented flights\nLicence: CC0-1.0',
  );
  await large.getByRole('button', { name: 'Close' }).click();
  await expect(large).toHaveCount(0);
});

test('checks the parameters of a plugin before it runs', async ({ page, viewer, server }) => {
  addPlugin(server);
  await viewer.form('High flights');
  const height = page.getByRole('textbox', { name: /^Highest altitude/ });
  await height.fill('70000');
  // Slowly, as a person does it: nothing may move the button away from under the pointer.
  await page.getByRole('button', { name: 'Run', exact: true }).click({ delay: 150 });
  await expect(page.getByText('Has to be 0 to 60000.')).toBeVisible();
  await expect(height).toBeFocused();
  await height.fill('0,5');
  await expect(page.getByText('Write decimals with a point, as in 0.5.')).toBeVisible();
  await page.getByRole('button', { name: 'Reset' }).click();
  await expect(height).toHaveValue('1000');
  await height.fill('9000');
  await page.getByLabel('Order').selectOption('the highest flights first');
  await viewer.run();
  const card = viewer.result('High flights');
  await expect(card.locator('.settings')).toContainText('9000 ft', { timeout: 20_000 });
  await expect(card.getByRole('row').nth(1)).toContainText('39,500');
  // One chart works and one has a mistake that only the page can find. Neither harms the other or the page.
  await expect(card.locator('figure').nth(0).locator('svg.marks')).toBeVisible();
  await expect(card.locator('figure').nth(1)).toContainText('This chart cannot be drawn.');
  // The page is dark, but paper is white.
  const download = page.waitForEvent('download');
  await card.getByRole('button', { name: 'Save the chart' }).click();
  await page.getByRole('button', { name: /^SVG/ }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe('High flights By hour.svg');
  const drawing = readFileSync(await file.path(), 'utf8');
  expect(drawing).toMatch(/^<svg.*fill="#ffffff"/s);
  // A paper has to name them.
  expect(drawing.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ')).toContain(
    'Data: Invented flights (CC0-1.0).',
  );
});

test('draws a layer of a plugin, shows its panel, and takes new versions of both', async ({
  page,
  viewer,
  server,
}) => {
  const folder = addPlugin(server);
  await viewer.form('High flights');
  await viewer.run();
  const card = viewer.result('High flights');
  await expect(card.locator('.tiles')).toContainText('first', { timeout: 20_000 });
  const middle = await viewer.at(10, 51);
  await expect.poll(() => colour(page, middle)).toEqual([255, 0, 255]);

  await page.getByRole('button', { name: 'Another analysis' }).click();
  await page.getByRole('button', { name: /^Counter/ }).click();
  const panel = page.getByRole('region', { name: 'Counter' });
  await expect(panel).toContainText('First panel: 43 flights');
  await search(page).fill('acr1');
  await expect(panel).toContainText('First panel: 1 flight');

  change(join(folder, 'web/index.js'), 'First panel', 'Second panel');
  await expect(panel).toContainText('Second panel: 1 flight', { timeout: 15_000 });
  change(join(folder, 'web/index.js'), '[255, 0, 255]', '[0, 255, 0]');
  await expect.poll(() => colour(page, middle), { timeout: 15_000 }).toEqual([0, 255, 0]);

  await card.getByRole('button', { name: 'Run again' }).click();
  await expect(card.locator('.basis')).toHaveText('1 flight; “acr1”', { timeout: 20_000 });
  await expect(card).not.toContainText('Filters or plugin changed.');
  change(join(folder, 'plugin.py'), '"first"', '"second"');
  await expect(card).toContainText('Filters or plugin changed.', { timeout: 15_000 });
  await card.getByRole('button', { name: 'Run again' }).click();
  await expect(card.locator('.tiles')).toContainText('second', { timeout: 20_000 });

  await panel.getByRole('button', { name: 'Close Counter' }).click();
  await expect(panel).toHaveCount(0);
});

test('keeps the tracks if a layer of a plugin fails at its very end', async ({
  page,
  viewer,
  server,
  problems,
}) => {
  const folder = addPlugin(server);
  change(
    join(folder, 'web/index.js'),
    'new ScatterplotLayer(',
    'new (class extends ScatterplotLayer { finalizeState() { throw new Error("no end"); } })(',
  );
  await viewer.form('High flights');
  await viewer.run();
  const card = viewer.result('High flights');
  const middle = await viewer.at(10, 51);
  await expect.poll(() => colour(page, middle), { timeout: 20_000 }).toEqual([255, 0, 255]);
  await card.getByRole('button', { name: 'Close High flights' }).click();
  await expect(page.getByRole('list', { name: 'Problems of plugins' })).toContainText('no end');
  await expect(page.getByText(/could not be drawn|had to stop/)).toHaveCount(0);
  expect(await viewer.flightAt(9, 51)).toBe('ACR1');
  problems.length = 0; // the report for the author in the console
});

test('shows mistakes in a plugin with their line, until they are repaired', async ({
  page,
  viewer,
  server,
}) => {
  const folder = addPlugin(server);
  await viewer.form('High flights');
  change(join(folder, 'plugin.py'), 'title="Lab")', 'title="Lab"');
  await viewer.tab('Analyses');
  const problems = page.getByRole('list', { name: 'Problems of plugins' });
  await expect(problems).toContainText('plugin.py, line 9', { timeout: 15_000 });
  await problems.getByText('Details').click();
  await expect(problems.locator('pre')).toContainText('SyntaxError');
  // The rest goes on.
  await expect(page.getByRole('button', { name: /^Density map/ })).toBeVisible();
  // Its filters are gone, too, so it is said there as well.
  await viewer.tab('Filters');
  await expect(problems).toContainText('plugin.py, line 9');
  await viewer.tab('Analyses');

  addPlugin(server);
  await expect(problems).toHaveCount(0, { timeout: 15_000 });
  change(join(folder, 'plugin.py'), 'facts={"Flights": len(found)', 'facts={"Flights": len(fund)');
  await page.waitForTimeout(1500);
  await viewer.form('High flights');
  await viewer.run();
  const card = viewer.result('High flights');
  await expect(card.getByRole('alert')).toContainText('fund', { timeout: 20_000 });
  await expect(card.getByRole('alert')).toContainText(/line \d+/);
});

test('shows what a notebook sends, also if it is only a table', async ({ page, viewer, server }) => {
  await viewer.tab('Flights');
  await page.getByRole('button', { name: 'Side panel' }).click();
  await expect(page.getByRole('tab', { name: 'Flights' })).toHaveCount(0);
  const code = `
import sys
import visualizair as vz

plugin = vz.Plugin(id="notebook", api=1, title="Notebook")

@plugin.analysis(id="longest", title="The longest flights")
def longest(ctx):
    sql = "SELECT flight_id, callsign FROM scoped_flights ORDER BY distance_km DESC LIMIT 5"
    return vz.Result(tables=[ctx.table("longest", sql)])

vz.run(longest, vz.open(sys.argv[1])).show()
`;
  const settings = dirname(server.style);
  execFileSync(PYTHON, ['-c', code, join(WORK, 'datasets/day')], {
    env: { ...process.env, XDG_DATA_HOME: settings, XDG_CACHE_HOME: settings, LOCALAPPDATA: settings },
  });
  const card = viewer.result('The longest flights');
  await expect(card.locator('.basis')).toHaveText('43 flights', { timeout: 20_000 });
  await expect(card).toContainText('5 rows');
  // Only the notebook has the code.
  await expect(card.getByRole('checkbox', { name: 'Keep up to date with the filters' })).toHaveCount(0);
});

test('says that a result of a notebook has filters of its own', async ({ page, viewer, server }) => {
  const settings = dirname(server.style);
  const code = `
import sys
import visualizair as vz

vz.run("density.map", vz.open(sys.argv[1]), scope=vz.Scope(where="callsign = 'LOW2'")).show()
`;
  execFileSync(PYTHON, ['-c', code, join(WORK, 'datasets/day')], {
    env: { ...process.env, XDG_DATA_HOME: settings, XDG_CACHE_HOME: settings, LOCALAPPDATA: settings },
  });
  const card = viewer.result('Density map');
  await expect(card.locator('.basis')).toHaveText("1 flight, only callsign = 'LOW2'", { timeout: 20_000 });
  await expect(card).toContainText('From a notebook, with its own filters.');
  await card.getByRole('button', { name: 'Run with the filters of the page' }).click();
  await expect(card.locator('.basis')).toHaveText('43 flights', { timeout: 20_000 });
  await expect(page.locator('.stale')).toHaveCount(0);
});

test('cancels a calculation', async ({ page, viewer, server }) => {
  addPlugin(server);
  await viewer.form('Long calculation');
  await viewer.run();
  const card = viewer.result('Long calculation');
  await expect(card).toContainText('Taking time', { timeout: 20_000 });
  await card.getByRole('button', { name: 'Cancel' }).click();
  await expect(card).toHaveCount(0);
  // The next one does not have to wait for it.
  await viewer.form('High flights');
  await viewer.run();
  await expect(viewer.result('High flights').locator('.tiles')).toContainText('first', { timeout: 20_000 });
  await expect(page.locator('.job')).toHaveCount(0);
});

test('saves a view with an analysis', async ({ page, viewer }) => {
  await viewer.form('Density map');
  await page.getByLabel('Cell width').selectOption('10 km');
  await viewer.run();
  const card = viewer.result('Density map');
  await expect(card.getByRole('list', { name: 'On the map' })).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: 'Saved views' }).click();
  const name = page.getByRole('textbox', { name: 'Name of the new view' });
  await name.fill('Where traffic is');
  await name.press('Enter');
  await expect(page.getByText('Saved the view “Where traffic is”.')).toBeVisible();
  await page.keyboard.press('Escape');
  await card.getByRole('button', { name: 'Close Density map' }).click();
  await expect(card).toHaveCount(0);

  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('button', { name: /^Where traffic is/ }).click();
  await expect(card.locator('.settings')).toContainText('Cell width: 10 km');
  await expect(card.getByRole('list', { name: 'On the map' })).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('button', { name: /^Delete the view/ }).click();
});

test('imports a file from the page, with a question about a unit', async ({ page, problems }) => {
  const folder = mkdtempSync(join(tmpdir(), 'visualizair-import-'));
  const incoming = join(WORK, 'incoming');
  const server = await startServer([folder], ['--import-from', incoming]);
  try {
    await page.goto(server.address);
    await page.getByRole('button', { name: 'Choose files…' }).click();
    const dialog = page.getByRole('dialog', { name: 'Import a recording' });
    const path = dialog.getByRole('textbox', { name: 'Path of a folder or file' });
    await path.fill(REPOSITORY);
    await path.press('Enter');
    await expect(dialog.getByRole('alert')).toContainText(`${REPOSITORY} cannot be used`);
    problems.length = 0; // the refusal, which the browser reports as well
    await path.fill(incoming);
    await path.press('Enter');
    await expect(dialog.getByRole('checkbox', { name: /receiver\.csv/ })).not.toBeChecked();
    // "Copy as path" in the Explorer of Windows adds the quotation marks.
    await path.fill(`"${join(incoming, 'receiver.csv')}"`);
    await path.press('Enter');
    await expect(dialog.getByRole('checkbox', { name: /receiver\.csv/ })).toBeChecked();
    problems.length = 0; // it is no folder, which the page only learns by asking
    await dialog.getByRole('button', { name: 'Continue' }).click();

    await expect(dialog).toContainText("Which unit has 'alt'?");
    await expect(dialog.getByRole('textbox', { name: 'Name' })).toHaveValue('receiver');
    await dialog.getByRole('button', { name: 'Import' }).click();
    await expect(dialog).toContainText('Answer the questions first.');
    await dialog.getByLabel(/^Which unit has 'alt'/).selectOption('m');
    await dialog.getByRole('textbox', { name: 'Source' }).fill('My receiver');
    await dialog.getByRole('button', { name: 'Import' }).click();

    await expect(dialog).toBeHidden({ timeout: 20_000 });
    const viewer = new ViewerPage(page);
    await expect(viewer.count()).toHaveText('3 flights on the map');
    await expect(page.locator('.attribution')).toContainText('My receiver');
    // 3,980 m, and not 3,980 ft.
    await viewer.tab('Flights');
    await expect(viewer.row('IMP0')).toContainText('13,05');

    // A column with a name that nobody can guess.
    await page.getByRole('button', { name: 'Open another one' }).click();
    await page.getByRole('button', { name: /^Import/ }).click();
    await dialog.getByRole('checkbox', { name: /odd\.csv/ }).check();
    await dialog.getByRole('button', { name: 'Continue' }).click();
    await expect(dialog).toContainText('No altitude (barometric) was found.');
    const column = dialog.getByRole('row').filter({ hasText: 'XH' });
    await column.getByLabel('Meaning').selectOption('altitude');
    await dialog.getByRole('button', { name: 'Import' }).click();
    await dialog.getByLabel(/^Which unit has 'XH'/).selectOption('ft');
    await expect(column.getByLabel('Unit')).toHaveValue('ft');
    await dialog.getByRole('button', { name: 'Import' }).click();
    await expect(dialog).toBeHidden({ timeout: 20_000 });
    await expect(viewer.row('IMP0')).toContainText('3,980');

    // The same name again is refused until somebody says that it shall be replaced.
    await page.getByRole('button', { name: 'Open another one' }).click();
    await page.getByRole('button', { name: /^Import/ }).click();
    await dialog.getByRole('checkbox', { name: /receiver\.csv/ }).check();
    await dialog.getByRole('button', { name: 'Continue' }).click();
    await dialog.getByLabel(/^Which unit has 'alt'/).selectOption('ft');
    await dialog.getByRole('button', { name: 'Import' }).click();
    await expect(dialog).toContainText('There is a dataset with this name already.');
    await dialog.getByRole('checkbox', { name: 'Replace the dataset with this name' }).check();
    await dialog.getByRole('button', { name: 'Import' }).click();
    await expect(dialog).toBeHidden({ timeout: 20_000 });
    await expect(viewer.row('IMP0')).toContainText('3,980');
  } finally {
    await server.stop();
    remove(folder);
  }
});

/** What the page shows at one place of the screen. */
async function colour(page: Page, { x, y }: { x: number; y: number }): Promise<number[]> {
  const shot = await page.screenshot({ clip: { x: Math.round(x), y: Math.round(y), width: 1, height: 1 } });
  // Not by its address: the page may only load what the server sends.
  return page.evaluate(
    async (bytes) => {
      const bitmap = await createImageBitmap(new Blob([new Uint8Array(bytes)], { type: 'image/png' }));
      const context = new OffscreenCanvas(1, 1).getContext('2d')!;
      context.drawImage(bitmap, 0, 0);
      return [...context.getImageData(0, 0, 1, 1).data.slice(0, 3)];
    },
    [...shot],
  );
}
