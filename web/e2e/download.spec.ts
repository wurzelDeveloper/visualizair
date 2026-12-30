import { cpSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Page } from '@playwright/test';
import { expect, startServer, tabKey, test as base } from './fixtures';
import { remove, REPOSITORY, WORK } from './paths';

/** Two sources that nobody else has. One of them needs a key. Nothing here uses the internet. */
const PLUGINS = join(REPOSITORY, 'packages/visualizair-server/tests/download_plugins');
const MANY_OPTIONS = ['--plugins', join(import.meta.dirname, 'plugins/manyoptions')];
const LIVE = 'invented-live-2026-05-01';
const DAYS = 'invented-days-2026-05-01';
const SECRET = 'my-very-own-key-4711';

/** A server with these sources, and a folder in which a file says what goes wrong. */
class Invented {
  readonly recordings = mkdtempSync(join(tmpdir(), 'visualizair-download-'));
  private readonly folder = mkdtempSync(join(tmpdir(), 'visualizair-invented-'));
  private server: Awaited<ReturnType<typeof startServer>> | null = null;

  async start(options: string[] = [], environment: Record<string, string> = {}): Promise<void> {
    this.server = await startServer([this.recordings], ['--plugins', PLUGINS, ...options], {
      INVENTED_DOWNLOADS: this.folder,
      ...environment,
    });
  }

  get address(): string {
    return this.server!.address;
  }

  /** After the first half of the next download. */
  behaves(how: string): void {
    writeFileSync(join(this.folder, 'behaviour.txt'), how);
  }

  happens(name: string): void {
    writeFileSync(join(this.folder, name), '');
  }

  /** What the source was asked for. */
  asked(): Record<string, unknown>[] {
    const file = join(this.folder, 'asked.jsonl');
    if (!existsSync(file)) return [];
    const lines = readFileSync(file, 'utf8').trim().split('\n');
    return lines.map((line) => JSON.parse(line) as Record<string, unknown>);
  }

  async stop(): Promise<void> {
    await this.server?.stop();
    remove(this.recordings);
    remove(this.folder);
  }
}

const test = base.extend<{ invented: Invented }>({
  invented: async ({ page }, use) => {
    const invented = new Invented();
    await use(invented);
    // It would complain about the server that is gone.
    await page.goto('about:blank').catch(() => undefined);
    await invented.stop();
  },
});
test.setTimeout(90_000);

const dialogOf = (page: Page) => page.getByRole('dialog', { name: 'Add a recording' });
const download = (page: Page) => dialogOf(page).getByRole('button', { name: 'Download', exact: true }).last();
const menu = (page: Page) => page.locator('.topbar button.dataset');
const LONG = { timeout: 30_000 };

async function openForm(page: Page): Promise<void> {
  const button = page.getByRole('button', { name: 'Download flights…' });
  await expect(page.locator('.welcome, .topbar button.dataset').first()).toBeVisible();
  if (!(await page.locator('.welcome').isVisible())) await menu(page).click();
  await button.click();
  await expect(dialogOf(page)).toBeVisible();
}

test('downloads a recording, opens it, and says where it is from', async ({ page, invented, problems }) => {
  await invented.start();
  await page.goto(invented.address);
  await openForm(page);
  const dialog = dialogOf(page);
  await expect(dialog.getByRole('radio', { name: 'Invented days' })).toBeChecked();
  await expect(dialog).toContainText('About 4 MB, which nobody sends.');
  await dialog.getByLabel('Day (UTC)').fill('2026-05-02');
  await dialog.getByLabel('Flights').fill('6');
  await expect(dialog).toContainText('About 6 MB, which nobody sends.');
  await expect(dialog.getByRole('textbox', { name: 'Name' })).toHaveValue('invented-days-2026-05-02');
  await dialog.getByRole('textbox', { name: 'West in degrees' }).fill('9');
  await dialog.getByRole('textbox', { name: 'South in degrees' }).fill('53');
  await dialog.getByRole('textbox', { name: 'East in degrees' }).fill('10');
  await download(page).click();
  await expect(dialog).toContainText('An area needs all four sides.');
  await dialog.getByRole('textbox', { name: 'North in degrees' }).fill('54');
  await download(page).click();

  await expect(page).toHaveURL(/#invented-days-2026-05-02$/, LONG);
  await expect(dialog).toBeHidden();
  await expect(page.locator('.flight-count p')).toContainText('6');
  await expect(page.locator('.notice')).toContainText(
    'About the download of “invented-days-2026-05-02”: The invented hour 03:00 is missing.',
  );
  await page.getByRole('button', { name: 'Close this message' }).click();

  const source = page.getByRole('button', { name: 'Source and licence of the data' });
  await expect(source).toContainText('Invented days');
  await source.click();
  const details = page.locator('.popover.sources');
  await expect(details).toContainText('The inventor of the flights');
  await expect(details).toContainText(
    'Day (UTC): 2026-05-02 · Start (UTC): 10:00 · Flights: 6 · Positions: coarse',
  );
  await expect(details).toContainText('Area: 9 to 10 degrees east, 53 to 54 degrees north');
  await expect(details).toContainText('The invented hour 03:00 is missing.');
  await page.keyboard.press('Escape');

  // It is said once. The next one of this day gets a name of its own.
  await page.reload();
  await expect(page.locator('.flight-count p')).toContainText('6');
  await expect(page.locator('.notice')).toBeHidden();
  await openForm(page);
  await dialog.getByLabel('Day (UTC)').fill('2026-05-02');
  await expect(dialog.getByRole('textbox', { name: 'Name' })).toHaveValue('invented-days-2026-05-02-2');
  expect(problems).toEqual([]);
});

test('takes a key, and shows it nowhere', async ({ page, invented }) => {
  await invented.start();
  const answers: Promise<string>[] = [];
  page.on('response', (response) => {
    if (response.url().includes('/api/')) answers.push(response.text().catch(() => ''));
  });
  const messages: string[] = [];
  page.on('websocket', (socket) =>
    socket.on('framereceived', ({ payload }) => messages.push(String(payload))),
  );
  await page.goto(invented.address);
  await openForm(page);
  const dialog = dialogOf(page);
  await dialog.getByRole('radio', { name: /Invented live/ }).check();
  await expect(dialog.getByRole('link', { name: 'invented.example.org/keys' })).toBeVisible();
  await download(page).click();
  await expect(dialog).toContainText('Save both keys first.');
  await expect(dialog).toContainText('This source needs an area.');
  await expect(dialog).toContainText('Agree to the terms first.');
  await expect(dialog.getByLabel('Name of the user')).toBeFocused();

  const save = async (key: string) => {
    await dialog.getByLabel('Name of the user').fill('somebody');
    await dialog.getByLabel('Key', { exact: true }).fill(key);
    await dialog.getByLabel('Key', { exact: true }).press('Enter');
    await expect(dialog.getByText('Key saved on this computer')).toHaveCount(2);
  };
  await save(`${SECRET}-wrong`);
  const sides = ['West', 'South', 'East', 'North'];
  for (const [i, value] of ['9', '53', '10', '54'].entries())
    await dialog.getByRole('textbox', { name: `${sides[i]} in degrees` }).fill(value);
  await dialog.getByLabel('I agree to these terms').check();
  await download(page).click();
  await expect(dialog).toContainText('Invented live does not accept your key.', LONG);

  // The choices are still there, and so is the consent: it is the same download.
  await dialog.getByRole('button', { name: 'Change…' }).click();
  await save(SECRET);
  await expect(dialog).not.toContainText('does not accept your key');
  invented.behaves('leak message');
  await download(page).click();
  await expect(dialog).toContainText('https://invented.example.org/data?key=*** does not answer', LONG);
  invented.behaves('leak note');
  await download(page).click();
  await expect(page).toHaveURL(new RegExp(`#${LIVE}$`), LONG);
  await expect(page.locator('.notice')).toContainText('key=***');

  const kept = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  const all = [...(await Promise.all(answers)), ...messages, kept, await page.content(), page.url()].join(
    '\n',
  );
  expect(all).toContain(LIVE);
  expect(all).not.toContain(SECRET);

  await openForm(page);
  // The consent was for one download.
  await expect(dialog.getByLabel('I agree to these terms')).not.toBeChecked();
  await dialog.getByRole('button', { name: 'Forget both keys' }).click();
  await expect(dialog.getByRole('heading', { name: 'This source needs your own keys' })).toBeVisible();
});

test('shows where to sign in, also after the page was loaded again', async ({ page, invented, problems }) => {
  cpSync(join(WORK, 'datasets', 'day'), join(invented.recordings, 'day'), { recursive: true });
  await invented.start();
  await page.goto(invented.address);
  await openForm(page);
  const dialog = dialogOf(page);
  invented.behaves('sign in signed');
  await download(page).click();
  const link = page.getByRole('link', { name: 'Sign in at invented.example.org' });
  await expect(dialog).toContainText('Invented asks you to sign in.', LONG);
  await expect(link).toHaveAttribute('href', /^https:\/\/invented\.example\.org\/sign-in\/one-time/);
  await expect(link).toHaveAttribute('target', '_blank');
  await expect(link).toHaveAttribute('rel', 'noopener noreferrer');

  await dialog.getByRole('button', { name: 'Close' }).last().click();
  await expect(page.locator('.notice')).toContainText('Invented asks you to sign in.');
  await page.reload();
  await expect(page.locator('.notice').getByRole('link')).toBeVisible();
  await page.getByRole('button', { name: 'Sign in to download' }).click();
  await expect(dialog).toContainText('Waiting for your sign-in');
  await dialog.getByRole('button', { name: 'Close' }).last().click();

  invented.happens('signed');
  await expect(page.locator('.notice')).toContainText(`The download of “${DAYS}” is done.`, LONG);
  await expect(link).toBeHidden();
  await page.getByRole('button', { name: 'Open it' }).click();
  await expect(page).toHaveURL(new RegExp(`#${DAYS}$`));
  // The source has written the address into a note. It was for one person.
  await expect(page.locator('.notice')).toContainText(`About the download of “${DAYS}”: Signed in at ***`);
  // It is not to be taken for something about the next recording.
  await menu(page).click();
  await page.getByRole('button', { name: /^day\b/ }).click();
  await expect(page).toHaveURL(/#day$/);
  await expect(page.locator('.notice')).toBeHidden();
  expect(problems).toEqual([]);
});

test('lets a second download wait, cancels one and goes on with it', async ({ page, invented, problems }) => {
  cpSync(join(WORK, 'datasets', 'day'), join(invented.recordings, 'day'), { recursive: true });
  await invented.start();
  await page.goto(invented.address);
  await openForm(page);
  const dialog = dialogOf(page);
  // All of the recording that is open is in sight, see make_dataset.py.
  await dialog.getByRole('button', { name: 'Use the map’s view' }).click();
  const side = async (name: string) =>
    Number(await dialog.getByRole('textbox', { name: `${name} in degrees` }).inputValue());
  const isAround = async () =>
    (await side('West')) < 8 &&
    (await side('West')) > 3 &&
    (await side('East')) > 12 &&
    (await side('East')) < 17 &&
    (await side('South')) < 49.2 &&
    (await side('South')) > 47 &&
    (await side('North')) > 52.985 &&
    (await side('North')) < 55;
  await expect.poll(isAround).toBe(true);
  await dialog.getByRole('button', { name: 'Empty the area' }).click();

  invented.behaves('until go');
  await download(page).click();
  await expect(dialog).toContainText('Waiting for the second half', LONG);
  await expect(page.getByRole('button', { name: 'Downloading 40 %' })).toBeAttached();

  await dialog.getByRole('button', { name: 'Download something else, too' }).click();
  await expect(dialog).toContainText('1 download not finished yet.');
  await dialog.getByLabel('Day (UTC)').fill('2026-05-03');
  await expect(dialog.getByRole('textbox', { name: 'Name' })).toHaveValue('invented-days-2026-05-03');
  await download(page).click();
  const first = dialog.getByRole('region', { name: `Download ${DAYS}` });
  const second = dialog.getByRole('region', { name: 'Download invented-days-2026-05-03' });
  await expect(second).toContainText('Waits for another download');

  await first.getByRole('button', { name: 'Cancel the download' }).click();
  await expect(first).toBeHidden(LONG);
  await expect(second).toContainText('Waiting for the second half', LONG);
  await second.getByRole('button', { name: 'Cancel the download' }).click();
  await expect(dialog).toContainText('was cancelled. What has arrived stays for a week', LONG);

  invented.happens('go');
  await expect(dialog.getByRole('textbox', { name: 'Name' })).toHaveValue('invented-days-2026-05-03');
  await download(page).click();
  await expect(page).toHaveURL(/#invented-days-2026-05-03$/, LONG);
  expect(invented.asked().map(({ continued }) => continued)).toEqual([false, false, true]);
  expect(problems).toEqual([]);
});

test('tells of a failure whoever has closed the dialog', async ({ page, invented, problems }) => {
  cpSync(join(WORK, 'datasets', 'day'), join(invented.recordings, 'day'), { recursive: true });
  await invented.start();
  await page.goto(invented.address);
  await openForm(page);
  invented.behaves('until go');
  await download(page).click();
  const dialog = dialogOf(page);
  await expect(dialog).toContainText('Waiting for the second half', LONG);
  invented.behaves('break');
  await dialog.getByRole('button', { name: 'Close' }).last().click();
  // What it does was read already, so only the next one breaks.
  invented.happens('go');
  await expect(page.locator('.notice')).toContainText('is done.', LONG);
  await openForm(page);
  await download(page).click();
  await dialog.getByRole('button', { name: 'Close' }).last().click();
  const notice = page.getByRole('alert');
  await expect(notice).toContainText(`The download of “${DAYS}-2” has failed. The connection to`, LONG);
  await notice.getByRole('button', { name: 'Show the download' }).click();
  await expect(dialog).toContainText('The connection to invented.example.org broke.');
  expect(problems).toEqual([]);
});

test('stays clear with many options, and says what a cancelled download has left', async ({
  page,
  invented,
}) => {
  cpSync(join(WORK, 'datasets', 'day'), join(invented.recordings, 'day'), { recursive: true });
  await invented.start(MANY_OPTIONS);
  await page.goto(invented.address);
  await openForm(page);
  const dialog = dialogOf(page);
  const source = dialog.getByRole('radio', { name: 'A closed database needs access' });
  await source.check();
  await expect(dialog.getByRole('link', { name: 'Where to apply for access' })).toHaveAttribute(
    'href',
    'https://closed.example.org/apply',
  );
  // The reason stands where the estimate is missing, before anybody has clicked.
  await expect(dialog.locator('.cost')).toHaveText('Choose an airport, a list of aircraft or an area.');
  await expect(dialog.locator('.area-choice')).toContainText('Needed with these choices.');
  await dialog.getByLabel('Hours').fill('0.7');
  await expect(dialog.locator('.cost')).toHaveText('Hours: Has to be a multiple of 0.5.');
  await dialog.getByLabel('Hours').fill('1.5');
  await dialog.getByLabel('Airport (ICAO code)').fill('EDDH');
  await expect(dialog.locator('.cost')).toHaveText('About 1 query.');
  await expect(dialog.locator('.area-choice')).toContainText('May stay empty.');

  const codes = dialog.getByLabel('Transponder codes');
  await expect(codes).toBeHidden();
  await dialog.getByText('More options').click();
  await codes.fill('7008');
  await dialog.getByText('More options (1 set)').click();
  await expect(codes).toBeHidden();
  await expect(dialog.locator('.cost')).toContainText('Transponder codes: needs codes of four digits');
  // What is wrong comes into sight.
  await download(page).click();
  await expect(codes).toBeFocused();
  await expect(dialog.getByRole('alert')).toHaveText('Needs codes of four digits from 0 to 7, such as 7000.');
  await codes.fill('7000');
  await expect(dialog.locator('.cost')).toHaveText('About 1 query.');

  const cancelled = 'was cancelled. The query may still run. Look at https://closed.example.org/ui';
  await download(page).click();
  await expect(dialog).toContainText('The query runs', LONG);
  await dialog.getByRole('button', { name: 'Cancel the download' }).click();
  await expect(dialog.locator('.cost')).toContainText(cancelled, LONG);
  await expect(dialog.getByRole('link', { name: 'https://closed.example.org/ui' })).toBeVisible();
});

test('works with the keyboard alone, from the airspaces, in a small window', async ({
  page,
  invented,
  problems,
}) => {
  await invented.start();
  await page.setViewportSize({ width: 420, height: 720 });
  await page.goto(invented.address);
  await page.getByRole('button', { name: 'Explore airspaces' }).click();
  await menu(page).focus();
  await page.keyboard.press('Enter');
  const entry = page.getByRole('button', { name: 'Download flights…' });
  await entry.focus();
  await page.keyboard.press('Enter');
  const dialog = dialogOf(page);
  await dialog.getByRole('button', { name: 'Use the map’s view' }).focus();
  await page.keyboard.press('Enter');
  await expect(dialog.getByRole('textbox', { name: 'West in degrees' })).not.toHaveValue('');
  await dialog.getByRole('button', { name: 'Empty the area' }).focus();
  await page.keyboard.press('Enter');
  await expect(dialog.getByRole('textbox', { name: 'West in degrees' })).toHaveValue('');
  // Nothing sticks out to the side.
  const { scrollWidth, clientWidth } = await dialog.evaluate((element) => ({
    scrollWidth: element.scrollWidth,
    clientWidth: element.clientWidth,
  }));
  expect(scrollWidth).toBeLessThanOrEqual(clientWidth);

  await dialog.getByRole('textbox', { name: 'Name' }).focus();
  await page.keyboard.press(tabKey(page));
  await expect(download(page)).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(new RegExp(`#${DAYS}$`), LONG);
  await expect(page.locator('.timeline')).toBeVisible();
  expect(problems).toEqual([]);
});

test('says why nothing is downloaded, and where a key goes instead', async ({ page, invented }) => {
  await invented.start(['--offline']);
  await page.goto(invented.address);
  await openForm(page);
  const dialog = dialogOf(page);
  await expect(dialog).toContainText('The server was started with --offline');
  await expect(download(page)).toBeDisabled();
  await expect(dialog.getByLabel('Day (UTC)')).toBeDisabled();
  await dialog.getByRole('button', { name: 'From files' }).click();
  await expect(dialog.getByRole('textbox', { name: 'Path of a folder or file' })).toBeVisible();
});

test('does not take a key in a container, and says what to type', async ({ page, invented }) => {
  await invented.start([], { VISUALIZAIR_CONTAINER: '1' });
  await page.goto(invented.address);
  await openForm(page);
  const dialog = dialogOf(page);
  await dialog.getByRole('radio', { name: /Invented live/ }).check();
  await expect(dialog.locator('.command')).toContainText(
    /^docker exec -it \S+ visualizair keys .*set invented-live/,
  );
  await expect(dialog.locator('input[type=password]')).toHaveCount(0);
});
