import type { AttributeRows } from '../plugin/attributeTable.ts';
import { ArrowResultTable } from '../plugin/resultTable.ts';
import type { LabelRow } from './types.ts';

type Cell = string | number | boolean | null;
/** Names in the table of the server, and where the same is in the answer to a new label. */
const COLUMNS = {
  value: 'value',
  place: 'place',
  agreement: 'agreement',
  people: 'people',
  blind: 'blind',
  carried: 'carried',
  how: 'how',
  labelled_at: 'labelledAt',
} as const satisfies Record<string, keyof LabelRow>;
type Name = keyof typeof COLUMNS;
const NAMES = Object.keys(COLUMNS) as Name[];
const FLIGHT = 'flight_id';

/** What counts for the flights in one label column, as rows by flight id. Never changes; `with` makes a new one. */
export class LabelRows implements AttributeRows {
  readonly length: number;
  private readonly flights: Float64Array;
  private readonly cells: Record<Name, Cell[]>;

  private constructor(flights: Float64Array, cells: Record<Name, Cell[]>) {
    this.flights = flights;
    this.cells = cells;
    this.length = flights.length;
  }

  /** From the answer of the server, whose rows are sorted by flight id. */
  static read(bytes: Uint8Array): LabelRows {
    const info = { name: 'labels', title: '', rows: 0, columns: [], truncated: false, flights: null };
    const table = new ArrowResultTable(info, bytes);
    const flat = table.asFlights();
    const cells = emptyCells();
    for (const name of NAMES) {
      const column = flat.column(name)!;
      cells[name] = ArrayBuffer.isView(column)
        ? Array.from(column as Float64Array, (value) => (Number.isNaN(value) ? null : value))
        : Array.from(column as Cell[]);
    }
    return new LabelRows(table.numbers(FLIGHT), cells);
  }

  /** With these rows in the place of all that these flights had. Both are sorted here, whatever their order. */
  with(changed: readonly number[], rows: readonly LabelRow[]): LabelRows {
    const gone = new Set(changed);
    // Rows of one flight keep their order, which says which value was first.
    const added = [...rows].sort((a, b) => a.flightId - b.flightId);
    const flights: number[] = [];
    const cells = emptyCells();
    let next = 0;
    const addUpTo = (flight: number): void => {
      for (; next < added.length && added[next]!.flightId < flight; next++) {
        const row = added[next]!;
        flights.push(row.flightId);
        for (const name of NAMES) cells[name].push(row[COLUMNS[name]]);
      }
    };
    for (let row = 0; row < this.length; row++) {
      const flight = this.flights[row]!;
      if (gone.has(flight)) continue;
      addUpTo(flight);
      flights.push(flight);
      for (const name of NAMES) cells[name].push(this.cells[name][row]!);
    }
    addUpTo(Infinity);
    return new LabelRows(Float64Array.from(flights), cells);
  }

  numbers(name: string): Float64Array {
    if (name === FLIGHT) return this.flights;
    return Float64Array.from(this.cells[name as Name], (value) => (typeof value === 'number' ? value : NaN));
  }

  asFlights(): { column(name: string): Cell[] | null } {
    return { column: (name) => this.cells[name as Name] ?? null };
  }
}

const emptyCells = (): Record<Name, Cell[]> =>
  Object.fromEntries(NAMES.map((name) => [name, []])) as unknown as Record<Name, Cell[]>;
