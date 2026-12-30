import { expect, it } from 'vitest';
import type { AnalysisScope } from '@visualizair/sdk';
import { contentText, exportRequest, FIRST_CHOICE, limitsPositions, roughly } from '../src/exports/request';

const all: AnalysisScope = {
  ...{ flightBits: null, start: null, end: null, altitudeMin: null, altitudeMax: null, recurring: null },
};
const what = { dataset: 'day', version: 'v1', scope: all, filters: ['Type: A320'] };

it('asks for positions where a format is nothing without them', () => {
  const flightsOnly = { ...FIRST_CHOICE, points: false };
  expect(exportRequest(flightsOnly, what)).toEqual({
    ...{ format: 'parquet', level: 'raw', points: false, wholeFlights: false },
    ...{ version: 'v1', scope: all, filters: ['Type: A320'] },
  });
  for (const format of ['geojson', 'traffic'] as const)
    expect(exportRequest({ ...flightsOnly, format }, what).points).toBe(true);
});

it('offers whole flights only if time or altitude cut them', () => {
  expect(limitsPositions(all)).toBe(false);
  expect(limitsPositions({ ...all, flightBits: 'AA==' })).toBe(false);
  expect(limitsPositions({ ...all, altitudeMin: 0 })).toBe(true);
  expect(limitsPositions({ ...all, recurring: { days: [5], from: null, to: null, zone: 'UTC' } })).toBe(true);
});

it('says how much it will be', () => {
  const size = { flights: 1204, rows: 383_412, bytes: 12_100_000, withoutLabels: null, labelColumns: null };
  const preview = { ...size, redistributable: true, licence: [] };
  expect(contentText({ ...preview, unpacked: 12_100_000 }, FIRST_CHOICE)).toBe(
    '1,204 flights with about 380,000 positions. The file has about 12 MB.',
  );
  const csv = { ...FIRST_CHOICE, format: 'csv' as const };
  expect(contentText({ ...preview, unpacked: 60_000_000 }, csv)).toMatch(/about 12 MB, 60 MB unpacked\.$/);
  expect(contentText({ ...preview, unpacked: 0, rows: 2_000_000 }, csv)).toContain('Excel shows only');
  const one = { ...preview, flights: 1, rows: 0, unpacked: 0 };
  expect(contentText(one, { ...csv, points: false })).toMatch(/^1 flight\. /);
});

it('rounds to two digits', () => {
  expect([0, 7, 99, 104, 38_341_234].map(roughly)).toEqual([0, 7, 99, 100, 38_000_000]);
});
