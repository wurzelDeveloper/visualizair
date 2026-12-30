// @vitest-environment happy-dom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import {
  ApiError,
  type EstimateRequest,
  type Job,
  type RecordingSource,
  type SourcesAnswer,
} from '@visualizair/sdk';
import { DownloadForm } from '../src/downloads/DownloadForm';
import { Running } from '../src/downloads/Running';
import { useDownload } from '../src/downloads/useDownload';
import { ServicesContext } from '../src/hooks';

const DAYS: RecordingSource = {
  ...{
    id: 'days',
    title: 'Days',
    note: 'Whole days.',
    url: 'https://days.example.org',
    hosts: ['days.example.org'],
  },
  licence: { name: 'CC0-1.0', attribution: null, url: null },
  ...{ area: 'optional', terms: '', keys: [], keysUrl: '', plugin: 'invented' },
  schema: {
    properties: {
      date: { type: 'string', format: 'date', title: 'Day (UTC)', default: '2026-05-01' },
      hours: { type: 'integer', title: 'Hours', default: 2, minimum: 1, maximum: 12 },
    },
  },
};
const LIVE: RecordingSource = {
  ...DAYS,
  ...{
    id: 'live',
    title: 'Live',
    area: 'required',
    terms: 'Only for tests. See https://live.example.org/terms.',
  },
  keysUrl: 'https://live.example.org/keys',
  keys: [
    { variable: 'LIVE_USER', title: 'User', hint: 'Any name', secret: false, state: null },
    { variable: 'LIVE_KEY', title: 'Key', hint: '', secret: true, state: null },
  ],
};
const answerOf = (sources: RecordingSource[], more: Partial<SourcesAnswer> = {}): SourcesAnswer => ({
  ...{ online: true, enabled: true, reason: null, keysHere: true, keysProblem: null, sources },
  keyCommand: 'visualizair keys set VARIABLE',
  ...more,
});
const withKeys = (state: 'file' | 'environment' | null): RecordingSource => ({
  ...LIVE,
  keys: LIVE.keys.map((key) => ({ ...key, state })),
});

beforeEach(() => void vi.useFakeTimers());
const ended: (() => void)[] = [];
afterEach(() => {
  ended.splice(0).forEach((end) => end());
  vi.useRealTimers();
});

async function show(first: SourcesAnswer, datasets: string[] = []) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const sources = {
    jobs: () => Promise.resolve([]),
    estimate: vi.fn((id: string, { options }: EstimateRequest) =>
      Promise.resolve({
        text: `About ${String(options.hours)} MB.`,
        size: null,
        name: `${id}-${String(options.date)}`,
      }),
    ),
    start: vi.fn((_source: string, _request: unknown) => new Promise<Job>(() => undefined)),
    saveKeys: vi.fn((_keys: Record<string, string | null>) => Promise.resolve()),
  };
  const viewer = { place: 'recording', visibleBox: () => [8.001, 52, 12, 54.999] };
  let change!: (answer: SourcesAnswer) => void;
  const refresh = vi.fn(() => Promise.resolve());
  function Probe() {
    const [answer, setAnswer] = useState(first);
    change = setAnswer;
    const none = () => undefined;
    const process = useDownload({ onDone: none, onFailed: none, onCancelled: none, onRefused: none });
    return <DownloadForm {...{ answer, refresh, process, datasets }} />;
  }
  const place = document.body.appendChild(document.createElement('div'));
  const root = createRoot(place);
  ended.push(() => act(() => root.unmount()));
  ended.push(() => place.remove());
  await act(async () =>
    root.render(
      <ServicesContext value={{ sources, viewer } as never}>
        <Probe />
      </ServicesContext>,
    ),
  );
  const wait = (ms = 1000) => act(() => vi.advanceTimersByTimeAsync(ms));
  await wait();
  const field = (label: string) => {
    const wanted = [...place.querySelectorAll('label')].find((entry) => entry.textContent!.trim() === label);
    const found =
      wanted && (wanted.htmlFor ? document.getElementById(wanted.htmlFor) : wanted.querySelector('input'));
    return found as HTMLInputElement | undefined;
  };
  return {
    ...{ place, sources, refresh, wait, field },
    change: (answer: SourcesAnswer) => act(async () => change(answer)),
    type: (label: string, value: string) =>
      act(async () => {
        const input = field(label)!;
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value);
        input.dispatchEvent(new Event('input', { bubbles: true }));
      }),
    click: (text: string) =>
      act(async () => {
        const buttons = [...place.querySelectorAll('button')];
        const found = buttons.find((button) => button.textContent!.trim() === text) ?? field(text);
        found!.click();
      }),
    text: () => place.textContent!,
  };
}

it('proposes a name that follows the choices until somebody types one', async () => {
  const { field, type, wait, click, sources, text } = await show(answerOf([DAYS]), ['days-2026-05-01']);
  expect(field('Day (UTC)')!.type).toBe('date');
  expect(field('Name')!.value).toBe('days-2026-05-01-2');
  expect(text()).toContain('About 2 MB.');
  await type('Day (UTC)', '2026-05-03');
  expect(sources.estimate).toHaveBeenCalledTimes(1);
  await wait();
  expect(sources.estimate).toHaveBeenCalledTimes(2);
  expect(field('Name')!.value).toBe('days-2026-05-03');
  await type('Name', 'mine');
  await type('Hours', '5');
  await wait();
  expect(field('Name')!.value).toBe('mine');
  await click('Download');
  expect(sources.start).toHaveBeenCalledWith('days', {
    ...{ options: { date: '2026-05-03', hours: 5 }, area: null },
    ...{ name: 'mine', overwrite: false, terms: false },
  });
});

it('asks for a name itself if somebody is faster than the estimate', async () => {
  const { type, click, sources } = await show(answerOf([DAYS]));
  await type('Day (UTC)', '2026-05-09');
  await click('Download');
  expect(sources.start).toHaveBeenCalledWith('days', expect.objectContaining({ name: 'days-2026-05-09' }));
});

it('does not start with a mistake, and says it beside the field', async () => {
  const { type, click, sources, place, text } = await show(answerOf([DAYS]), ['mine']);
  await type('Hours', '13');
  // While somebody types, only there where the estimate is missing.
  expect(place.querySelector('.cost .hint')!.textContent).toBe('Hours: Has to be 1 to 12.');
  expect(place.querySelector('.mistake')).toBeNull();
  await click('Download');
  expect(place.querySelector('.param .mistake')!.textContent).toBe('Has to be 1 to 12.');
  expect(place.querySelector('.cost')!.textContent).toBe('');
  await type('Hours', '3');
  await type('Day (UTC)', '');
  await click('Download');
  expect(text()).toContain('Choose a day.');
  await type('Day (UTC)', '2026-05-01');
  await type('Name', 'mine');
  await click('Download');
  expect(text()).toContain('There is a recording with this name already.');
  expect(sources.start).not.toHaveBeenCalled();
  await act(async () => place.querySelector<HTMLInputElement>('.check input')!.click());
  await click('Download');
  expect(sources.start).toHaveBeenCalledWith(
    'days',
    expect.objectContaining({ name: 'mine', overwrite: true }),
  );
});

it('shows what the source says about a choice, as a mistake only after an attempt', async () => {
  const { sources, wait, type, place, click, text } = await show(answerOf([DAYS]));
  sources.estimate.mockRejectedValue(new ApiError('Choose an area or an airport.', 422, 'area'));
  await type('Hours', '4');
  await wait();
  expect(place.querySelector('.cost .hint')!.textContent).toBe('Choose an area or an airport.');
  expect(place.querySelector('.area-choice .hint')!.textContent).toContain('Needed with these choices.');
  expect(text()).not.toContain('May stay empty');
  expect(place.querySelector('.mistake')).toBeNull();
  await click('Download');
  expect(place.querySelector('.area-choice .mistake')!.textContent).toBe('Choose an area or an airport.');
  expect(text().match(/Choose an area or an airport/g)).toHaveLength(1);
  expect(sources.start).not.toHaveBeenCalled();
});

it('folds what few people need, and opens it where something is set or wrong', async () => {
  const properties = {
    ...(DAYS.schema.properties as object),
    squawk: { type: 'string', title: 'Codes', default: '', maxLength: 100, advanced: true },
    top: {
      ...{ type: 'integer', title: 'Highest altitude [ft]', default: 0, minimum: 0, maximum: 60000 },
      advanced: true,
    },
  };
  const source: RecordingSource = { ...DAYS, id: 'many', title: 'Many', schema: { properties } };
  const { place, type, click, field, sources, wait, text } = await show(answerOf([source, DAYS]));
  const fold = () => place.querySelector<HTMLDetailsElement>('details.more-options');
  expect(fold()!.open).toBe(false);
  expect([...fold()!.querySelectorAll('.name')].map((name) => name.textContent)).toEqual([
    ...['Codes', 'Highest altitude'],
  ]);
  expect(field('Codes')!.closest('.param')!.classList).toContain('long');
  await type('Highest altitude', '70000');
  await click('Download');
  expect(fold()!.open).toBe(true);
  expect(document.activeElement).toBe(field('Highest altitude'));
  await type('Highest altitude', '10000');
  expect(text()).toContain('More options (1 set)');
  await wait();
  await click('Download');
  expect(sources.start).toHaveBeenCalledWith(
    'many',
    expect.objectContaining({ options: { date: '2026-05-01', hours: 2, squawk: '', top: 10000 } }),
  );
  await click('Days');
  expect(fold()).toBeNull();
  await click('Many');
  // What is set is never out of sight.
  expect(fold()!.open).toBe(true);
});

it('marks a source that lets only some people in', async () => {
  const keysUrl = 'https://closed.example.org/apply';
  const closed: RecordingSource = { ...DAYS, id: 'closed', title: 'Closed', keysUrl };
  const { place, click, change } = await show(answerOf([DAYS, closed, LIVE]));
  const marks = [...place.querySelectorAll('.source-list label')].map((label) => label.textContent);
  expect(marks).toEqual(['Days', 'Closedneeds access', 'Liveneeds your own key']);
  await click('Closedneeds access');
  const link = () => place.querySelector(`.source-list a[href="${keysUrl}"]`);
  expect(link()!.textContent).toBe('Where to apply for access');
  await change(answerOf([DAYS, { ...closed, note: `Apply at ${keysUrl}.` }, LIVE]));
  expect(link()!.textContent).toBe(keysUrl);
});

it('needs keys, an area and the consent of the user before it starts', async () => {
  const { place, click, text, field, type, sources, refresh, change, wait } = await show(answerOf([LIVE]));
  expect(place.querySelector('.keys a')!.getAttribute('href')).toBe('https://live.example.org/keys');
  await click('Download');
  expect(text()).toContain('Save both keys first.');
  expect(text()).toContain('This source needs an area.');
  expect(text()).toContain('Agree to the terms first.');
  expect(document.activeElement).toBe(field('User'));

  expect([field('User')!.type, field('Key')!.type]).toEqual(['text', 'password']);
  expect(field('Key')!.autocomplete).toBe('off');
  await type('User', 'somebody');
  await click('Save keys');
  expect(text()).toContain('Fill in “Key”.');
  await type('Key', ' my-secret-key ');
  // Enter saves the keys, and does not start anything.
  await act(async () => {
    field('Key')!.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
    );
  });
  expect(sources.saveKeys).toHaveBeenCalledWith({ LIVE_USER: 'somebody', LIVE_KEY: 'my-secret-key' });
  expect(refresh).toHaveBeenCalled();
  expect([field('User')!.value, field('Key')!.value]).toEqual(['', '']);
  await change(answerOf([withKeys('file')]));
  expect(text()).toContain('Key saved on this computer');
  expect(field('Key')).toBeUndefined();

  await click('Use the map’s view');
  await click('I agree to these terms');
  await wait();
  await click('Download');
  expect(sources.start).toHaveBeenCalledWith(
    'live',
    expect.objectContaining({ area: { west: 8, south: 52, east: 12, north: 55 }, terms: true }),
  );
  expect(JSON.stringify(sources.start.mock.calls)).not.toContain('my-secret-key');
});

it('forgets and changes keys, but not those of the environment', async () => {
  const { click, sources, text, field, change } = await show(answerOf([withKeys('file')]));
  await click('Change…');
  expect(field('Key')!.value).toBe('');
  await click('Keep the old');
  await click('Forget both keys');
  expect(sources.saveKeys).toHaveBeenCalledWith({ LIVE_USER: null, LIVE_KEY: null });
  await change(answerOf([withKeys('environment')]));
  expect(text()).toContain('From the environment variable LIVE_KEY');
  expect(text()).not.toContain('Forget');
});

it('names the command where the page must not take keys', async () => {
  const command = 'docker exec -it 1a visualizair keys set VARIABLE';
  const { text, place } = await show(answerOf([LIVE], { keysHere: false, keyCommand: command }));
  expect(text()).toContain('docker exec -it 1a visualizair keys set live');
  expect(place.querySelector('input[type=password]')).toBeNull();
  expect(text()).toContain('Look again');
});

it('says why nothing can be downloaded, and lets nobody try', async () => {
  const reason = 'The server was started with --offline, so nothing is downloaded.';
  const { place, text } = await show(answerOf([DAYS], { online: false, enabled: false, reason }));
  expect(text()).toContain(reason);
  expect(place.querySelector('fieldset')!.disabled).toBe(true);
  expect(place.querySelector<HTMLButtonElement>('button[type=submit]')!.disabled).toBe(true);
});

it('opens a sign-in only at a safe address', async () => {
  const place = document.body.appendChild(document.createElement('div'));
  const root = createRoot(place);
  ended.push(() => act(() => root.unmount()));
  const showJob = (url: string) => {
    const signIn = { url, text: 'Live asks you to sign in.' };
    const job = {
      id: '1',
      title: 'Download x',
      state: 'running',
      progress: 0,
      text: '',
      source: 'Live',
      signIn,
    };
    return act(() => root.render(<Running jobs={[job as Job]} onCancel={() => undefined} />));
  };
  await showJob('https://live.example.org/one-time');
  const link = place.querySelector('a')!;
  expect(link.textContent).toBe('Sign in at live.example.org');
  expect([link.target, link.rel]).toEqual(['_blank', 'noopener noreferrer']);
  await showJob('javascript:alert(1)');
  expect(place.querySelector('a')).toBeNull();
  expect(place.textContent).toContain('is not safe');
});
