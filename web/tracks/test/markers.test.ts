import { expect, test } from 'vitest';
import type { TrackChunk } from '../src/chunk.ts';
import { MARKER_BYTES, Markers, NO_VALUE, type MarkerOptions } from '../src/markers.ts';
import { chunkOf, EPOCH } from './flights.ts';

function markersAt(time: number, chunks: TrackChunk[], options: Partial<MarkerOptions> = {}) {
  const markers = new Markers();
  markers.update(chunks, {
    cursor: EPOCH + time,
    altitude: [null, null],
    colorBy: null,
    timeOrigin: 0,
    isVisible: () => true,
    ...options,
  });
  const flights = new Uint32Array(markers.data.buffer);
  return Array.from({ length: markers.count }, (_, i) => {
    const at = (i * MARKER_BYTES) / 4;
    const [lon, lat, altitude, heading, value] = markers.data.subarray(at, at + 5);
    return { lon, lat, altitude, degrees: (heading! * 180) / Math.PI, value, flight: flights[at + 5] };
  });
}

const eastbound = {
  flight: 7,
  points: [
    { lon: 10, lat: 50, time: 100, altitude: 1000, speed: 100, rate: 5 },
    { lon: 11, lat: 50, time: 200, altitude: 3000, speed: 200, rate: -5 },
    { lon: 12, lat: 50, time: 400, altitude: 3000 },
  ],
};

test('a marker is where the aircraft is between two points', () => {
  const [marker] = markersAt(150, [chunkOf([eastbound])], { colorBy: 'speed' });
  expect(marker).toMatchObject({ lon: 10.5, lat: 50, altitude: 2000, flight: 7 });
  expect(marker!.degrees).toBeCloseTo(90);
  expect(marker!.value).toBeCloseTo(150);
});

test.each([
  ['altitude', 2000],
  ['vertical_rate', 0],
  ['time', 50],
] as const)('the value for a scale of %s', (colorBy, value) => {
  const [marker] = markersAt(150, [chunkOf([eastbound])], { colorBy, timeOrigin: EPOCH + 100 });
  expect(marker!.value).toBeCloseTo(value);
});

test('there is no value between a known and a missing one', () => {
  const [marker] = markersAt(300, [chunkOf([eastbound])], { colorBy: 'speed' });
  expect(marker!.value).toBe(Math.fround(NO_VALUE));
});

test('rounding to 32 bits hides no marker at the first and the last moment of a flight', () => {
  // Late in a chunk of a whole day, times are rounded to 1/128 s.
  const at = [80_000.783, 86_390.217];
  const points = at.map((time, i) => ({ lon: 10 + i, lat: 50, time }));
  const chunk = chunkOf([{ flight: 7, points }]);
  expect(markersAt(at[0]!, [chunk])).toMatchObject([{ lon: 10 }]);
  expect(markersAt(at[1]!, [chunk])).toMatchObject([{ lon: 11 }]);
  expect(markersAt(at[1]! + 0.1, [chunk])).toEqual([]);
});

test('only flights in the air have a marker', () => {
  const later = {
    flight: 8,
    points: [
      { lon: 1, lat: 1, time: 300 },
      { lon: 2, lat: 2, time: 400 },
    ],
  };
  const chunks = [chunkOf([eastbound, later])];
  const flightsAt = (time: number) => markersAt(time, chunks).map(({ flight }) => flight);
  expect(flightsAt(99)).toEqual([]);
  expect(flightsAt(100)).toEqual([7]);
  expect(flightsAt(350)).toEqual([7, 8]);
  expect(flightsAt(401)).toEqual([]);
});

test('no marker in a hole of the reception', () => {
  const points = (time: number) => [
    { lon: 1, lat: 1, time },
    { lon: 2, lat: 2, time: time + 10 },
  ];
  const chunk = chunkOf([
    { flight: 1, points: points(0) },
    { flight: 1, points: points(100) },
  ]);
  expect(markersAt(5, [chunk])).toHaveLength(1);
  expect(markersAt(50, [chunk])).toHaveLength(0);
  expect(markersAt(105, [chunk])).toHaveLength(1);
});

test('hidden flights and those outside the altitude band have no marker', () => {
  const chunks = [chunkOf([eastbound])];
  expect(markersAt(150, chunks, { isVisible: (flight) => flight !== 7 })).toHaveLength(0);
  expect(markersAt(150, chunks, { altitude: [null, 1900] })).toHaveLength(0);
  expect(markersAt(150, chunks, { altitude: [1900, 2100] })).toHaveLength(1);
  // Exactly at the limit, up to rounding.
  expect(markersAt(150, chunks, { altitude: [2000.001, null] })).toHaveLength(1);
  expect(markersAt(150, chunks, { altitude: [null, 1999.999] })).toHaveLength(1);
  const unknown = chunkOf([{ flight: 1, points: [{ lon: 1, lat: 1, time: 5 }] }]);
  expect(markersAt(5, [unknown])).toMatchObject([{ altitude: 0 }]);
  expect(markersAt(5, [unknown], { altitude: [0, null] })).toHaveLength(0);
});

test('chunks count from their own epoch', () => {
  const nextDay = chunkOf([{ flight: 3, points: [{ lon: 1, lat: 1, time: 86400 }] }], EPOCH + 86400);
  expect(markersAt(86400, [chunkOf([eastbound]), nextDay]).map(({ flight }) => flight)).toEqual([3]);
});

test('the short way over the 180th meridian', () => {
  const points = [
    { lon: 179, lat: 0, time: 0 },
    { lon: -179, lat: 0, time: 100 },
  ];
  const [marker] = markersAt(25, [chunkOf([{ flight: 0, points }])]);
  expect(marker!.lon).toBeCloseTo(179.5);
  expect(marker!.degrees).toBeCloseTo(90);
});

test('a jump of a few metres does not turn a taxiing aircraft around', () => {
  const metre = 1 / 111195;
  const points = [0, 40, 80, 78].map((north, i) => ({ lon: 0, lat: north * metre, time: i }));
  const [marker] = markersAt(2.5, [chunkOf([{ flight: 0, points }])]);
  expect(marker!.degrees).toBeCloseTo(0);
});
