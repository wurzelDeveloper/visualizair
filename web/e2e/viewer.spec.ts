import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, startServer, test, ViewerPage } from './fixtures';
import { PYTHON, remove, WORK } from './paths';

/** Places at which only one flight can be, see make_dataset.py. */
const ACROSS = [9, 51] as const;
const LOW = [10, 50.2] as const;

test('opens the first recording with period, source and all flights', async ({ page, viewer, server }) => {
  await expect(page).toHaveURL(`${server.origin}/#day`);
  await expect(page.locator('.topbar')).toContainText('dayFri 1 May 2026');
  await expect(viewer.count()).toHaveText('43 flights on the map');
  await expect(page.locator('.attribution')).toContainText('Invented flights (CC0-1.0)');
  await expect(page.getByRole('region', { name: 'Legend' })).toContainText('Altitude ft');
  expect(await viewer.flightAt(...ACROSS)).toBe('ACR1');
  expect(await viewer.flightAt(9, 50.5)).toBeNull();
});

test('opens another recording and keeps it after a reload', async ({ page, viewer }) => {
  await page.getByRole('button', { name: 'Open another one' }).click();
  await page.getByRole('button', { name: /evening/ }).click();
  await expect(viewer.count()).toHaveText('3 flights on the map');
  await page.reload();
  await expect(viewer.count()).toHaveText('3 flights on the map');
});

test('filters by text and by value, and takes filters away again', async ({ page, viewer }) => {
  // With the panel closed: the field has to be there for the first letter all the same.
  await page.keyboard.press('h');
  await expect(page.locator('.sidebar')).toBeHidden();
  await page.keyboard.press('/');
  await page.keyboard.type('tst b738');
  await expect(viewer.count()).toHaveText('20 of 43 flights on the map');
  expect(await viewer.flightAt(...ACROSS)).toBeNull();

  await page.getByRole('button', { name: /Remove: “tst b738”|“tst b738”/ }).click();
  await expect(viewer.count()).toHaveText('43 flights on the map');
  await page.getByRole('checkbox', { name: /^VFR/ }).check();
  await expect(viewer.count()).toHaveText('2 of 43 flights on the map');
  // The other value still says what ticking it would add.
  await expect(page.getByRole('checkbox', { name: /^IFR 41/ })).toBeVisible();
  await expect(page.getByRole('checkbox', { name: /^E190 0/ })).toBeVisible();
  expect(await viewer.flightAt(...LOW)).toBe('LOW2');
  expect(await viewer.flightAt(...ACROSS)).toBeNull();

  await page.getByRole('textbox', { name: 'Duration, at least in min' }).fill('100');
  await page.keyboard.press('Enter');
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await page.getByRole('button', { name: 'Clear all' }).click();
  await expect(viewer.count()).toHaveText('43 flights on the map');
});

test('limits the altitude', async ({ page, viewer }) => {
  await page.getByRole('textbox', { name: 'Highest altitude in feet' }).fill('5,000');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('list', { name: 'Active filters' })).toContainText('Altitude up to 5,000 ft');
  expect(await viewer.flightAt(...LOW)).toBe('LOW2');
  expect(await viewer.flightAt(10.5, 51)).toBeNull();

  // The slider does the same with the keyboard; at its end there is no limit.
  const upper = page.getByRole('slider', { name: 'Altitude, upper limit' });
  await upper.focus();
  await page.keyboard.press('End');
  await expect(upper).toHaveAttribute('aria-valuetext', 'no limit');
  expect(await viewer.flightAt(10.5, 51)).toBe('ACR1');
});

test('moves the time window by text, buttons and mouse', async ({ page, viewer }) => {
  const start = page.getByRole('textbox', { name: 'Start of the time window' });
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await end.fill('11:00');
  await end.press('Enter');
  await expect(end).toHaveValue('2026-05-01 11:00:00');
  expect(await viewer.flightAt(...ACROSS)).toBe('ACR1');
  expect(await viewer.flightAt(...LOW)).toBeNull();

  await start.fill('noon');
  await start.press('Enter');
  await expect(page.getByRole('alert')).toContainText('Not a time');
  await start.press('Escape');
  await expect(start).toHaveValue('2026-05-01 00:00:00');

  await page.getByRole('button', { name: 'Hour', exact: true }).click();
  await expect(end).toHaveValue('2026-05-01 01:00:00');
  await page.getByRole('button', { name: 'Later' }).click();
  await expect(start).toHaveValue('2026-05-01 01:00:00');
  await expect(end).toHaveValue('2026-05-01 02:00:00');

  await page.getByRole('button', { name: 'All', exact: true }).click();
  const plot = (await page.locator('.timeline-plot').boundingBox())!;
  const drag = async (from: number, to: number) => {
    await page.mouse.move(plot.x + from * plot.width, plot.y + 20);
    await page.mouse.down();
    await page.mouse.move(plot.x + ((from + to) / 2) * plot.width, plot.y + 20);
    await page.mouse.move(plot.x + to * plot.width, plot.y + 20);
    await page.mouse.up();
  };
  const length = page.locator('.timeline .length');
  await drag(0.5, 0.75);
  await expect(length).toHaveText(/^Fri, 5 h (3|4)\d min$/); // a quarter of 22 h 37 min
  const first = await start.inputValue();
  await drag(0.6, 0.4); // inside: moves the window and keeps its length
  await expect(length).toHaveText(/^Fri, 5 h (3|4)\d min$/);
  expect((await start.inputValue()) < first).toBe(true);
});

test('zooms the timeline with the wheel', async ({ page, viewer }) => {
  void viewer;
  const plot = (await page.locator('.timeline-plot').boundingBox())!;
  await page.mouse.move(plot.x + plot.width / 2, plot.y + 30);
  await page.mouse.wheel(0, -900);
  const whole = page.getByRole('button', { name: 'Show whole period' });
  await expect(whole).toBeVisible();
  await expect(page.locator('.timeline-plot [data-part="readout"]')).toContainText('in the air');
  await whole.click();
  await expect(whole).toBeHidden();
});

test('plays the recording, and stops where it was', async ({ page, viewer }) => {
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await end.fill('09:00');
  await end.press('Enter');
  await page.getByRole('combobox', { name: 'Speed' }).selectOption('600');
  await page.locator('h1').click();
  await page.keyboard.press('Space');
  const moment = page.locator('.timeline .moment');
  await expect(moment).toHaveText(/^00:[1-5]\d/);
  await expect(page.locator('.timeline-plot [data-part="cursor"]')).toBeVisible();

  await page.getByRole('button', { name: 'Pause' }).click();
  const paused = await moment.textContent();
  await page.waitForTimeout(300);
  expect(await moment.textContent()).toBe(paused);

  // Jump to the middle of ACR1's flight: its aircraft and its trail are the only ones there.
  const plot = (await page.locator('.timeline-plot').boundingBox())!;
  await page.mouse.click(plot.x + (plot.width * 6.5) / 22.62, plot.y + 30);
  await expect(moment).toHaveText(/^06:[23]\d/);
  expect(await viewer.flightAt(9.5, 51)).toBe('ACR1');
  expect(await viewer.flightAt(11.5, 51)).toBeNull();

  await page.getByRole('button', { name: 'End playback' }).click();
  await expect(end).toHaveValue('2026-05-01 09:00:00');
  await expect(moment).toBeHidden();

  // The space bar plays, also right after a click on another button.
  await page.getByRole('button', { name: 'Hour', exact: true }).click();
  await page.keyboard.press('Space');
  await expect(moment).toBeVisible();
});

test('changes nothing in the panels while playing', async ({ page, viewer }) => {
  await viewer.tab('Flights');
  await page.locator('h1').click();
  await page.keyboard.press('Space');
  await expect(page.locator('.timeline .moment')).toBeVisible();
  const changes = await page.evaluate(async () => {
    let seen = 0;
    // Only the number of flights on the map follows the recording, once per second.
    const isCount = ({ target }: MutationRecord) =>
      (target instanceof Element ? target : target.parentElement)!.closest('.flight-count') !== null;
    const observer = new MutationObserver((records) => (seen += records.filter((r) => !isCount(r)).length));
    for (const panel of document.querySelectorAll('.topbar, .sidebar, .stage, .timeline-bar .group'))
      observer.observe(panel, { subtree: true, childList: true, characterData: true, attributes: true });
    await new Promise((resolve) => setTimeout(resolve, 1500));
    observer.disconnect();
    return seen;
  });
  expect(changes).toBe(0);
});

test('selects on the map and shows the details', async ({ page, viewer }) => {
  await viewer.click(...ACROSS);
  const details = viewer.details();
  await expect(details.getByRole('heading', { level: 2 })).toHaveText('ACR1');
  await expect(details).toContainText('Flies into the recorded area');
  await expect(details).toContainText('3 implausible points');
  await expect(details).toContainText('0 to 35,000 ft');
  await expect(details).toContainText('51.00° N to 51.00° N, 8.00° E to 12.00° E');
  await expect(details).toContainText('classificationIFR');

  // The chart reads single points, with the mouse and with the keyboard.
  const chart = details.getByRole('group', { name: /Altitude and ground speed/ });
  const box = (await chart.boundingBox())!;
  await page.mouse.move(box.x + 46 + (box.width - 52) * 0.4, box.y + 60);
  await expect(details.locator('.chart-readout')).toHaveText(
    /^06:2\d:\d\d UTC +35,000 ft +\d+ kt +0 ft\/min$/,
  );
  await page.mouse.move(400, 300);
  await chart.focus();
  await page.keyboard.press('End');
  await expect(details.locator('.chart-readout')).toHaveText(/^07:00:00 UTC +0 ft/);

  // Safari lets no program read the clipboard, so this notes what the page puts there.
  await page.evaluate(() => {
    const write = navigator.clipboard.writeText.bind(navigator.clipboard);
    navigator.clipboard.writeText = (text) => {
      document.body.dataset.copied = text;
      return write(text);
    };
  });
  await details.getByRole('button', { name: 'Copy CSV' }).click();
  await expect(page.getByText('Copied 361 points as CSV.')).toBeVisible();
  const lines = (await page.evaluate(() => document.body.dataset.copied!)).split('\n');
  expect(lines[0]).toMatch(/^flight_id,timestamp,/);
  expect(lines[1]).toMatch(/^\d+,2026-05-01T06:00:00\.000Z,/);
  expect(lines).toHaveLength(363);

  await details.getByRole('button', { name: 'Its time' }).click();
  await expect(page.getByRole('textbox', { name: 'End of the time window' })).toHaveValue(
    '2026-05-01 07:00:00',
  );
  await page.locator('h1').click();
  await page.keyboard.press('Escape');
  await expect(details).toBeHidden();
});

test('selects several flights, on the map and in the list', async ({ page, viewer }) => {
  await viewer.click(...ACROSS);
  await viewer.click(...LOW, 'ControlOrMeta');
  const details = viewer.details();
  await expect(details).toContainText('2 of 2 selected');
  await expect(details.getByRole('heading', { level: 2 })).toHaveText('LOW2');
  await details.getByRole('button', { name: 'Previous' }).click();
  await expect(details.getByRole('heading', { level: 2 })).toHaveText('ACR1');

  await viewer.tab('Flights');
  await expect(viewer.row('ACR1')).toHaveAttribute('aria-selected', 'true');
  await viewer.row('HOP3').click();
  await expect(details.getByRole('heading', { level: 2 })).toHaveText('HOP3');
  // The list has moved on, but whatever it shows, only this one is selected now.
  await expect(page.locator('[role="row"][aria-selected="true"]')).toHaveCount(1);
});

test('sorts the list, chooses columns, and works with the keyboard', async ({ page, viewer }) => {
  await viewer.tab('Flights');
  await page.getByRole('button', { name: 'Highest', exact: true }).click();
  const first = page.locator('[aria-rowindex="2"]');
  await expect(first).toContainText('TST139');
  await page.getByRole('button', { name: 'Highest', exact: true }).click();
  await expect(first).toContainText('LOW2');
  await page.getByRole('button', { name: 'Highest', exact: true }).click();
  await expect(first).toContainText('TST139');

  await page.getByRole('button', { name: 'Choose columns' }).click();
  await page.getByRole('checkbox', { name: 'classification' }).check();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('columnheader', { name: 'classification' })).toBeVisible();

  await page.getByRole('grid', { name: 'Flights' }).focus();
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(viewer.details().getByRole('heading', { level: 2 })).toHaveText('TST138');

  await page.getByRole('checkbox', { name: 'Only those on the map' }).check();
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await end.fill('00:30');
  await end.press('Enter');
  // TST100 starts at midnight, the next one at 00:33, and TST141 would be the first to come around again.
  await expect(page.getByRole('row')).toHaveCount(2);
  await expect(viewer.row('TST100')).toBeVisible();
});

test('colours by a column and goes back to the style file', async ({ page, viewer }) => {
  void viewer;
  const legend = page.getByRole('region', { name: 'Legend' });
  await legend.getByRole('button', { name: 'Change colours and lines' }).click();
  await page.getByRole('combobox', { name: 'Colour by' }).selectOption('classification');
  await expect(legend).toContainText('IFR41');
  await expect(legend).toContainText('VFR2');
  // The legend grew, and the panel still does not cover it.
  const panel = (await page.locator('.look-panel').boundingBox())!;
  expect(panel.y + panel.height).toBeLessThanOrEqual((await legend.boundingBox())!.y);
  await page.getByRole('slider', { name: 'Width' }).fill('4');
  await expect(page.locator('.look-panel')).toContainText('4 px');
  await page.getByRole('button', { name: 'Back to the style file' }).click();
  await page.keyboard.press('Escape');
  await expect(legend).toContainText('Altitude ft');
});

test('shows a changed style file at once', async ({ page, viewer, server }) => {
  void viewer;
  const root = page.locator('html');
  const accent = () => root.evaluate((element) => getComputedStyle(element).getPropertyValue('--vz-accent'));
  const before = await accent();
  writeFileSync(
    server.style,
    `version = 1
[page]
accent = "#12ab34"
[tracks.color]
by = "classification"
values.VFR = "#ff0000"
other = "#777777"
[[tracks.rules]]
when = { callsign = "ACR*" }
color = "#ffd400"
`,
  );
  await expect.poll(accent).toBe('#12ab34');
  expect(before).not.toBe('#12ab34');
  const legend = page.getByRole('region', { name: 'Legend' });
  await expect(legend).toContainText('VFR2');
  await expect(legend).toContainText('Rules of the style file');
  await expect(legend).toContainText('ACR*1');
});

test('explains mistakes in the style file and keeps the last working one', async ({
  page,
  viewer,
  server,
}) => {
  void viewer;
  writeFileSync(server.style, 'version = 1\n[tracks]\nwidht = 3\n');
  const message = page.getByRole('alert');
  await expect(message).toContainText('1 mistake in the style file');
  await expect(message).toContainText('Line 3');
  await expect(message).toContainText('width');
  await expect(page.getByRole('region', { name: 'Legend' })).toContainText('Altitude ft');
  writeFileSync(server.style, 'version = 1\n[tracks]\nwidth = 3\n');
  await expect(message).toBeHidden();
});

test('switches to 3D and back', async ({ page, viewer }) => {
  const picture = async () => (await page.locator('.map').screenshot()).toString('base64');
  const flat = await picture();
  await page.keyboard.press('3');
  const exaggeration = page.getByRole('slider', { name: 'Exaggeration' });
  await expect(exaggeration).toBeVisible();
  await page.waitForTimeout(1200);
  const tilted = await picture();
  expect(tilted).not.toBe(flat);
  await exaggeration.fill('40');
  await page.waitForTimeout(300);
  expect(await picture()).not.toBe(tilted);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: '2D' }).click();
  await expect(exaggeration).toBeHidden();
  await page.waitForTimeout(1200);
  expect(await viewer.flightAt(...ACROSS)).toBe('ACR1');
});

test('zooms the map, and not the page, when two fingers pinch in Safari', async ({ page, viewer }) => {
  const { x, y } = await viewer.at(...ACROSS);
  // Only Safari on a Mac sends these events, but they do the same everywhere.
  const kept = await page.evaluate(
    async ([clientX, clientY]) => {
      const canvas = document.querySelector('.maplibregl-canvas')!;
      const kept: boolean[] = [];
      for (const scale of [1, 1.02, 1.2, 1.5, 2, 3, 4]) {
        const type = scale === 1 ? 'gesturestart' : 'gesturechange';
        const event = new Event(type, { bubbles: true, cancelable: true });
        kept.push(!canvas.dispatchEvent(Object.assign(event, { scale, clientX, clientY })));
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      return kept;
    },
    [x, y] as const,
  );
  expect(kept).not.toContain(false);
  // The place between the fingers stays where it is, and all others move away.
  await expect.poll(() => viewer.flightAt(...LOW)).toBeNull();
  expect(await viewer.flightAt(...ACROSS)).toBe('ACR1');
});

test('keeps the flights that cross a drawn area', async ({ page, viewer }) => {
  await page.getByRole('button', { name: 'Draw on the map' }).click();
  await expect(page.getByText('Click the corners of the area.')).toBeVisible();
  await viewer.click(9.7, 50.0);
  await viewer.click(10.3, 50.0);
  await viewer.click(10.3, 50.3);
  await viewer.click(9.7, 50.3);
  await page.keyboard.press('Enter');
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await expect(page.getByRole('list', { name: 'Active filters' })).toContainText('Area with 4 corners');
  await viewer.tab('Flights');
  await expect(viewer.row('LOW2')).toBeVisible();

  await viewer.tab('Filters');
  await page.getByRole('checkbox', { name: /^IFR/ }).check();
  // Even with nothing left, the numbers respect the area: ticking VFR instead would give one flight.
  await expect(viewer.count()).toHaveText('0 of 43 flights on the map');
  await expect(page.getByRole('checkbox', { name: /^VFR 1/ })).toBeVisible();

  await page.getByRole('button', { name: 'Draw again' }).click();
  await viewer.click(9, 51.5);
  await page.keyboard.press('Escape');
  await expect(page.getByText('Click the corners of the area.')).toBeHidden();
  await expect(page.getByRole('list', { name: 'Active filters' })).toContainText('Area with 4 corners');
});

test('saves a view and brings it back', async ({ page, viewer }) => {
  await page.getByRole('searchbox', { name: 'Search flights' }).fill('low');
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await end.fill('13:00');
  await end.press('Enter');
  await viewer.click(...LOW);
  await page.getByRole('button', { name: 'Saved views' }).click();
  const name = page.getByRole('textbox', { name: 'Name of the new view' });
  await name.fill('low/slow');
  await name.press('Enter');
  await expect(page.getByText('A name cannot contain slashes.')).toBeVisible();
  await name.fill('Low & slow? öä');
  await page.keyboard.press('Enter');
  await expect(page.getByText('Saved the view “Low & slow? öä”.')).toBeVisible();

  await page.getByRole('searchbox', { name: 'Search flights' }).fill('');
  await page.getByRole('button', { name: 'All', exact: true }).click();
  await page.reload();
  await viewer.loaded();
  await expect(viewer.count()).toHaveText('43 flights on the map');
  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('button', { name: /^Low & slow\? öä/ }).click();
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await expect(end).toHaveValue('2026-05-01 13:00:00');
  await expect(viewer.details().getByRole('heading', { level: 2 })).toHaveText('LOW2');

  await page.getByRole('button', { name: 'Saved views' }).click();
  await page.getByRole('button', { name: /^Delete the view/ }).click();
  await expect(page.getByRole('button', { name: /^Low & slow\? öä/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'Undo' }).click();
  await expect(page.getByRole('button', { name: /^Low & slow\? öä/ })).toBeVisible();
  await page.getByRole('button', { name: /^Delete the view/ }).click();
  await expect(page.getByRole('button', { name: /^Low & slow\? öä/ })).toHaveCount(0);
});

test('saves the map as a picture, with and without a legend', async ({ page, viewer }) => {
  void viewer;
  const map = (await page.locator('.map').boundingBox())!;
  const save = async () => {
    const download = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe('day 2026-05-01 0000.png');
    const bytes = readFileSync(await file.path());
    expect(bytes.subarray(1, 4).toString()).toBe('PNG');
    return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) };
  };
  await page.getByRole('button', { name: 'Save the map as a picture' }).click();
  const explained = await save();
  expect(explained.width).toBe(2 * map.width);
  expect(explained.height).toBeGreaterThan(2 * map.height + 100);

  const menu = page.getByRole('button', { name: 'Save the map as a picture' });
  if (!(await page.locator('.picture-menu').isVisible())) await menu.click();
  await page.getByRole('checkbox', { name: 'With legend, period and source' }).uncheck();
  expect(await save()).toEqual({ width: 2 * map.width, height: 2 * map.height });
});

test('counts what is on the map, and explains an empty map', async ({ page, viewer }) => {
  const start = page.getByRole('textbox', { name: 'Start of the time window' });
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await page.getByRole('searchbox', { name: 'Search flights' }).fill('acr1');
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await end.fill('05:00');
  await end.press('Enter');
  await expect(viewer.count()).toHaveText('0 of 43 flights on the map1 pass the filters at any time');
  const why = page.locator('.empty-map');
  await expect(why).toContainText('No flight is in the time window');
  await why.getByRole('button', { name: 'Go to the nearest flights' }).click();
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await expect(start).toHaveValue('2026-05-01 05:00:00');
  await expect(end).toHaveValue('2026-05-01 10:00:00');
  await expect(why).toBeHidden();

  // ACR1 is at 35,000 ft in the middle of its flight, and only there.
  await start.fill('06:20');
  await start.press('Enter');
  await end.fill('06:40');
  await end.press('Enter');
  await page.getByRole('textbox', { name: 'Highest altitude in feet' }).fill('10000');
  await page.keyboard.press('Enter');
  await expect(viewer.count()).toContainText('0 of 43 flights on the map');
  await why.getByRole('button', { name: 'Remove the altitude band' }).click();
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');

  await page.getByRole('searchbox', { name: 'Search flights' }).fill('nothing');
  await expect(why).toContainText('No flight passes the filters');
  await why.getByRole('button', { name: 'Clear the filters' }).click();
  await expect(why).toBeHidden();
});

test('counts in the legend what is on the map', async ({ page, viewer }) => {
  void viewer;
  const legend = page.getByRole('region', { name: 'Legend' });
  await legend.getByRole('button', { name: 'Change colours and lines' }).click();
  await page.getByRole('combobox', { name: 'Colour by' }).selectOption('classification');
  await page.keyboard.press('Escape');
  await expect(legend).toContainText('VFR2');
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await end.fill('13:00');
  await end.press('Enter');
  await expect(legend).toContainText('VFR1');
});

test('goes to a later time when the start is typed first', async ({ page, viewer }) => {
  void viewer;
  const start = page.getByRole('textbox', { name: 'Start of the time window' });
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await end.fill('01:00');
  await end.press('Enter');
  await start.fill('Fri 2026-05-01 12:00');
  await start.press('Enter');
  await expect(start).toHaveValue('2026-05-01 12:00:00');
  await expect(end).toHaveValue('2026-05-01 13:00:00');
});

test('leaves the playback when the time window is changed', async ({ page, viewer }) => {
  const start = page.getByRole('textbox', { name: 'Start of the time window' });
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  const moment = page.locator('.timeline .moment');
  const trail = page.getByRole('combobox', { name: /Length of the trail/ });
  const before = await trail.inputValue();
  const pauseAtNoon = async () => {
    await page.locator('h1').click();
    await page.keyboard.press('Space');
    await expect(moment).toBeVisible();
    await page.keyboard.press('Space');
    const { x, y } = await viewer.timeline(12 / 22.62);
    await page.mouse.click(x, y);
    await expect(moment).toHaveText(/^1[12]:/);
  };

  await pauseAtNoon();
  await expect(start).toBeEnabled();
  await page.getByRole('button', { name: 'Hour', exact: true }).click();
  await expect(moment).toBeHidden();
  await expect(end).toHaveValue('2026-05-01 01:00:00');

  await page.getByRole('button', { name: 'All', exact: true }).click();
  await pauseAtNoon();
  await end.fill('15:00');
  await end.press('Enter');
  await expect(moment).toBeHidden();
  await expect(start).toHaveValue('2026-05-01 00:00:00');
  await expect(end).toHaveValue('2026-05-01 15:00:00');

  await page.getByRole('button', { name: 'All', exact: true }).click();
  await pauseAtNoon();
  const plot = (await page.locator('.timeline-plot').boundingBox())!;
  await page.mouse.move(plot.x + plot.width - 1, plot.y + plot.height / 2 - 10);
  await page.mouse.down();
  await page.mouse.move(plot.x + plot.width * 0.9, plot.y + 20);
  await page.mouse.move(plot.x + plot.width * 0.8, plot.y + 20);
  await page.mouse.up();
  await expect(moment).toBeHidden();
  await expect(end).toHaveValue(/^2026-05-01 18:/);
  expect(await trail.inputValue()).toBe(before);
});

test('is the same after a reload', async ({ page, viewer }) => {
  await page.getByRole('searchbox', { name: 'Search flights' }).fill('low');
  const end = page.getByRole('textbox', { name: 'End of the time window' });
  await end.fill('13:00');
  await end.press('Enter');
  await viewer.click(...LOW);
  await expect(viewer.details()).toBeVisible();
  await page.waitForTimeout(600);
  await page.reload();
  await viewer.loaded();
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await expect(end).toHaveValue('2026-05-01 13:00:00');
  await expect(viewer.details().getByRole('heading', { level: 2 })).toHaveText('LOW2');
});

test('lets the opacity follow the number of flights, until somebody chooses one', async ({
  page,
  viewer,
}) => {
  void viewer;
  await page.getByRole('button', { name: 'Change colours and lines' }).click();
  const slider = page.getByRole('slider', { name: 'Opacity' });
  const follows = page.getByRole('checkbox', { name: 'Opacity follows the number of flights' });
  await expect(follows).toBeChecked();
  const many = Number(await slider.inputValue());
  await page.keyboard.press('Escape');
  await page.getByRole('searchbox', { name: 'Search flights' }).fill('acr1');
  await page.getByRole('button', { name: 'Change colours and lines' }).click();
  await expect.poll(async () => Number(await slider.inputValue())).toBeGreaterThan(many);
  await slider.focus();
  await page.keyboard.press('Home');
  await expect(follows).not.toBeChecked();
  await follows.check();
  await expect.poll(async () => Number(await slider.inputValue())).toBeGreaterThan(many);
});

test('says that two corners are not an area', async ({ page, viewer }) => {
  await page.getByRole('button', { name: 'Draw on the map' }).click();
  await viewer.click(9.7, 50.0);
  await viewer.click(10.3, 50.0);
  await page.keyboard.press('Enter');
  await expect(page.getByText(/at least (3|three)/)).toBeVisible();
  await viewer.click(10.3, 50.3);
  await page.keyboard.press('Enter');
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
});

test('looks for flights in an area only within time window and altitude band', async ({ page, viewer }) => {
  await page.getByRole('button', { name: 'Draw on the map' }).click();
  // LOW2 comes through here at about 12:45, at 2,000 ft.
  await viewer.click(9.7, 50.0);
  await viewer.click(10.3, 50.0);
  await viewer.click(10.3, 50.3);
  await viewer.click(9.7, 50.3);
  await page.keyboard.press('Enter');
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  const start = page.getByRole('textbox', { name: 'Start of the time window' });
  await start.fill('13:30');
  await start.press('Enter');
  // It is still in the air then, but no longer in the area.
  await expect(viewer.count()).toHaveText('0 of 43 flights on the map');
  await page.getByRole('button', { name: 'All', exact: true }).click();
  await expect(viewer.count()).toHaveText('1 of 43 flights on the map');
  await page.getByRole('textbox', { name: 'Highest altitude in feet' }).fill('1000');
  await page.keyboard.press('Enter');
  await expect(viewer.count()).toHaveText('0 of 43 flights on the map');
});

test('shows a recording that was replaced, also while a filter changes', async ({ page, problems }) => {
  const folder = mkdtempSync(join(tmpdir(), 'visualizair-replaced-'));
  const target = join(folder, 'mine');
  cpSync(join(WORK, 'datasets', 'day'), target, { recursive: true });
  const server = await startServer([folder]);
  try {
    await page.goto(server.address);
    const viewer = new ViewerPage(page);
    await viewer.loaded();
    const search = page.getByRole('searchbox', { name: 'Search flights' });
    await search.fill('acr1');
    // As on a slow computer, where somebody goes on typing while the new files are loading.
    const isLoading = new Promise<void>((resolve) => {
      void page.route(/\/flights\.arrow$/, async (route) => {
        resolve();
        await page.waitForTimeout(1000);
        await route.continue();
      });
    });
    // As the import does it: the new folder takes the place of the old one, also on Windows while somebody reads it.
    const work = join(folder, '.work');
    cpSync(join(WORK, 'datasets', 'evening'), join(work, 'new'), { recursive: true });
    const publish =
      'import sys; from pathlib import Path; from visualizair.publish import publish; ' +
      'publish(*map(Path, sys.argv[1:]), True)';
    execFileSync(PYTHON, ['-c', publish, join(work, 'new'), target, work], { stdio: 'inherit' });
    for (const text of ['tst', 'low2', 'b738']) {
      await search.fill(text);
      await page.waitForTimeout(300);
    }
    await isLoading;
    await search.fill('');
    await expect(viewer.count()).toHaveText('3 flights on the map');
    problems.length = 0; // the browser reports the refused requests for the old points
    await page.goto('about:blank'); // the page would still send what it wants to remember
  } finally {
    await server.stop();
    remove(folder);
  }
});

test('shows the bundled map when the chosen one cannot be reached', async ({ page }) => {
  const server = await startServer([join(WORK, 'datasets')], ['--basemap', 'http://127.0.0.1:9/style.json']);
  try {
    await page.goto(server.address);
    await new ViewerPage(page).loaded();
    await expect(page.getByRole('alert')).toContainText('map');
    await expect(page.locator('.attribution')).toContainText('Natural Earth');
  } finally {
    await server.stop();
  }
});

test('shows the licences of what the page contains', async ({ page, viewer, server }) => {
  void viewer;
  await page.getByRole('button', { name: 'Help' }).click();
  const address = await page.getByRole('link', { name: /^Licences/ }).getAttribute('href');
  const answer = await page.request.get(new URL(address!, server.origin).href);
  expect(answer.status()).toBe(200);
  expect(await answer.text()).toContain('maplibre-gl');
});

test('refuses a visitor without the token, and explains it', async ({ page, server }) => {
  const answer = await page.goto(server.origin);
  expect(answer!.status()).toBe(401);
  await expect(page.locator('body')).toContainText('visualizair serve');
});

test('says that a browser is too old', async ({ page, server }) => {
  await page.addInitScript(() => delete (HTMLElement.prototype as Partial<HTMLElement>).popover);
  await page.goto(server.address);
  await expect(page.getByRole('heading', { name: 'This browser is too old for the map' })).toBeVisible();
});

test('explains a session that has ended', async ({ page, viewer, problems }) => {
  void viewer;
  await page.route('**/api/**', (route) =>
    route.fulfill({ status: 401, json: { detail: 'Not signed in.' } }),
  );
  await page.reload();
  await expect(page.getByRole('heading', { name: 'This page needs its key' })).toBeVisible();
  problems.length = 0; // the browser reports the refused requests
});

test('explains how to import when there is no recording', async ({ page }) => {
  const empty = await startServer([mkdtempSync(join(tmpdir(), 'visualizair-empty-'))]);
  try {
    await page.goto(empty.address);
    await expect(page.getByRole('heading', { name: 'No recording here yet' })).toBeVisible();
    await expect(page.getByText('visualizair import recordings/ --out my-area')).toBeVisible();
    await expect(page.getByText(/^visualizair testdata example/)).toBeVisible();
  } finally {
    await empty.stop();
  }
});

test('names the folders of a container when there is no recording in it', async ({ page }) => {
  const folder = mkdtempSync(join(tmpdir(), 'visualizair-empty-'));
  const empty = await startServer([folder], [], { VISUALIZAIR_CONTAINER: '1' });
  try {
    await page.goto(empty.address);
    await expect(page.getByRole('heading', { name: 'No recording here yet' })).toBeVisible();
    await expect(page.locator('.welcome')).toContainText('/import');
    // Commands for a terminal that the user does not have there.
    await expect(page.locator('.welcome')).not.toContainText('visualizair import');
    await expect(page.locator('.welcome')).not.toContainText('visualizair serve');
  } finally {
    await empty.stop();
  }
});

for (const [name, width, height] of [
  ['1280x720', 1280, 720],
  ['1280x720 at 200 %', 640, 360],
  ['1920x1080 at 200 %', 960, 540],
] as const) {
  test(`fits into ${name}`, async ({ page, viewer }) => {
    await viewer.click(...ACROSS);
    await expect(viewer.details()).toBeVisible();
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(300);
    const outside = await page.evaluate(() => {
      const visible = [
        ...document.querySelectorAll<HTMLElement>('.topbar button, .timeline-bar :is(button, select, input)'),
      ].filter((element) => element.offsetParent !== null);
      return visible
        .filter((element) => {
          const { left, right, top, bottom } = element.getBoundingClientRect();
          return left < 0 || top < 0 || right > innerWidth || bottom > innerHeight;
        })
        .map((element) => element.outerHTML.slice(0, 80));
    });
    expect(outside).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);

    await page.keyboard.press('Escape');
    for (const button of await page.locator('[popovertarget]:visible').all()) {
      const at = (await button.boundingBox())!;
      await button.click();
      const panel = (await page.locator(':popover-open').boundingBox())!;
      // In the window, and next to its button.
      expect(panel.x).toBeGreaterThanOrEqual(0);
      expect(panel.y).toBeGreaterThanOrEqual(0);
      expect(panel.x + panel.width).toBeLessThanOrEqual(width);
      expect(panel.y + panel.height).toBeLessThanOrEqual(height);
      expect(panel.x).toBeLessThanOrEqual(at.x + at.width);
      expect(panel.x + panel.width).toBeGreaterThanOrEqual(at.x);
      await page.keyboard.press('Escape');
      await expect(page.locator(':popover-open')).toHaveCount(0);
    }
  });
}
