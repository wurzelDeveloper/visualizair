import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import type { Page } from '@playwright/test';
import {
  addPlugin,
  expect,
  forgetLast,
  keepsNothing,
  startServer,
  tabKey,
  test as base,
  ViewerPage,
  type Server,
} from './fixtures';
import { WORK } from './paths';

/** The recording "days" and the plugin "moves": both say what is in them. */
const test = base.extend<{ days: ViewerPage }, { ownServer: Server }>({
  ownServer: [
    async ({}, use) => {
      const server = await startServer([join(WORK, 'more/days')]);
      addPlugin(server, 'moves');
      await use(server);
      await server.stop();
    },
    { scope: 'worker' },
  ],
  days: async ({ page, ownServer, problems }, use) => {
    void problems;
    forgetLast(ownServer);
    await page.goto(ownServer.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    await keepsNothing(page, () => use(viewer));
  },
});

const section = (page: Page, title: string) => page.getByRole('button', { name: title, exact: true });
const chips = (page: Page) =>
  page.getByRole('list', { name: 'Active filters' }).locator('button > span:first-of-type');
/** The callsigns in the list of flights, in the order of the alphabet. */
async function flights(viewer: ViewerPage): Promise<string[]> {
  await viewer.tab('Flights');
  const cells = viewer.page.getByRole('row').getByText(/^(FRI|SAT|SUN|MON)\d$/);
  return (await cells.allTextContents()).sort();
}

test('keeps only weekday mornings, on the map, in the count and in an analysis', async ({ page, days }) => {
  await expect(days.count()).toContainText('8 flights on the map');
  await page.getByRole('button', { name: 'Weekday mornings' }).click();
  await expect(chips(page)).toHaveText(['Mon to Fri, 06:00 to 09:00 UTC']);
  await expect(days.count()).toContainText('2 of 8 flights on the map');
  for (const [day, pressed] of [
    ['Mon', 'true'],
    ['Fri', 'true'],
    ['Sat', 'false'],
  ] as const)
    await expect(page.getByRole('button', { name: day, exact: true })).toHaveAttribute(
      'aria-pressed',
      pressed,
    );

  await days.form('Density map');
  await expect(page.getByText(/^Uses/)).toContainText('Mon to Fri, 06:00 to 09:00 UTC');
  await days.run();
  const card = days.result('Density map');
  await expect(card.locator('.basis')).toContainText('2 flights', { timeout: 20_000 });
  // The flights of the morning go on until 08:00, two hours of each are in the filter.
  await card.getByRole('checkbox', { name: 'Keep up to date with the filters' }).check();
  await days.tab('Filters');
  await page.getByRole('button', { name: 'Sat', exact: true }).click();
  await expect(chips(page)).toHaveText(['Mon to Sat, 06:00 to 09:00 UTC']);
  await days.tab('Analyses');
  await expect(card.locator('.basis')).toContainText('3 flights', { timeout: 20_000 });
  await days.tab('Flights');
  await expect(page.getByRole('row')).toHaveCount(9);
  await page.getByRole('checkbox', { name: 'Only those on the map' }).check();
  await expect(page.getByRole('row')).toHaveCount(4);

  await page.getByRole('button', { name: /^Mon to Sat, 06/ }).click();
  await expect(days.count()).toContainText('8 flights on the map');
});

test('counts the hours of a time zone, also over midnight', async ({ page, days }) => {
  const from = page.getByRole('textbox', { name: 'From, time of day' });
  const to = page.getByRole('textbox', { name: 'To, time of day' });
  await page.getByRole('combobox', { name: 'Time zone' }).selectOption({ label: 'Other…' });
  const zone = page.getByRole('combobox', { name: 'Name of the time zone' });
  await zone.fill('Atlantis');
  await zone.press('Enter');
  await expect(zone).toHaveAttribute('aria-invalid', 'true');
  await zone.fill('europe/berlin');
  await zone.press('Enter');
  await expect(page.getByRole('combobox', { name: 'Time zone' })).toHaveValue('Europe/Berlin');

  // Saturday from 22:00, until 02:00 on Sunday: 20:00 to 24:00 UTC. The flights of the other evenings are not in it.
  await from.fill('22');
  await from.press('Enter');
  await to.fill('2:00');
  await to.press('Enter');
  await page.getByRole('button', { name: 'Sat', exact: true }).click();
  await expect(chips(page)).toHaveText(['Sat, 22:00 to 02:00 Europe/Berlin']);
  await expect(days.count()).toContainText('1 of 8 flights on the map');

  // It is there again after a reload, with its zone.
  await page.waitForTimeout(600);
  await page.reload();
  await days.loaded();
  await expect(chips(page)).toHaveText(['Sat, 22:00 to 02:00 Europe/Berlin']);
  await expect(days.count()).toContainText('1 of 8 flights on the map');
});

test('finds flights with two values that belong to the same landing', async ({ page, days }) => {
  await section(page, 'Runway use').click();
  const landing = page.getByRole('checkbox', { name: /^landing/ });
  await expect(landing).toBeVisible({ timeout: 20_000 });
  await landing.check();
  // FRI1 departs on 23 and lands on another runway: its landing does not count here.
  await expect(page.getByRole('checkbox', { name: /^23/ })).toHaveAccessibleName(/2/);
  await page.getByRole('checkbox', { name: /^23/ }).check();
  await expect(chips(page)).toHaveText(['Runway use: landing, 23']);
  await expect(days.count()).toContainText('2 of 8 flights on the map');
  expect(await flights(days)).toEqual(['MON1', 'SAT1']);

  await days.tab('Filters');
  await page.getByRole('textbox', { name: 'Late, at least in min' }).fill('0');
  await page.getByRole('textbox', { name: 'Late, at least in min' }).press('Enter');
  await expect(days.count()).toContainText('1 of 8 flights on the map');
  await expect(chips(page)).toHaveText([/^Runway use: landing, 23, Late/]);

  await page.getByRole('button', { name: /^Runway use: landing/ }).click();
  await page.getByRole('checkbox', { name: /^Flights without any/ }).check();
  await expect(chips(page)).toHaveText(['Runway use: none']);
  expect(await flights(days)).toEqual(['SUN1']);
});

test('counts landings and take-offs at the chosen times, and not flights that have one at another time', async ({
  page,
  days,
}) => {
  const hint = page.getByText('Only events at the chosen times count.');
  await section(page, 'Runway use').click();
  const departure = page.getByRole('checkbox', { name: /^departure/ });
  await departure.check({ timeout: 20_000 });
  await expect(days.count()).toContainText('3 of 8 flights on the map');
  await expect(hint).toHaveCount(0);

  // FRI1 and MON1 are in the air then, but took off at five.
  await page.getByRole('button', { name: 'Weekday mornings' }).click();
  await expect(hint).toBeVisible();
  await expect(days.count()).toContainText('0 of 8 flights on the map');
  await expect(departure).toHaveAccessibleName(/0$/);
  await departure.uncheck();
  await page.getByRole('checkbox', { name: /^landing 2/ }).check();
  await expect(days.count()).toContainText('2 of 8 flights on the map');
  await expect(page.getByRole('checkbox', { name: /^23/ })).toHaveAccessibleName(/1$/);
  expect(await flights(days)).toEqual(['FRI1', 'MON1']);
  await days.tab('Filters');
  await page.getByRole('button', { name: /^Mon to Fri, 06/ }).click();
  await expect(hint).toHaveCount(0);

  // The same with the time window: Friday from about 07:00 to 23:00. FRI2 lands at 23:29.
  await expect(days.count()).toContainText('6 of 8 flights on the map');
  const [from, to] = [await days.timeline(0.02), await days.timeline(0.2)];
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 5 });
  await page.mouse.up();
  await expect(hint).toBeVisible();
  await expect(days.count()).toContainText('1 of 8 flights on the map');
  expect(await flights(days)).toEqual(['FRI1']);
});

test('says which numbers do not follow the time, and of what filters an old result is', async ({
  page,
  days,
}) => {
  const anyTime = page.getByText(/flights at any time, not only at the chosen times/);
  await expect(anyTime).toHaveCount(0);
  await page.getByRole('button', { name: 'Weekday mornings' }).click();
  await expect(anyTime).toBeVisible();
  await expect(days.count()).toContainText('8 pass the filters at any time');
  await page.getByRole('button', { name: /^Mon to Fri, 06/ }).click();

  await section(page, 'Runway use').click();
  await page.getByRole('checkbox', { name: /^25C/ }).check({ timeout: 20_000 });
  await days.form('Density map');
  await days.run();
  const card = days.result('Density map');
  await expect(card.locator('.basis')).toHaveText('3 flights; Runway use: 25C', { timeout: 20_000 });
  const legend = page.getByRole('region', { name: /^Colours of/ });
  await expect(legend).toBeVisible();
  await expect(legend).not.toContainText('Filters or plugin changed.');
  await page.getByRole('button', { name: /^Runway use: 25C/ }).click();
  await expect(legend).toContainText('Filters or plugin changed.');
  await legend.getByRole('button', { name: 'Run Density map again' }).click();
  await expect(card.locator('.basis')).toHaveText('8 flights', { timeout: 20_000 });
  await expect(legend).not.toContainText('Filters or plugin changed.');
});

test('brings attributes back with a view and after a reload', async ({ page, days }) => {
  await section(page, 'Runway use').click();
  await page.getByRole('checkbox', { name: /^25C/ }).check({ timeout: 20_000 });
  await expect(days.count()).toContainText('3 of 8 flights on the map');
  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('textbox', { name: 'Name of the new view' }).fill('Runway west');
  await page.keyboard.press('Enter');
  await expect(page.getByText('Saved the view “Runway west”.')).toBeVisible();
  await page.keyboard.press('Escape');

  await page.reload();
  await days.loaded();
  await expect(days.count()).toContainText('3 of 8 flights on the map');
  await page.getByRole('button', { name: /^Runway use: 25C/ }).click();
  await expect(days.count()).toContainText('8 flights on the map');

  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('button', { name: /^Runway west/ }).click();
  await expect(chips(page)).toHaveText(['Runway use: 25C']);
  await expect(days.count()).toContainText('3 of 8 flights on the map');
});

test('explains a plugin with a mistake, and stops one that takes long', async ({ page, days }) => {
  await section(page, 'Broken attributes').click();
  const broken = page.getByRole('region', { name: 'Broken attributes' });
  await expect(broken).toContainText("KeyError: 'nothing' (plugin.py, line", { timeout: 20_000 });
  await expect(broken.getByRole('button', { name: 'Try again' })).toBeVisible();
  // Nothing is hidden because of it.
  await expect(days.count()).toContainText('8 flights on the map');

  await section(page, 'Slow attributes').click();
  const slow = page.getByRole('region', { name: 'Slow attributes' });
  await expect(slow).toContainText('Looking at each flight', { timeout: 20_000 });
  await slow.getByRole('button', { name: 'Cancel' }).click();
  await expect(slow.getByRole('button', { name: 'Calculate' })).toBeVisible();
});

test('keeps a filter whose attributes cannot be calculated any more, but hides nothing', async ({
  page,
  days,
  ownServer,
}) => {
  await section(page, 'Runway use').click();
  await page.getByRole('checkbox', { name: /^25C/ }).check({ timeout: 20_000 });
  await expect(days.count()).toContainText('3 of 8 flights on the map');
  await page.waitForTimeout(600);
  const file = join(ownServer.plugins, 'moves/plugin.py');
  const before = readFileSync(file, 'utf8');
  writeFileSync(file, before.replace("'25C'", "'25C"));
  try {
    await page.reload();
    await days.loaded();
    const chip = page.getByRole('button', { name: /^Runway use: 25C/ });
    await expect(chip).toHaveAttribute('title', /Its values are not there, so it hides nothing/, {
      timeout: 20_000,
    });
    await expect(days.count()).toContainText('8 flights on the map');
    await chip.click();
    await expect(chip).toHaveCount(0);
  } finally {
    writeFileSync(file, before);
  }
});

test('works with the keyboard alone', async ({ page, days }) => {
  await page.getByRole('button', { name: 'Weekend', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(chips(page)).toHaveText(['Sat, Sun, all day UTC']);
  await section(page, 'Runway use').focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('checkbox', { name: /^landing/ })).toBeVisible({ timeout: 20_000 });
  await page.keyboard.press(tabKey(page));
  await expect(page.getByRole('checkbox', { name: /^EDDH/ })).toBeFocused();
  await page.keyboard.press('Space');
  await expect(chips(page)).toHaveCount(2);
  await expect(days.count()).toContainText('1 of 8 flights on the map');
});
