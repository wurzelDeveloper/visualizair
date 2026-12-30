import { expect, it } from 'vitest';
import type { RecordingSource } from '@visualizair/sdk';
import { fieldsOf } from '../src/analyses/schema';
import {
  areaOfView,
  areaText,
  choicesText,
  inWords,
  keyCommand,
  originOf,
  proposedName,
  safeAddress,
  sourceArea,
  withAddresses,
} from '../src/downloads/request';

const source = {
  ...{ id: 'far-away', title: 'Far away' },
  schema: {
    properties: {
      date: { type: 'string', format: 'date', title: 'Day (UTC)', default: '2026-05-01' },
      hours: { type: 'integer', title: 'Length [h]', default: 1 },
      airport: { type: 'string', title: 'Airport', default: '' },
    },
  },
} as unknown as RecordingSource;

it('calls an option as the form does, in what the server says about it', () => {
  const [field] = fieldsOf({ properties: { squawk: { type: 'string', title: 'Codes' } } });
  expect(inWords('squawk: needs four digits.', field)).toBe('Codes: needs four digits.');
  expect(inWords('squawk: needs four digits.', field, true)).toBe('Needs four digits.');
  expect(inWords('squawk must be a text, not 1.', field, true)).toBe('Codes must be a text, not 1.');
  expect(inWords('squawks of 1950 are not known.', field)).toBe('squawks of 1950 are not known.');
  expect(inWords('Choose an area.', undefined)).toBe('Choose an area.');
});

it('sends an area only with all four sides', () => {
  expect(sourceArea([9, 53, 10, 54])).toEqual({ west: 9, south: 53, east: 10, north: 54 });
  expect(sourceArea([9, 53, null, 54])).toBeNull();
  expect(sourceArea([null, null, null, null])).toBeNull();
});

it('takes the view of the map a little larger, but not larger than the world', () => {
  expect(areaOfView([8.1234, 52.0001, 12.999, 53.9])).toEqual([8.12, 52, 13, 53.9]);
  expect(areaOfView([-180, -89.999, 180, 89.999])).toEqual([-180, -90, 180, 90]);
  expect(areaOfView([170.005, -20, -170.005, -10])).toEqual([170, -20, -170, -10]);
});

it('proposes a name that is a folder on every system and not taken', () => {
  expect(proposedName('adsblol-2026-12-29', [])).toBe('adsblol-2026-12-29');
  expect(proposedName('Day', ['day', 'day-2'])).toBe('Day-3');
  expect(proposedName('two words+more', [])).toBe('two-words-more');
});

it('makes links of addresses, and only of those that are safe', () => {
  expect(withAddresses('Apply at https://example.org/a?b=1. Then wait (see https://example.org/c).')).toEqual(
    [
      { text: 'Apply at ', href: null },
      { text: 'https://example.org/a?b=1', href: 'https://example.org/a?b=1' },
      { text: '. Then wait (see ', href: null },
      { text: 'https://example.org/c', href: 'https://example.org/c' },
      { text: ').', href: null },
    ],
  );
  expect(withAddresses('http://example.org and javascript:alert(1)')).toEqual([
    { text: 'http://example.org and javascript:alert(1)', href: null },
  ]);
  for (const address of ['http://example.org', 'javascript:alert(1)', 'data:text/html,x', '', '/api/keys'])
    expect(safeAddress(address)).toBeNull();
  expect(safeAddress('https://example.org:444/x')).toEqual({
    href: 'https://example.org:444/x',
    host: 'example.org:444',
  });
});

it('names the source in the command for its keys', () => {
  expect(keyCommand('docker exec -it 1a visualizair keys set VARIABLE', source)).toBe(
    'docker exec -it 1a visualizair keys set far-away',
  );
});

it('reads where a recording was downloaded, whoever wrote it', () => {
  const download = {
    ...{
      source: 'far-away',
      title: 'Far away',
      time: '2026-12-30T12:00:00+00:00',
      plugin: 'x',
      url: 'https://a.de',
    },
    options: { date: '2026-05-02', hours: 3, airport: '' },
    area: { west: 9, south: 53, east: 10, north: 54 },
    notes: ['An hour is missing.', 5],
  };
  const origin = originOf({ download })!;
  expect(origin).toMatchObject({ title: 'Far away', time: Date.UTC(2026, 11, 30, 12) / 1000 });
  expect(origin.notes).toEqual(['An hour is missing.']);
  expect(areaText(origin.area!)).toBe('9 to 10 degrees east, 53 to 54 degrees north');
  expect(choicesText(origin, [source])).toBe('Day (UTC): 2026-05-02 · Length: 3 h');
  // Without the plugin that brought the source.
  expect(choicesText(origin, [])).toBe('date: 2026-05-02 · hours: 3');

  expect(originOf({})).toBeNull();
  expect(originOf({ download: 'yes' })).toBeNull();
  expect(originOf({ download: { time: 'soon', options: 7, area: { west: 1 }, notes: 'none' } })).toEqual({
    ...{ source: '', title: 'a source without a name', time: null, options: {}, area: null, notes: [] },
  });
});
