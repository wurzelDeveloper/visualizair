import { DataType, type Field, type Table, tableFromIPC, type Vector } from 'apache-arrow';
import type { Airborne, FlightDetail, FlightTable, Level, TrackChunk } from './types.ts';

type Column = NonNullable<ReturnType<FlightTable['column']>>;

/** The buffers of the answer are used as they are: no copy of the points is made. */
export function readChunk(bytes: Uint8Array, key: string, level: Level): TrackChunk {
  const table = tableFromIPC(bytes);
  const length = table.numRows;
  const column = <T extends Float32Array | Int16Array | Uint32Array>(
    name: string,
    type: new () => T,
    width: 1 | 2,
  ): T => {
    const vector = table.getChild(name);
    if (!vector) throw new Error(`Track chunk ${key}: column "${name}" is missing`);
    if (length === 0) return new type();
    if (vector.data.length !== 1) throw new Error(`Track chunk ${key}: more than one record batch`);
    const data = vector.data[0]!;
    const values: unknown = width === 1 ? data.values : data.children[0]?.values;
    if (!(values instanceof type)) throw new Error(`Track chunk ${key}: column "${name}" has a wrong type`);
    return values.subarray(0, length * width) as T;
  };
  const time = column('time', Float32Array, 1);
  let timeMin = Infinity;
  let timeMax = -Infinity;
  for (let i = 0; i < length; i++) {
    const t = time[i]!;
    if (t < timeMin) timeMin = t;
    if (t > timeMax) timeMax = t;
  }
  return {
    key,
    level,
    length,
    epoch: Number(table.schema.metadata.get('epoch')),
    timeMin,
    timeMax,
    position: column('position', Float32Array, 2),
    altitude: column('altitude', Float32Array, 1),
    time,
    rates: column('rates', Int16Array, 2),
    meta: column('meta', Uint32Array, 1),
  };
}

export function readFlights(bytes: Uint8Array): FlightTable {
  return flightTable(tableFromIPC(bytes));
}

export function readFlight(bytes: Uint8Array, id: number): FlightDetail {
  const table = tableFromIPC(bytes);
  const columns: FlightDetail['columns'] = {};
  const kinds: FlightDetail['kinds'] = {};
  for (const field of table.schema.fields) {
    const kind = kindOf(field);
    if (kind) kinds[field.name] = kind;
    const values = read(table.getChild(field.name)!);
    // In this small table null is clearer than NaN.
    columns[field.name] =
      values instanceof Array || !values.some(Number.isNaN)
        ? values
        : Array.from(values, (value) => (Number.isNaN(value) ? null : value));
  }
  return { id, length: table.numRows, columns, kinds };
}

function kindOf(field: Field): 'time' | 'date' | null {
  const kind = field.metadata.get('kind');
  return kind === 'time' || kind === 'date' ? kind : null;
}

export function readAirborne(bytes: Uint8Array): Airborne {
  const table = tableFromIPC(bytes);
  const column = (name: string) => read(table.getChild(name)!);
  return {
    flight: column('flight') as Int32Array,
    start: column('start') as Float64Array,
    end: column('end') as Float64Array,
    altitudeEnd: column('altitude_end') as Float32Array,
  };
}

/** Numbers as typed array, without a copy if none is missing, else with NaN; other types as plain array. */
function read(vector: Vector): Column {
  const { type, length } = vector;
  const data = vector.data[0];
  if (!data || length === 0)
    return DataType.isUtf8(type) || DataType.isDictionary(type) ? [] : new Float64Array();
  if (vector.data.length !== 1) throw new Error('An answer of the server has more than one record batch');

  if (DataType.isDictionary(type)) {
    const words = data.dictionary!.toArray() as string[];
    const texts = Array.from(words);
    const indices = data.values as Int32Array;
    return Array.from({ length }, (_, i) => (data.getValid(i) ? texts[indices[i]!]! : null));
  }
  const { values } = data as { values: unknown };
  const numbers =
    values instanceof Float64Array || values instanceof Float32Array || values instanceof Int32Array;
  if (numbers && !DataType.isUtf8(type)) {
    if (data.nullCount === 0) return values.subarray(0, length);
    const copy = values instanceof Float32Array ? new Float32Array(values) : new Float64Array(values);
    for (let i = 0; i < length; i++) if (!data.getValid(i)) copy[i] = NaN;
    return copy;
  }
  return Array.from({ length }, (_, i) => vector.get(i) as string | boolean | null);
}

export function flightTable(table: Table): FlightTable {
  const cache = new Map<string, Column | null>();
  const column = (name: string): Column | null => {
    let values = cache.get(name);
    if (values === undefined) {
      const vector = table.getChild(name);
      values = vector ? read(vector) : null;
      cache.set(name, values);
    }
    return values;
  };
  const ids = column('flight_id');
  if (!ids) throw new Error('The flight table has no column "flight_id"');
  return {
    length: table.numRows,
    table,
    columns: table.schema.fields.map((field) => field.name),
    column,
    kind(name) {
      const field = table.schema.fields.find((entry) => entry.name === name);
      return field ? kindOf(field) : null;
    },
    idOf: (index) => ids[index] as number,
    // Rows are sorted by flight_id.
    indexOf(flightId) {
      let low = 0;
      let high = ids.length - 1;
      while (low <= high) {
        const middle = (low + high) >> 1;
        const id = ids[middle] as number;
        if (id === flightId) return middle;
        if (id < flightId) low = middle + 1;
        else high = middle - 1;
      }
      return -1;
    },
    value(name, index) {
      const value = column(name)?.[index] ?? null;
      return typeof value === 'number' && Number.isNaN(value) ? null : value;
    },
  };
}
