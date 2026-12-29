import { type Data, DataType, type Table, tableFromIPC } from 'apache-arrow';

const BEYOND_ASCII = /[^\x00-\x7f]/;

/** Columns of one answer of the server as plain arrays. Each is read when somebody asks for it, and only once. */
export class Columns {
  readonly rows: number;
  private readonly name: string;
  private readonly table: Table;
  private readonly texts = new Map<string, (string | null)[]>();

  /** `name` is for messages. */
  constructor(name: string, bytes: Uint8Array) {
    this.name = name;
    this.table = tableFromIPC(bytes);
    this.rows = this.table.numRows;
    if (this.table.batches.length > 1) throw new Error(`${name}: more than one record batch`);
  }

  text(column: string): (string | null)[] {
    let values = this.texts.get(column);
    if (!values) this.texts.set(column, (values = this.readTexts(column)));
    return values;
  }

  /** NaN for what is missing. */
  numbers(column: string): Float64Array {
    const data = this.data(column);
    const values = new Float64Array(this.rows);
    if (!data) return values;
    values.set((data.values as Float64Array).subarray(0, this.rows));
    if (data.nullCount > 0)
      for (let row = 0; row < this.rows; row++) if (!data.getValid(row)) values[row] = NaN;
    return values;
  }

  /** null: the source says nothing. */
  answers(column: string): (boolean | null)[] {
    const vector = this.table.getChild(column);
    if (!vector) throw new Error(`${this.name}: column "${column}" is missing`);
    return Array.from({ length: this.rows }, (_, row) => vector.get(row) as boolean | null);
  }

  /** 1 where the value is true. */
  truths(column: string): Uint8Array {
    return Uint8Array.from(this.answers(column), (value) => (value === true ? 1 : 0));
  }

  /** A single value, for what is seldom asked. null: the source says nothing. */
  value(column: string, row: number): string | number | boolean | null {
    return (this.table.getChild(column)?.get(row) ?? null) as string | number | boolean | null;
  }

  /** The buffer of a column of lists: where each begins, and at the end where the last one ends. Also without rows. */
  offsets(column: string): Int32Array {
    const data = this.data(column);
    return data ? (data.valueOffsets as Int32Array).subarray(0, this.rows + 1) : new Int32Array(1);
  }

  /** The numbers in all lists of a column, one after the other. */
  items(column: string): Float64Array {
    return (this.data(column)?.children[0]?.values ?? new Float64Array()) as Float64Array;
  }

  /** The places in all lists of a column: longitude, latitude, longitude, ... */
  corners(column: string): Float64Array {
    const places = this.data(column)?.children[0]?.children[0];
    return (places?.values ?? new Float64Array()) as Float64Array;
  }

  /** Longitude, latitude, longitude, ... */
  places(longitude: string, latitude: string): Float64Array {
    const [x, y] = [this.numbers(longitude), this.numbers(latitude)];
    const places = new Float64Array(2 * this.rows);
    for (let row = 0; row < this.rows; row++) {
      places[2 * row] = x[row]!;
      places[2 * row + 1] = y[row]!;
    }
    return places;
  }

  /** Nothing if the table has no rows. */
  data(column: string): Data | undefined {
    const vector = this.table.getChild(column);
    if (!vector) throw new Error(`${this.name}: column "${column}" is missing`);
    return vector.data[0];
  }

  /** Arrow would decode each text on its own, which takes three times as long for the names of all airports. */
  private readPlainTexts(data: Data): (string | null)[] {
    const bytes = data.values as Uint8Array;
    const offsets = data.valueOffsets as Int32Array;
    const start = offsets[0]!;
    // One letter for each byte, so that the places of the texts are the same.
    const letters = new TextDecoder('latin1').decode(bytes.subarray(start, offsets[this.rows]));
    const decoder = new TextDecoder();
    return Array.from({ length: this.rows }, (_, row) => {
      if (data.nullCount > 0 && !data.getValid(row)) return null;
      const [from, to] = [offsets[row]!, offsets[row + 1]!];
      const text = letters.slice(from - start, to - start);
      return BEYOND_ASCII.test(text) ? decoder.decode(bytes.subarray(from, to)) : text;
    });
  }

  /** A text that occurs often is decoded once and not once per row. */
  private readTexts(column: string): (string | null)[] {
    const data = this.data(column);
    const vector = this.table.getChild(column)!;
    if (!data) return [];
    if (DataType.isUtf8(vector.type)) return this.readPlainTexts(data);
    if (!DataType.isDictionary(vector.type))
      return Array.from({ length: this.rows }, (_, row) => vector.get(row) as string | null);
    const words = Array.from(data.dictionary!.toArray() as Iterable<string>);
    const places = data.values as Int32Array;
    return Array.from({ length: this.rows }, (_, row) => (data.getValid(row) ? words[places[row]!]! : null));
  }
}
