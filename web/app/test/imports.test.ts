import { describe, expect, it } from 'vitest';
import {
  areaMistake,
  fileCalled,
  hasRoles,
  importOptions,
  nameMistake,
  NO_ANSWERS,
  questionKey,
  roleOf,
  sizeText,
  splitPath,
  suggestedName,
  typedPath,
  withRole,
} from '../src/imports/request';

it('puts answers where the engine looks for them', () => {
  const answers = {
    ...NO_ANSWERS,
    questions: {
      [questionKey({ option: 'units', key: 'altitude' })]: 'ft',
      [questionKey({ option: 'units', key: 'groundspeed' })]: 'kt',
      [questionKey({ option: 'key', key: null })]: 'track_id',
      [questionKey({ option: 'columns', key: 'time' })]: ' ',
    },
    area: [5, 47, 16, 55],
    source: ' Own receiver ',
  };
  expect(importOptions(answers)).toEqual({
    units: { altitude: 'ft', groundspeed: 'kt' },
    key: 'track_id',
    area: { west: 5, south: 47, east: 16, north: 55 },
    source_name: 'Own receiver',
  });
  expect(importOptions(NO_ANSWERS)).toEqual({});
});

it('lets a column get a meaning and a unit, each only once', () => {
  const roles = [
    { role: 'altitude', units: ['ft', 'm'] },
    { role: 'callsign', units: [] },
  ];
  expect(hasRoles(NO_ANSWERS, roles)).toBe(false);
  let answers = withRole(NO_ANSWERS, 'FL', 'altitude', '', roles);
  answers = withRole(answers, 'FL', 'altitude', 'ft', roles);
  expect(hasRoles(answers, roles)).toBe(true);
  expect(roleOf(answers, 'FL', roles)).toEqual({ role: 'altitude', unit: 'ft' });
  expect(importOptions(answers)).toEqual({ columns: { altitude: 'FL' }, units: { altitude: 'ft' } });
  // Another column takes the meaning over, and its unit has to be found again.
  answers = withRole(answers, 'H', 'altitude', '', roles);
  expect(roleOf(answers, 'FL', roles).role).toBe('');
  expect(importOptions(answers)).toEqual({ columns: { altitude: 'H' } });
  expect(importOptions(withRole(answers, 'H', 'callsign', '', roles))).toEqual({
    columns: { callsign: 'H' },
  });
  expect(importOptions(withRole(answers, 'H', '', '', roles))).toEqual({});
});

it('checks an area', () => {
  expect(areaMistake([null, null, null, null])).toBeNull();
  expect(areaMistake([5, null, 16, 55])).toContain('all four');
  expect(areaMistake([5, 55, 16, 47])).toContain('smaller');
  expect(areaMistake([170, -20, -170, 0])).toBeNull(); // across the 180th meridian
  expect(areaMistake([5, 47, 200, 55])).toContain('180');
});

describe('the name of a dataset', () => {
  it('comes from the files', () => {
    expect(suggestedName(['/data/München day 1.csv.gz', '/data/b.csv'])).toBe('Munchen-day-1');
    expect(suggestedName(['C:\\data\\recordings'])).toBe('recordings');
    expect(suggestedName(['/data/***.csv'])).toBe('');
    expect(suggestedName(['/data/aux.csv'])).toBe('aux-data');
    expect(suggestedName(['/data/Con.2025.csv'])).toBe('Con-data.2025');
    expect(suggestedName(['/data/auxiliary.csv'])).toBe('auxiliary');
  });
  it('has to work as a folder', () => {
    expect(nameMistake('germany-day.2')).toBeNull();
    for (const name of ['', '.hidden', 'a/b', 'a b', '-x', 'aux', 'NUL', 'com1.2025'])
      expect(nameMistake(name)).not.toBeNull();
    for (const name of ['auxiliary', 'com0', 'my.aux', 'nul-1']) expect(nameMistake(name)).toBeNull();
  });
});

it('reads paths of both kinds, and writes sizes', () => {
  expect(splitPath('/data/a.csv')).toEqual({ folder: '/data', name: 'a.csv' });
  expect(splitPath('C:\\data\\a.csv')).toEqual({ folder: 'C:\\data', name: 'a.csv' });
  expect(splitPath('D:\\a.csv')).toEqual({ folder: 'D:\\', name: 'a.csv' });
  expect(splitPath('/a.csv')).toEqual({ folder: '/', name: 'a.csv' });
  expect([0, 999, 1000, 999_700, 12_345_678].map(sizeText)).toEqual([
    '0 B',
    '999 B',
    '1.0 kB',
    '1.0 MB',
    '12 MB',
  ]);
});

it('takes a path as the Explorer of Windows copies it', () => {
  expect(typedPath(' "C:\\My data\\a.csv" ')).toBe('C:\\My data\\a.csv');
  expect(typedPath('/data/a "b".csv')).toBe('/data/a "b".csv');
});

it('finds a file under another spelling, but only if it can be no other', () => {
  const files = ['states.csv', 'Day.csv', 'day.csv', 'Flu\u0308ge.csv'].map((name) => ({ name }));
  expect(fileCalled(files, 'States.CSV')?.name).toBe('states.csv');
  expect(fileCalled(files, 'day.csv')?.name).toBe('day.csv');
  expect(fileCalled(files, 'DAY.csv')).toBeUndefined();
  expect(fileCalled(files, 'Fl\u00fcge.csv')?.name).toBe('Flu\u0308ge.csv');
  expect(fileCalled(files, 'other.csv')).toBeUndefined();
});
