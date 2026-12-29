import { join } from 'node:path';
import type { Page } from '@playwright/test';
import { Downloads, FILES } from './downloads';
import { expect, startServer, tabKey, test as base, ViewerPage, type Server } from './fixtures';
import { WORK } from './paths';

interface Office {
  downloads: Downloads;
  server: Server;
}

/** Each test has a server without any data, and a source of its own for downloads. */
const test = base.extend<{ office: Office; map: ViewerPage }>({
  office: async ({}, use) => {
    const downloads = await Downloads.start();
    const server = await startServer([join(WORK, 'datasets/day')], ['--import-from', FILES], {
      VISUALIZAIR_TEST_DOWNLOADS: downloads.address,
    });
    await use({ downloads, server });
    await server.stop();
    downloads.stop();
  },
  map: async ({ page, office, problems }, use) => {
    void problems;
    await page.goto(office.server.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    await viewer.tab('Airspace');
    await use(viewer);
  },
});

const card = (page: Page) => page.getByRole('complementary', { name: 'Airspaces here' });
const legend = (page: Page) =>
  page.getByRole('region', { name: 'Airspaces', exact: true }).locator('.entries');
const names = (page: Page) => card(page).locator('.names strong');
const set = (page: Page, title: string) => page.locator('.aero-set').filter({ hasText: title });
/** Where nothing flies, inside TESTSTADT CTR and TMA. */
const TOWN: [number, number] = [9.8, 51.12];

/** Where LOW2 flies through both of them. */
const LOW_FLIGHT: [number, number] = [10, 50.9];

async function download(page: Page, country = 'Germany'): Promise<void> {
  await page.getByRole('searchbox', { name: 'Search countries' }).fill(country.slice(0, 5));
  await page.getByRole('checkbox', { name: country }).check();
  await page.getByRole('button', { name: `Download ${country}` }).click();
}

async function choose(page: Page, file: string): Promise<void> {
  await page.getByRole('button', { name: /^Add a file/ }).click();
  const dialog = page.getByRole('dialog', { name: 'Add aeronautical data' });
  await dialog.getByRole('checkbox', { name: new RegExp(`^${file}`) }).check();
  await dialog.getByRole('button', { name: 'Continue' }).click();
}

test('shows the airspaces of a country after four clicks', async ({ page, map, office }) => {
  await expect(page.getByText('not for commercial use')).toBeVisible();
  let open = () => {};
  office.downloads.gate = new Promise((resolve) => (open = resolve));
  await download(page);
  await expect(page.getByRole('progressbar')).toBeVisible();
  open();
  await expect(set(page, 'openAIP Germany')).toContainText('CC BY-NC 4.0');
  await expect(set(page, 'openAIP Germany').getByRole('checkbox')).toBeChecked();
  await expect(set(page, 'openAIP Germany')).toContainText(
    /Airspaces of .* 20\d\d, recording of Fri 1 May 2026\./,
  );
  await expect(legend(page)).toHaveText('ControlledRestricted and military');
  await expect(page.locator('.attribution')).toContainText('Airspaces: openAIP (CC BY-NC 4.0)');
  expect(office.downloads.asked).toContain('/s3.openaip.net/openaip-system-exports/de_asp.geojson');

  // What could not be used is told.
  await set(page, 'openAIP Germany').getByRole('button', { name: 'More about openAIP Germany' }).click();
  await expect(set(page, 'openAIP Germany')).toContainText('1 navaid');
  await page.getByText('Report of the import: 1 could not be used').click();
  await page.getByText('Not used: Without a shape (1)').click();
  await expect(set(page, 'openAIP Germany')).toContainText('KAPUTT');

  // The same is there after a reload.
  await page.waitForTimeout(600);
  await page.reload();
  await map.loaded();
  await expect(legend(page)).toHaveText('ControlledRestricted and military');
  await set(page, 'openAIP Germany').getByRole('button', { name: 'More about openAIP Germany' }).click();
  await set(page, 'openAIP Germany').getByRole('button', { name: 'Remove…' }).click();
  await set(page, 'openAIP Germany').getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(page.getByRole('searchbox', { name: 'Search countries' })).toBeVisible();
  await expect(page.locator('.attribution')).not.toContainText('openAIP');
});

test('names the country that a source does not have', async ({ page, map }) => {
  void map;
  await download(page, 'Albania');
  await expect(page.getByRole('alert')).toContainText('Albania');
  await page.getByRole('searchbox', { name: 'Search countries' }).fill('Atlantis');
  await expect(page.getByText('openAIP has no country with this name.')).toBeVisible();
});

test('can stop a download', async ({ page, map, office }) => {
  void map;
  let open = () => {};
  office.downloads.gate = new Promise((resolve) => (open = resolve));
  await download(page);
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByRole('progressbar')).toHaveCount(0);
  await expect(page.getByRole('alert')).toHaveCount(0);
  open();
  await expect(page.getByRole('searchbox', { name: 'Search countries' })).toBeVisible();
});

test('without a network, files can still be added', async ({ page, problems }) => {
  void problems;
  const server = await startServer([join(WORK, 'datasets/day')], ['--offline', '--import-from', FILES]);
  await page.goto(server.address);
  await new ViewerPage(page).loaded();
  await page.getByRole('tab', { name: 'Airspace' }).click();
  await expect(page.getByText('The server was started with --offline')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Download/ })).toHaveCount(0);
  await choose(page, 'office.xml');
  await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
  await expect(set(page, 'office').getByRole('checkbox')).toBeChecked();
  // The page may still be loading the new airspaces, and would report a server that is gone.
  await page.goto('about:blank');
  await server.stop();
});

test('adds an AIXM file and says what it does not know about it', async ({ page, map }) => {
  await choose(page, 'office.xml');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('AIXM 5.1');
  await expect(dialog.getByRole('row')).toHaveText(['airspaces2']);
  await dialog.getByRole('textbox', { name: 'Title' }).fill('');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(dialog.getByText('Give the data a title.')).toBeVisible();
  await dialog.getByRole('textbox', { name: 'Title' }).fill('Charts of the office');
  await dialog.getByRole('textbox', { name: 'Publisher' }).fill('Chart office');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(dialog).toBeHidden();
  const added = set(page, 'Charts of the office');
  await expect(added.getByRole('checkbox')).toBeChecked();
  await expect(added).toContainText('The licence is not known.');
  await expect(page.locator('.attribution')).toContainText('Airspaces: Chart office (licence not stated)');

  // Only then are they drawn, and can be asked for.
  await expect(page.getByText('2 airspaces on the map')).toBeVisible();
  await map.moved();
  await map.click(11.15, 49.7);
  await expect(names(page)).toHaveText(['POWER STATION']);
  await expect(card(page)).toContainText('Prohibited');
});

test('asks what the numbers of a GeoJSON file mean', async ({ page, map }) => {
  await choose(page, 'noise.geojson');
  const dialog = page.getByRole('dialog');
  const toCheck = dialog.getByRole('region', { name: 'To check' });
  await toCheck.getByLabel('Unit of heights that have none').selectOption('m');
  await toCheck.getByLabel('Heights without a reference are measured from').selectOption('AGL');
  await dialog.getByText('More options for this file').click();
  await dialog.getByLabel('Kind of all other areas').selectOption('protected');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(set(page, 'noise').getByRole('checkbox')).toBeChecked();

  // This kind is not among the usual ones, but whoever adds a file wants to see it.
  await page.getByRole('button', { name: 'Kinds in Restricted and military' }).click();
  await expect(page.getByRole('checkbox', { name: /^Protected/ })).toBeChecked();
  await expect(page.getByText('2 airspaces on the map')).toBeVisible();
  // Both are here, the higher one first.
  await map.moved();
  await map.click(8.9, 51.85);
  await expect(names(page)).toHaveText(['Quiet hills', 'Quiet valley']);
  await expect(card(page).locator('.limits').first()).toContainText('5000 m');
});

test('a file that is added a second time comes back on the map', async ({ page, map }) => {
  await expect(map.count()).toHaveText('43 flights on the map');
  const add = async () => {
    await choose(page, 'noise.geojson');
    await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
    await expect(set(page, 'noise').getByRole('checkbox')).toBeChecked();
  };
  await add();
  await set(page, 'noise').getByRole('checkbox').uncheck();
  await add();
  await expect(set(page, 'noise')).toHaveCount(1);
});

test('shows all airspaces at a place, and the flights through one', async ({ page, map }) => {
  await download(page);
  await expect(page.getByText('3 airspaces on the map')).toBeVisible();
  await map.click(...TOWN);
  await expect(names(page)).toHaveText(['TESTSTADT', 'TESTSTADT']);
  await expect(card(page).locator('.names')).toContainText(['TMA, class C', 'CTR, class D']);

  await card(page)
    .getByRole('button', { name: /CTR, class D/ })
    .click();
  await expect(card(page)).toContainText('daily until sunset');
  await expect(page).toHaveURL(/#/);
  await card(page).getByRole('button', { name: 'Only flights through it' }).click();
  // ACR1 crosses it, too, but 30,000 ft above.
  await expect(map.count()).toContainText('1 of 43 flights on the map');
  await expect(page.getByRole('list', { name: 'Active filters' })).toContainText('Through TESTSTADT');
  expect(await map.flightAt(10, 50)).toBe('LOW2');
  await page.getByRole('button', { name: /^Through TESTSTADT/ }).click();
  await expect(map.count()).toHaveText('43 flights on the map');
  await page.keyboard.press('Escape');
  await expect(card(page)).toHaveCount(0);
});

test('a set that is removed takes the filter by its airspace with it', async ({ page, map }) => {
  await download(page);
  await expect(page.getByText('3 airspaces on the map')).toBeVisible();
  await map.click(...TOWN);
  await card(page)
    .getByRole('button', { name: /CTR, class D/ })
    .click();
  await card(page).getByRole('button', { name: 'Only flights through it' }).click();
  await expect(map.count()).toContainText('1 of 43 flights on the map');
  const germany = set(page, 'openAIP Germany');
  await germany.getByRole('button', { name: 'More about openAIP Germany' }).click();
  await germany.getByRole('button', { name: 'Remove…' }).click();
  await expect(germany).toContainText('The filter by one of its airspaces ends, too.');
  await germany.getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(map.count()).toHaveText('43 flights on the map');
  await expect(page.getByRole('list', { name: 'Active filters' })).toHaveCount(0);
});

test('a filter by an airspace that is gone hides nothing and says so', async ({ page, map, problems }) => {
  await download(page);
  await expect(page.getByText('3 airspaces on the map')).toBeVisible();
  await map.click(...TOWN);
  await card(page)
    .getByRole('button', { name: /CTR, class D/ })
    .click();
  await card(page).getByRole('button', { name: 'Only flights through it' }).click();
  await expect(map.count()).toContainText('1 of 43 flights on the map');
  // Somebody else removes it, for example a second page.
  await page.evaluate(async () => {
    const { sets } = (await (await fetch('/api/aero')).json()) as { sets: { id: string }[] };
    await fetch(`/api/aero/sets/${sets[0]!.id}`, { method: 'DELETE' });
  });
  const chip = page.getByRole('button', { name: /^Through TESTSTADT/ });
  await expect(map.count()).toContainText('43 flights on the map');
  await expect(chip).toHaveAttribute('title', /not known, so it hides nothing/);
  await map.form('Density map');
  await expect(page.getByText('are not known. Remove that filter first.')).toBeVisible();
  await map.run();
  await expect(page.getByText('It cannot run, because the flights in the area')).toBeVisible();
  // The browser reports the refused question.
  problems.length = 0;
});

test('works with the keyboard alone, and puts the focus back', async ({ page, map }) => {
  await page.keyboard.press('a');
  await expect(page.getByText('No airspace is shown in the middle of the map.')).toBeVisible();
  await download(page);
  await expect(page.getByText('3 airspaces on the map')).toBeVisible();
  const labels = page.getByRole('checkbox', { name: 'Names and limits' });
  await labels.focus();
  await page.keyboard.press('a');
  await expect(
    card(page)
      .getByRole('button', { name: /TESTSTADT/ })
      .first(),
  ).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(card(page).getByRole('button', { name: 'Only flights through it' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(card(page)).toHaveCount(0);
  await expect(labels).toBeFocused();
  // From the map it goes back to the map, also with the button of the card.
  await map.click(...TOWN);
  await card(page).getByRole('button', { name: 'Close the airspaces' }).focus();
  await page.keyboard.press('Enter');
  await expect(card(page)).toHaveCount(0);
  await expect(page.locator('.maplibregl-canvas')).toBeFocused();
});

test('a click with the right button shows the airspaces also where a flight is', async ({ page, map }) => {
  await download(page);
  await expect(page.getByText('3 airspaces on the map')).toBeVisible();
  // LOW2 flies here, below the control zone's upper limit.
  const [longitude, latitude] = LOW_FLIGHT;
  expect(await map.flightAt(longitude, latitude)).toBe('LOW2');
  const { x, y } = await map.at(longitude, latitude);
  await page.mouse.click(x, y, { button: 'right' });
  await expect(names(page)).toHaveText(['TESTSTADT', 'TESTSTADT']);
  await expect(map.details()).toHaveCount(0);
});

test('chooses kinds and classes, and follows the altitude band', async ({ page, map }) => {
  await download(page);
  const status = page.getByText(/^\d+ airspaces? on the map/);
  await expect(status).toHaveText('3 airspaces on the map');
  await page.getByRole('button', { name: 'Kinds in Controlled' }).click();
  await page.getByRole('checkbox', { name: /^TMA/ }).uncheck();
  await expect(status).toHaveText('2 airspaces on the map');
  await map.click(...TOWN);
  await expect(names(page)).toHaveText(['TESTSTADT']);
  await page.getByRole('button', { name: 'Usual kinds' }).click();
  await expect(names(page)).toHaveCount(2);

  await page.getByRole('button', { name: 'Class', exact: true }).click();
  await page.getByRole('group', { name: 'Classes' }).getByRole('button', { name: 'D' }).click();
  await expect(status).toHaveText('1 airspace on the map');
  await page.getByRole('button', { name: 'Show all classes' }).click();

  await map.tab('Filters');
  const lowest = page.getByRole('textbox', { name: /^Lowest altitude/ });
  await lowest.fill('20000');
  await lowest.press('Enter');
  await map.tab('Airspace');
  await expect(status).toHaveText('1 airspace on the map, in the altitude band');
});

test('saves the airspaces with a view', async ({ page, map }) => {
  await download(page);
  await page.getByRole('button', { name: 'Class', exact: true }).click();
  await page.getByRole('group', { name: 'Classes' }).getByRole('button', { name: 'D' }).click();
  await map.click(...TOWN);
  // The only one at this place is open at once.
  await card(page).getByRole('button', { name: 'Only flights through it' }).click();
  await expect(map.count()).toContainText('1 of 43 flights on the map');
  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('textbox', { name: 'Name of the new view' }).fill('Zone');
  await page.keyboard.press('Enter');
  await expect(page.getByText('Saved the view “Zone”.')).toBeVisible();
  await page.keyboard.press('Escape');

  await page.getByRole('button', { name: /^Through TESTSTADT/ }).click();
  await page.keyboard.press('Escape');
  await set(page, 'openAIP Germany').getByRole('checkbox').uncheck();
  await expect(legend(page)).toHaveCount(0);

  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('button', { name: /^Zone/ }).click();
  await expect(map.count()).toContainText('1 of 43 flights on the map');
  await expect(set(page, 'openAIP Germany').getByRole('checkbox')).toBeChecked();
  await expect(page.getByText('1 airspace on the map')).toBeVisible();
  await expect(names(page)).toHaveText(['TESTSTADT']);
});

test('finds airspaces and airports with the keyboard', async ({ page, map }) => {
  await download(page);
  await expect(legend(page)).toBeVisible();
  const find = page.getByRole('searchbox', { name: 'Find an airspace or airport' });
  const found = page.getByRole('button', { name: /ED-R 990 HOHES FELD/ });
  // As it stands on the chart.
  await find.fill('edr990');
  await expect(found).toBeVisible();
  await find.fill('hohes feld');
  await expect(found).toBeVisible();
  await page.keyboard.press(tabKey(page));
  await expect(found).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(names(page)).toHaveText(['ED-R 990 HOHES FELD']);
  await expect(card(page).locator('.limits')).toHaveText(/FL ?400.*FL ?300/);
  await page.keyboard.press('Escape');
  await expect(card(page)).toHaveCount(0);

  await find.fill('EDDF');
  await expect(page.getByRole('button', { name: /EDDF.*Frankfurt/ })).toBeVisible();
  const before = await page.locator('.map').screenshot();
  await find.press('Enter');
  await expect(page.getByRole('checkbox', { name: 'Airports' })).toBeChecked();
  await expect(page.locator('.attribution')).toContainText('OurAirports');
  await page.waitForTimeout(1500);
  expect((await page.locator('.map').screenshot()).equals(before)).toBe(false);
  void map;
});

test('warns about a missing licence before a picture is saved, and not in the picture', async ({
  page,
  map,
}) => {
  void map;
  await choose(page, 'office.xml');
  await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
  await expect(set(page, 'office').getByRole('checkbox')).toBeChecked();
  await page.getByRole('button', { name: 'Save the map as a picture' }).click();
  const menu = page.locator('.picture-menu');
  await expect(menu).toContainText(/office: The licence is not known\./);
  // All of it can be read.
  expect(await menu.evaluate((box) => box.scrollWidth - box.clientWidth)).toBeLessThanOrEqual(0);
});

test('names the airspaces and their source in a saved picture', async ({ page, office }) => {
  // What is written into the picture, which nobody can read from its pixels here.
  await page.addInitScript(() => {
    const written: string[] = [];
    Object.assign(window, { written });
    const { fillText } = CanvasRenderingContext2D.prototype;
    CanvasRenderingContext2D.prototype.fillText = function (text, ...place) {
      written.push(text);
      fillText.call(this, text, ...place);
    };
  });
  await page.goto(office.server.address);
  const viewer = new ViewerPage(page);
  await viewer.loaded();
  await viewer.tab('Airspace');
  await download(page);
  await expect(legend(page)).toBeVisible();
  await page.getByRole('button', { name: 'Save the map as a picture' }).click();
  const saved = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await saved;
  const written = await page.evaluate(() => (window as unknown as { written: string[] }).written.join(' '));
  expect(written).toContain('openAIP (CC BY-NC 4.0)');
  expect(written).toContain('Restricted and military');
  expect(written).toMatch(/openAIP Germany: Airspaces of .* 20\d\d, recording of Fri 1 May 2026/);
});
