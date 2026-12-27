import {
  Field,
  FixedSizeList,
  Float32,
  Float64,
  Int16,
  Int32,
  makeData,
  RecordBatch,
  Schema,
  Struct,
  tableToIPC,
  Table,
  Uint32,
} from 'apache-arrow';
import { describe, expect, it } from 'vitest';
import { readAirborne, readChunk, readFlight, readFlights } from '../src/arrow.ts';
import { arrowBytes, flightsOf } from './table.ts';

/** A chunk exactly as the contract describes it. */
function chunkBytes(length: number): Uint8Array {
  const pair = (type: Float32 | Int16, values: Float32Array | Int16Array) =>
    makeData({
      type: new FixedSizeList(2, new Field('item', type, false)),
      length,
      nullCount: 0,
      child: makeData({ type, length: 2 * length, nullCount: 0, data: values } as never),
    } as never);
  const plain = (type: Float32 | Uint32, data: Float32Array | Uint32Array) =>
    makeData({ type, length, nullCount: 0, data } as never);
  const numbers = (n: number, f: (i: number) => number): number[] =>
    Array.from({ length: n }, (_, i) => f(i));
  const children = {
    position: pair(new Float32(), Float32Array.from(numbers(2 * length, (i) => i / 2))),
    altitude: plain(new Float32(), Float32Array.from(numbers(length, (i) => i * 100))),
    time: plain(new Float32(), Float32Array.from(numbers(length, (i) => 50 - i))),
    rates: pair(new Int16(), Int16Array.from(numbers(2 * length, (i) => -i))),
    meta: plain(new Uint32(), Uint32Array.from(numbers(length, (i) => i << 2))),
  };
  const schema = new Schema(
    Object.entries(children).map(([name, data]) => new Field(name, data.type, false)),
    new Map([
      ['epoch', '1758153600'],
      ['key', 'x'],
      ['level', '5s'],
    ]),
  );
  const data = makeData({
    type: new Struct(schema.fields),
    length,
    nullCount: 0,
    children: Object.values(children),
  });
  return tableToIPC(new Table(schema, [new RecordBatch(schema, data as never)]), 'stream');
}

describe('readChunk', () => {
  it('reads all columns without copying them', () => {
    const bytes = chunkBytes(5);
    const chunk = readChunk(bytes, '2025-09-18/07', '5s');
    expect(chunk).toMatchObject({ key: '2025-09-18/07', level: '5s', length: 5, epoch: 1758153600 });
    expect([chunk.timeMin, chunk.timeMax]).toEqual([46, 50]);
    expect([...chunk.position]).toEqual([0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5]);
    expect([...chunk.altitude]).toEqual([0, 100, 200, 300, 400]);
    expect([...chunk.rates].map(Math.abs)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect([...chunk.meta]).toEqual([0, 4, 8, 12, 16]);
    for (const buffer of [chunk.position, chunk.altitude, chunk.time, chunk.rates, chunk.meta]) {
      expect(buffer.buffer).toBe(bytes.buffer);
    }
  });

  it('reads an empty chunk', () => {
    const chunk = readChunk(chunkBytes(0), 'k', 'raw');
    expect(chunk.length).toBe(0);
    expect(chunk.position.length).toBe(0);
  });

  it('refuses an answer without the expected columns', () => {
    expect(() => readChunk(arrowBytes({ time: [1] }), 'k', 'raw')).toThrow(/wrong type/);
    expect(() => readChunk(arrowBytes({ other: [1] }), 'k', 'raw')).toThrow(/"time" is missing/);
  });
});

describe('flight table', () => {
  const columns = {
    flight_id: [2, 5, 1000],
    callsign: ['DLH1', null, 'DLH1'],
    start: [1758153600.25, 1758153601, 1758153602],
    altitude_max_m: [1000.5, null, 0],
    on_ground: [true, null, false],
  };
  const flights = readFlights(arrowBytes(columns));

  it('gives values with null for missing and columns with NaN', () => {
    expect(flights.length).toBe(3);
    expect(flights.columns).toEqual(Object.keys(columns));
    expect(flights.value('altitude_max_m', 1)).toBeNull();
    expect(flights.column('altitude_max_m')).toEqual(Float64Array.of(1000.5, NaN, 0));
    expect(flights.column('callsign')).toEqual(['DLH1', null, 'DLH1']);
    expect(flights.column('on_ground')).toEqual([true, null, false]);
    expect(flights.value('start', 0)).toBe(1758153600.25);
    expect(flights.column('nothing')).toBeNull();
    expect(flights.value('nothing', 0)).toBeNull();
    expect(flights.value('callsign', 99)).toBeNull();
  });

  it('finds the row of a flight', () => {
    expect([2, 5, 1000].map(flights.indexOf)).toEqual([0, 1, 2]);
    expect([1, 3, 1001].map(flights.indexOf)).toEqual([-1, -1, -1]);
    expect(flights.idOf(2)).toBe(1000);
  });

  it('works without any flight', () => {
    const empty = flightsOf({ callsign: [] });
    expect(empty.length).toBe(0);
    expect(empty.indexOf(1)).toBe(-1);
  });
});

it('one flight has null for missing numbers, not NaN', () => {
  const detail = readFlight(
    arrowBytes({ altitude_m: [1, null], latitude: [1, 2], squawk: [null, '7000'] }),
    7,
  );
  expect(detail).toMatchObject({ id: 7, length: 2 });
  expect(Array.from(detail.columns.altitude_m!)).toEqual([1, null]);
  expect(detail.columns.latitude).toBeInstanceOf(Float64Array);
  expect(Array.from(detail.columns.squawk!)).toEqual([null, '7000']);
});

/** A table with columns of these types, where a field may say what its numbers mean. */
function typedBytes(
  columns: Record<string, Float64Array | Float32Array | Int32Array>,
  kinds = {},
): Uint8Array {
  const typeOf = (values: object) =>
    values instanceof Float64Array
      ? new Float64()
      : values instanceof Int32Array
        ? new Int32()
        : new Float32();
  const fields = Object.entries(columns).map(([name, values]) => {
    const kind = (kinds as Record<string, string>)[name];
    return new Field(name, typeOf(values), true, new Map(kind ? [['kind', kind]] : []));
  });
  const schema = new Schema(fields);
  const length = Object.values(columns)[0]!.length;
  const children = Object.values(columns).map((data) =>
    makeData({ type: typeOf(data), length, data } as never),
  );
  const batch = new RecordBatch(schema, makeData({ type: new Struct(fields), length, children }) as never);
  return tableToIPC(new Table(schema, [batch]), 'stream');
}

it('knows which numbers are moments', () => {
  const bytes = typedBytes(
    {
      flight_id: Float64Array.of(1),
      seen: Float64Array.of(5),
      built: Float64Array.of(6),
      n: Float64Array.of(7),
    },
    { seen: 'time', built: 'date', n: 'something else' },
  );
  const flights = readFlights(bytes);
  expect(['seen', 'built', 'n', 'absent'].map((name) => flights.kind(name))).toEqual([
    'time',
    'date',
    null,
    null,
  ]);
  expect(readFlight(bytes, 1).kinds).toEqual({ seen: 'time', built: 'date' });
});

it('reads the time in the air', () => {
  const airborne = {
    flight: Int32Array.of(0, 0, 3),
    start: Float64Array.of(1.5, 20, 7),
    end: Float64Array.of(10, 30, 9),
    altitude_end: Float32Array.of(100, 200, 300),
  };
  const { altitude_end: altitudeEnd, ...others } = airborne;
  expect(readAirborne(typedBytes(airborne))).toEqual({ ...others, altitudeEnd });
});
