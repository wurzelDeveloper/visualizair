import type { AttributeColumn } from '@visualizair/sdk';
import { categoryLabel, moment, number, type Value } from '../format';

/** What people have defined for a value of a column: its name and colour. Undefined for a value that is only itself. */
export const definedValue = (column: Pick<AttributeColumn, 'values'> | null, value: Value) =>
  column?.values?.find(({ id }) => id === value);

/**
 * A value of a table of attributes in words, everywhere: beside a tick, in a chip, in a legend, in the text of an export. The
 * state and saved views hold the value itself.
 */
export function valueText(
  column: Pick<AttributeColumn, 'kind' | 'values' | 'empty'> | null,
  value: Value,
): string {
  const defined = definedValue(column, value);
  if (defined) return defined.title;
  if (value === null && column?.empty) return column.empty;
  if (typeof value === 'number') return column?.kind === 'time' ? moment(value, 'time') : number(value);
  return categoryLabel('', value);
}
