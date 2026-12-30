import { join } from 'node:path';
import type { Page } from '@playwright/test';
import { FILES } from './downloads';
import { expect, startServer, test as base, ViewerPage, type Server } from './fixtures';
import { WORK } from './paths';

/** Each test has a server without any data. The files are invented, and nothing flies where their lines are. */
const test = base.extend<{ empty: Server; map: ViewerPage }>({
  empty: async ({}, use) => {
    const server = await startServer([join(WORK, 'datasets/day')], ['--offline', '--import-from', FILES]);
    await use(server);
    await server.stop();
  },
  map: async ({ page, empty, problems }, use) => {
    void problems;
    await page.goto(empty.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    await viewer.tab('Airspace');
    await use(viewer);
  },
});

const card = (page: Page) => page.getByRole('complementary', { name: 'Procedures here' });
const airspaces = (page: Page) => page.getByRole('complementary', { name: 'Airspaces here' });
const names = (page: Page) => card(page).locator('.names strong');
const steps = (page: Page) => card(page).locator('.way li');
const set = (page: Page, title: string) => page.locator('.aero-set').filter({ hasText: title });
const status = (page: Page) => page.getByText(/^\d+ procedures? on the map$/);
const legend = (page: Page, name: string) =>
  page.getByRole('region', { name, exact: true }).locator('.entries');
const list = (page: Page) => page.getByRole('list', { name: 'Procedures by airport' });
const dialog = (page: Page) => page.getByRole('dialog');

/** On the departure NORTH 1A, on its way to the north. */
const DEPARTURE: [number, number] = [10.95, 50.5];
/** On the corner of the departure ENDE 1A, where the estimated turn does not lead along. */
const CORNER: [number, number] = [10.7, 50.202];

/** On the way back of the holding pattern of WARTE 1A, which is nowhere in the file, and between it and the inbound track. */
const OUTBOUND: [number, number] = [11.148, 50.2504];
const WITHIN_HOLD: [number, number] = [11.148, 50.2195];

/** On the route of the drawn file, outside of its zone. */
const ROUTE: [number, number] = [8.9, 51.7];
/** On the same route, and in the zone. */
const ROUTE_IN_ZONE: [number, number] = [8.9, 51.58];

/** The reporting point at the northern end of it. */
const NOVEMBER: [number, number] = [8.9, 51.8];

async function choose(page: Page, file: string): Promise<void> {
  await dialog(page)
    .getByRole('checkbox', { name: new RegExp(`^${file}`) })
    .check();
  await dialog(page).getByRole('button', { name: 'Continue' }).click();
}

async function add(page: Page, file: string, title: string): Promise<void> {
  await page.getByRole('button', { name: /^Add a file/ }).click();
  await choose(page, file);
  await dialog(page).getByRole('button', { name: 'Add', exact: true }).click();
  await expect(set(page, title).getByRole('checkbox')).toBeChecked();
}

test('shows the departures, arrivals and approaches of an AIXM file', async ({ page, map }) => {
  await page.getByRole('button', { name: /^Add a file/ }).click();
  await choose(page, 'procedures.xml');
  await expect(dialog(page).getByRole('row')).toContainText([
    /departure routes \(SID\)\s*2/,
    /arrival routes \(STAR\)\s*1/,
    /approach procedures\s*1/,
  ]);
  await dialog(page).getByRole('button', { name: 'Add', exact: true }).click();
  await expect(set(page, 'procedures').getByRole('checkbox')).toBeChecked();
  // Approaches are many around each airport, so they are not shown by themselves.
  await expect(status(page)).toHaveText('2 procedures on the map');
  await expect(legend(page, 'Procedures')).toHaveText('Departures (SID)Arrivals (STAR)');
  await expect(page.getByText(/^1 more has no usable coordinates in the data/)).toBeVisible();
  await page.getByRole('checkbox', { name: /^Approaches/ }).check();
  await expect(status(page)).toHaveText('3 procedures on the map');

  await map.moved();
  await map.click(...DEPARTURE);
  await expect(names(page)).toHaveText(['NORTH 1A']);
  await expect(card(page)).toContainText('SID, XXAA, runway 09');
  // The only one at this place is open at once.
  await expect(steps(page)).toContainText([/at or above 1000 ft MSL/, /NORTH.*FL 100.*max 220 kt/]);
  await expect(card(page)).toContainText('Climb straight ahead to 1000 ft, then left to NORTH.');
  await page.keyboard.press('Escape');
  await expect(card(page)).toHaveCount(0);

  // A second way to hide all of them is in the legend.
  await page.getByRole('button', { name: 'Hide the procedures' }).click();
  await map.click(...DEPARTURE);
  await expect(card(page)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Show procedures' })).toBeVisible();
});

test('finds a procedure by its airport, runway, name and fix', async ({ page, map }) => {
  await add(page, 'procedures.xml', 'procedures');
  // The only airport is open, and so are its few procedures.
  await expect(list(page).getByRole('button', { name: /^XXAA/ })).toHaveAttribute('aria-expanded', 'true');
  await expect(list(page).getByRole('button', { name: /NORTH 2B/ })).toContainText('text only');

  await list(page).getByRole('button', { name: '27', exact: true }).click();
  await expect(status(page)).toHaveText('0 procedures on the map');
  await expect(list(page).getByRole('button', { name: /NORTH 1A/ })).toHaveCount(0);
  await map.moved();
  await map.click(...DEPARTURE);
  await expect(card(page)).toHaveCount(0);
  await page.getByRole('button', { name: 'All airports' }).click();
  await expect(status(page)).toHaveText('2 procedures on the map');

  const search = page.getByRole('searchbox', { name: 'Search procedures by airport, name or fix' });
  await search.fill('mitte');
  await expect(list(page).locator('.procedure-entry')).toHaveText([/SOUTH 3C/]);
  await list(page)
    .getByRole('button', { name: /SOUTH 3C/ })
    .click();
  await expect(names(page)).toHaveText(['SOUTH 3C']);
  await expect(steps(page)).toContainText([/SOUTH.*at or above FL 120/, /MITTE.*at or above 4000 ft MSL/]);

  // Of one that is published in words, one can read them.
  await search.fill('north2b');
  await list(page)
    .getByRole('button', { name: /NORTH 2B/ })
    .click();
  await expect(card(page)).toContainText('Published in words only, so it is not on the map');
  await expect(card(page)).toContainText('Climb straight ahead to 1500 ft, then right to NORTH.');
});

test('estimates the turn at a fly-by point, and none at a fly-over point', async ({ page, map }) => {
  await add(page, 'procedures.xml', 'procedures');
  await expect(legend(page, 'Procedures')).not.toContainText('Estimated turn');
  await add(page, 'turns.xml', 'turns');
  await expect(status(page)).toHaveText('3 procedures on the map');
  await expect(legend(page, 'Procedures')).toContainText('Estimated turn (dotted: published)');

  await page.getByRole('searchbox', { name: 'Search procedures by airport, name or fix' }).fill('ende');
  await list(page)
    .getByRole('button', { name: /ENDE 1A/ })
    .click();
  await expect(steps(page)).toContainText([
    /START.*fly-by$/,
    /ECKE.*max 210 kt.*fly-byturn estimated at 210 kt$/,
    /KREIS.*fly-over$/,
    /ENDE.*fly-by$/,
  ]);
  await expect(card(page)).toContainText('Estimated turns use 3° per second at 250 kt');
  await map.moved();
  await page.keyboard.press('Escape');
  await expect(card(page)).toHaveCount(0);
  // What is published stays on the map, and can be asked.
  await map.click(...CORNER);
  await expect(names(page)).toHaveText(['ENDE 1A']);
});

test('shows a holding pattern once around, and says how large it is drawn', async ({ page, map }) => {
  await add(page, 'turns.xml', 'turns');
  await expect(legend(page, 'Procedures')).not.toContainText('Holding pattern');
  await set(page, 'turns').getByRole('checkbox').uncheck();
  await add(page, 'holds.xml', 'holds');
  await expect(status(page)).toHaveText('1 procedure on the map');
  await expect(legend(page, 'Procedures')).toContainText('Holding pattern (size estimated)');
  // The camera moves to a new set, and these places are near its edge.
  await list(page)
    .getByRole('button', { name: /WARTE 1A/ })
    .click();
  await expect(steps(page)).toContainText([
    /OSTEN/,
    // The way goes on after the hold, for all that do not have to wait.
    /WARTE.*turn estimated at 250 kt$/,
    /WARTE.*holding pattern: right turns, 1 min, max 220 ktdrawn at 220 kt$/,
    /ZIEL/,
  ]);
  await expect(card(page)).toContainText('The size of a holding pattern is estimated');
  await page.keyboard.press('Escape');
  await expect(card(page)).toHaveCount(0);
  await map.moved();
  await map.click(...WITHIN_HOLD);
  await expect(card(page)).toHaveCount(0);
  await map.click(...OUTBOUND);
  await expect(names(page)).toHaveText(['WARTE 1A']);
});

test('names the procedure under the pointer', async ({ page, map }) => {
  await add(page, 'procedures.xml', 'procedures');
  await expect(status(page)).toHaveText('2 procedures on the map');
  await map.moved();
  const { x, y } = await map.at(...DEPARTURE);
  await expect(async () => {
    await page.mouse.move(x + 40, y);
    await page.mouse.move(x, y);
    await expect(page.locator('.procedure-label')).toContainText('NORTH 1A', { timeout: 1000 });
  }).toPass();
  await page.mouse.move(x + 60, y);
  await expect(page.locator('.procedure-label')).toHaveCount(0);
});

test('shows routes, reporting points and areas that somebody has drawn', async ({ page, map }) => {
  await page.getByRole('button', { name: /^Add a file/ }).click();
  await expect(dialog(page)).toContainText('that you have drawn yourself');
  await choose(page, 'routes.geojson');
  await expect(dialog(page).getByRole('row')).toHaveText(['areas1', 'routes and other lines1', 'points3']);
  await dialog(page).getByRole('button', { name: 'Add', exact: true }).click();
  await expect(set(page, 'routes').getByRole('checkbox')).toBeChecked();
  await expect(status(page)).toHaveText('1 procedure on the map');
  await expect(legend(page, 'Procedures')).toHaveText('VFR routes');
  await expect(legend(page, 'Airspaces')).toHaveText('Radio or transponder');
  await expect(page.getByRole('checkbox', { name: 'Points' })).toBeChecked();

  // What somebody has drawn is small on the map of a whole country, so the map goes nearer.
  const [from, to] = [await map.at(...ROUTE), await map.at(...NOVEMBER)];
  await map.moved();
  const [near, end] = [await map.at(...ROUTE), await map.at(...NOVEMBER)];
  expect(near.y - end.y).toBeGreaterThan(1.2 * (from.y - to.y));
  await map.click(...ROUTE);
  await expect(names(page)).toHaveText(['Feldheim north']);
  // The reporting points give the corners of the line their names.
  await expect(steps(page)).toContainText([
    /WHISKEY/,
    /NOVEMBER.*at or below 2000 ft MSL/,
    /End of the line/,
  ]);
  await expect(card(page)).toContainText('Not over the town');

  // Where a route leads through an area, one card leads to the other.
  await map.click(...ROUTE_IN_ZONE);
  await card(page).getByRole('button', { name: 'Show the airspace here' }).click();
  await expect(airspaces(page)).toContainText('Feldheim RMZ');
  await airspaces(page).getByRole('button', { name: 'Show the procedure here' }).click();
  await expect(names(page)).toHaveText(['Feldheim north']);

  // The symbols of reporting points come with a nearer look.
  await page.getByRole('searchbox', { name: 'Find an airspace, airport, procedure or point' }).fill('novem');
  await page
    .getByRole('list', { name: 'Found' })
    .getByRole('button', { name: /NOVEMBER/ })
    .click();
  await map.moved();
  await map.click(...NOVEMBER);
  await expect(card(page)).toContainText('VFR reporting point, compulsory, XXFE');
});

test('puts a new version of a drawn file in the place of the old one', async ({ page, map }) => {
  await add(page, 'routes.geojson', 'routes');
  await expect(status(page)).toHaveText('1 procedure on the map');
  await set(page, 'routes').getByRole('button', { name: 'More about routes' }).click();
  await set(page, 'routes').getByRole('button', { name: 'Replace with a new file…' }).click();
  await expect(dialog(page).getByRole('heading', { name: 'Replace “routes”' })).toBeVisible();
  await choose(page, 'routes-new.geojson');
  await dialog(page).getByRole('button', { name: 'Replace', exact: true }).click();
  await expect(status(page)).toHaveText('2 procedures on the map');
  await expect(page.locator('.aero-set')).toHaveCount(1);

  // The same file once more: the form asks.
  await page.getByRole('button', { name: /^Add a file/ }).click();
  await choose(page, 'routes.geojson');
  await dialog(page)
    .getByRole('textbox', { name: 'Title' })
    .fill((await page.locator('.aero-set .name').textContent())!);
  await dialog(page)
    .getByRole('checkbox', { name: /^Replace the stored/ })
    .check();
  await dialog(page).getByRole('button', { name: 'Replace', exact: true }).click();
  await expect(status(page)).toHaveText('1 procedure on the map');
  await expect(page.locator('.aero-set')).toHaveCount(1);
  void map;
});

test('draws procedures at their heights, and remembers them after a reload', async ({ page, map }) => {
  await add(page, 'procedures.xml', 'procedures');
  await list(page)
    .getByRole('button', { name: /NORTH 1A/ })
    .click();
  await expect(names(page)).toHaveText(['NORTH 1A']);
  await page.getByRole('button', { name: '3D', exact: true }).click();
  // Until the map has come to rest.
  await page.waitForTimeout(2500);
  const picture = () => page.locator('.map').screenshot();
  const before = await picture();
  await page.getByRole('button', { name: 'Hide the procedures' }).click();
  await page.waitForTimeout(500);
  expect((await picture()).equals(before)).toBe(false);
  await page.getByRole('button', { name: 'Show the procedures', exact: true }).click();
  await page.waitForTimeout(600);

  await page.reload();
  await map.loaded();
  await expect(page.getByRole('button', { name: '3D', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(status(page)).toHaveText('2 procedures on the map');
  await expect(names(page)).toHaveText(['NORTH 1A']);
});

test('names the kinds of procedures and their source in a saved picture', async ({ page, empty }) => {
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
  await page.goto(empty.address);
  const viewer = new ViewerPage(page);
  await viewer.loaded();
  await viewer.tab('Airspace');
  await add(page, 'procedures.xml', 'procedures');
  await add(page, 'turns.xml', 'turns');
  await add(page, 'holds.xml', 'holds');
  await expect(status(page)).toHaveText('4 procedures on the map');
  await expect(page.locator('.attribution')).toContainText('Procedures: Own file (licence not stated)');
  await page.getByRole('button', { name: 'Save the map as a picture' }).click();
  const saved = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await saved;
  const written = await page.evaluate(() => (window as unknown as { written: string[] }).written.join(' '));
  expect(written).toContain('Departures (SID)');
  expect(written).toContain('Arrivals (STAR)');
  expect(written).toContain('Estimated turn (dotted: published)');
  expect(written).toContain('Holding pattern (size estimated)');
  expect(written).toContain('Procedures: Own file');
});
