import { DataType, type Table, tableFromIPC, type Vector } from 'apache-arrow';
import type { FlightTable } from '../types.ts';
import type { ResultTable, TableInfo } from './types.ts';

export type Coordinates = Float64Array;

/** One table of a result. Columns are read when somebody asks for them, and only once. */
export class ArrowResultTable implements ResultTable {
  readonly info: TableInfo;
  readonly arrow: Table;
  private readonly columns = new Map<string, Float64Array>();

  constructor(info: TableInfo, bytes: Uint8Array) {
    this.info = info;
    this.arrow = tableFromIPC(bytes);
  }

  get numRows(): number {
    return this.arrow.numRows;
  }

  get(column: string, row: number): unknown {
    return plain(this.vector(column).get(row));
  }

  numbers(column: string): Float64Array {
    let values = this.columns.get(column);
    if (!values) this.columns.set(column, (values = numbersOf(this.vector(column), column)));
    return values;
  }

  binary(attributes: Record<string, string | string[]>): ReturnType<ResultTable['binary']> {
    const filled = Object.entries(attributes).map(([name, given]) => {
      const columns = [given].flat().map((column) => this.numbers(column));
      return [name, { value: interleaved(Float32Array, columns, this.numRows), size: columns.length }];
    });
    return { length: this.numRows, attributes: Object.fromEntries(filled) };
  }

  /** Pairs of longitude and latitude in the precision that high zoom levels need. */
  positions(longitude: string, latitude: string): Coordinates {
    return interleaved(Float64Array, [this.numbers(longitude), this.numbers(latitude)], this.numRows);
  }

  /** The table as `style/` reads the flights, so that colours and legends of both follow the same rules. */
  asFlights(): FlightTable {
    const { arrow, info } = this;
    const plainColumns = new Map<string, (string | boolean | null)[]>();
    return {
      length: arrow.numRows,
      table: arrow,
      columns: info.columns.map(({ name }) => name),
      indexOf: (row) => row,
      idOf: (row) => row,
      value: (column, row) => this.get(column, row) as string | number | boolean | null,
      column: (name) => {
        const vector = arrow.getChild(name);
        if (!vector) return null;
        if (isNumeric(vector.type)) return this.numbers(name);
        let values = plainColumns.get(name);
        if (!values) plainColumns.set(name, (values = plainOf(vector)));
        return values;
      },
      kind: (name) => (info.columns.find((column) => column.name === name)?.kind === 'time' ? 'time' : null),
    };
  }

  /** The corners of the polygon of a row, as one flat list: longitude, latitude, longitude, ... */
  ring(column: string, row: number): number[] {
    const corners = this.get(column, row);
    if (!Array.isArray(corners)) return [];
    return corners.flatMap((corner: unknown) =>
      Array.isArray(corner) && corner.length >= 2 ? [Number(corner[0]), Number(corner[1])] : [],
    );
  }

  private vector(column: string): Vector {
    const vector = this.arrow.getChild(column);
    if (vector) return vector;
    const names = this.arrow.schema.fields.map(({ name }) => name).join(', ');
    throw new Error(`The table "${this.info.name}" has no column "${column}". It has ${names}`);
  }
}

const isNumeric = (type: DataType): boolean => DataType.isFloat(type) || DataType.isInt(type);

function numbersOf(vector: Vector, name: string): Float64Array {
  const { type, length } = vector;
  if (!isNumeric(type)) throw new Error(`The column "${name}" does not contain numbers`);
  const values = new Float64Array(length);
  let at = 0;
  for (const part of vector.data) {
    const source = part.values as ArrayLike<number>;
    if (part.values instanceof BigInt64Array || part.values instanceof BigUint64Array) {
      for (let i = 0; i < part.length; i++) values[at + i] = Number((part.values as BigInt64Array)[i]);
    } else {
      for (let i = 0; i < part.length; i++) values[at + i] = source[i]!;
    }
    if (part.nullCount > 0) {
      for (let i = 0; i < part.length; i++) if (!part.getValid(i)) values[at + i] = NaN;
    }
    at += part.length;
  }
  return values;
}

/** Texts of a dictionary are decoded once per word and not once per row. */
function plainOf(vector: Vector): (string | boolean | null)[] {
  const data = vector.data[0];
  if (!data || !DataType.isDictionary(vector.type)) {
    return Array.from({ length: vector.length }, (_, row) => vector.get(row) as string | boolean | null);
  }
  const words = Array.from(data.dictionary!.toArray() as Iterable<string>);
  const places = data.values as Int32Array;
  return Array.from({ length: vector.length }, (_, row) =>
    data.getValid(row) ? words[places[row]!]! : null,
  );
}

function plain(value: unknown): unknown {
  if (typeof value === 'bigint') return Number(value);
  if (value === undefined || value !== value) return null;
  if (typeof value !== 'object' || value === null) return value;
  if (Symbol.iterator in value) return Array.from(value as Iterable<unknown>, plain);
  return value;
}

function interleaved<T extends Float32Array | Float64Array>(
  Type: new (length: number) => T,
  columns: Float64Array[],
  length: number,
): T {
  const size = columns.length;
  const values = new Type(size * length);
  columns.forEach((column, offset) => {
    for (let row = 0; row < length; row++) values[size * row + offset] = column[row]!;
  });
  return values;
}
