import { firstRows, labelsPart, type AttributeTable } from '@visualizair/sdk';
import { orderOfNumbers, orderOfTexts } from '../flights/order';
import { valueText } from '../filters/values';
import { number } from '../format';
import type { SortOrder } from '../ui/VirtualTable';

/**
 * A label column as the list of flights shows it, one cell for each flight. The table of flights itself has no labels: it never
 * changes, and much is kept for it. This is kept for the table of labels, of which there is a new one after each label.
 */
export interface LabelCells {
  text(flight: number): string;
  order(descending: boolean): Int32Array;
}

const known = new WeakMap<AttributeTable, LabelCells>();

export const isLabelColumn = (key: string): boolean => labelsPart(key) !== null;

export function labelCells(table: AttributeTable, flights: number): LabelCells {
  let cells = known.get(table);
  if (!cells) known.set(table, (cells = makeCells(table, flights)));
  return cells;
}

function makeCells(table: AttributeTable, flights: number): LabelCells {
  const info = table.columns.find(({ name }) => name === 'value')!;
  const agreement = table.columns.find(({ name }) => name === 'agreement')!;
  const rows = firstRows(table, flights);
  const { flight } = table;
  const why = table.coded('agreement');
  const unsettled = (row: number): string => valueText(agreement, why.values[why.codes[row]!]!);
  const kept = new Map<boolean, Int32Array>();
  const orders = (make: (descending: boolean) => Int32Array) => (descending: boolean) => {
    if (!kept.has(descending)) kept.set(descending, make(descending));
    return kept.get(descending)!;
  };

  if (info.kind === 'number') {
    const { numbers } = table.column('value') as { numbers: Float64Array };
    const ofFlight = Float64Array.from(rows, (row) => (row < 0 ? NaN : numbers[row]!));
    return {
      text: (i) => {
        const row = rows[i]!;
        return row < 0 ? '' : Number.isNaN(numbers[row]) ? unsettled(row) : number(numbers[row]!);
      },
      order: orders((descending) => orderOfNumbers(ofFlight, descending)),
    };
  }
  const { values, codes } = table.coded('value');
  const texts = new Map<string | null, number>([[null, 0]]);
  const ofFlight = Int32Array.from(rows, (first, i) => {
    if (first < 0) return 0;
    const parts: string[] = [];
    // Of several values, each has a row, in their order.
    for (let row = first; flight[row] === i; row++) {
      const value = values[codes[row]!]!;
      parts.push(value === null ? unsettled(row) : valueText(info, value));
    }
    const text = parts.join(', ');
    if (!texts.has(text)) texts.set(text, texts.size);
    return texts.get(text)!;
  });
  const names = [...texts.keys()];
  return {
    text: (i) => names[ofFlight[i]!] ?? '',
    order: orders((descending) => orderOfTexts({ values: names, codes: ofFlight }, descending)),
  };
}

/** As they come, as long as the labels are not there. */
export const orderOf = (cells: LabelCells | null, { descending }: SortOrder, flights: number): Int32Array =>
  cells?.order(descending) ?? Int32Array.from({ length: flights }, (_, i) => i);
