import type { ResultTable } from '@visualizair/sdk';

/**
 * Prepares the Vega-Lite specification of a plugin for the page: fills in the tables it names, shows times in UTC, and
 * makes it as wide as there is room. Whatever the author has decided stays. Throws a sentence for the author if the
 * chart cannot work here.
 */
export type Spec = Record<string, unknown>;

/** Above this, drawing takes seconds. A chart of so many rows is better made of groups. */
export const MOST_ROWS = 100_000;

const isObject = (value: unknown): value is Spec =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/** Names of the tables that a specification asks for. Fails if it wants data from elsewhere. */
export function wantedTables(spec: Spec, available: string[]): string[] {
  const own = isObject(spec.datasets) ? Object.keys(spec.datasets) : [];
  const names = new Set<string>();
  walk(spec, (part) => {
    const { data } = part;
    if (!isObject(data)) return;
    if ('url' in data)
      throw new Error(
        'It loads its data from an address, which this page does not allow. Use a table of the result.',
      );
    if (typeof data.name !== 'string' || 'values' in data || own.includes(data.name)) return;
    if (!available.includes(data.name))
      throw new Error(
        `It asks for the table "${data.name}", but the result has ${available.length > 0 ? available.map((name) => `"${name}"`).join(', ') : 'none'}.`,
      );
    names.add(data.name);
  });
  return [...names];
}

/** Without a height the chart takes what it needs. */
export function prepareSpec(
  original: Spec,
  tables: Map<string, Spec[]>,
  width: number,
  height?: number,
): Spec {
  // Settings of the author's own viewer, which could switch our rules off.
  const { usermeta: _usermeta, ...rest } = original;
  const spec = structuredClone(rest);
  if (tables.size > 0) {
    // The moments of our tables are exact. Times that the author brought himself stay as they were written.
    walk(spec, inUtc);
    spec.datasets = { ...(isObject(spec.datasets) ? spec.datasets : {}), ...Object.fromEntries(tables) };
  }
  if (isSinglePlot(spec)) {
    spec.width ??= width;
    if (spec.width === 'container') spec.width = width;
    const fills = height !== undefined && spec.height === undefined;
    if (fills) spec.height = height;
    spec.autosize ??= { type: fills ? 'fit' : 'fit-x', contains: 'padding' };
  }
  return spec;
}

/** One pair of axes. Only then a width can be given; charts of several plots are as wide as they are, and scroll. */
export function isSinglePlot(spec: Spec): boolean {
  if (!('mark' in spec || 'layer' in spec)) return false;
  const { encoding } = spec;
  return !isObject(encoding) || !['row', 'column', 'facet'].some((channel) => channel in encoding);
}

/** Every object in the specification, but not the data in it. */
function walk(value: unknown, visit: (part: Spec) => void): void {
  if (Array.isArray(value)) return value.forEach((entry) => walk(entry, visit));
  if (!isObject(value)) return;
  visit(value);
  for (const [key, entry] of Object.entries(value))
    if (key !== 'values' && key !== 'datasets') walk(entry, visit);
}

/** Vega shows moments in the time zone of the computer unless every single place says otherwise. */
function inUtc(part: Spec): void {
  const { timeUnit } = part;
  if (typeof timeUnit === 'string' && !/^(binned)?utc/.test(timeUnit))
    part.timeUnit = timeUnit.startsWith('binned')
      ? `binnedutc${timeUnit.slice('binned'.length)}`
      : `utc${timeUnit}`;
  else if (isObject(timeUnit)) timeUnit.utc ??= true;
  if (part.type === 'temporal' && ('field' in part || 'datum' in part) && part.scale !== null) {
    const scale = isObject(part.scale) ? part.scale : {};
    part.scale = { type: 'utc', ...scale };
  }
  if (isObject(part.encoding))
    for (const channel of [part.encoding.x, part.encoding.y]) if (isObject(channel)) shortTimes(channel);
}

/** Vega-Lite writes "Sep 18, 2026 06:00" at every tick. The page writes "06:00", the day at midnight, and the year on its first day. */
function shortTimes(channel: Spec): void {
  const { type, axis } = channel;
  if (type !== 'temporal' || axis === null) return;
  const own = isObject(axis) ? axis : {};
  if ('format' in own || 'labelExpr' in own) return;
  channel.axis = { labelExpr: TICK_LABEL, ...own };
}
const TICK_LABEL =
  "utcFormat(datum.value, utchours(datum.value) || utcminutes(datum.value) ? '%H:%M' : utcdayofyear(datum.value) === 1 ? '%-d %b %Y' : '%-d %b')";

/** Rows as objects, as Vega wants them. Times become milliseconds. */
export function chartRows(table: ResultTable): Spec[] {
  if (table.numRows > MOST_ROWS)
    throw new Error(
      `Its table "${table.info.name}" has ${table.numRows.toLocaleString('en-US')} rows. Charts can show ${MOST_ROWS.toLocaleString('en-US')}; group the rows in the analysis.`,
    );
  const columns = table.info.columns.filter(({ kind }) => kind !== 'list');
  const read = columns.map(({ name, kind }): [string, (row: number) => unknown] => {
    if (kind !== 'number' && kind !== 'time') return [name, (row) => table.get(name, row)];
    const numbers = table.numbers(name);
    const factor = kind === 'time' ? 1000 : 1;
    return [name, (row) => (numbers[row] === numbers[row] ? numbers[row]! * factor : null)];
  });
  return Array.from({ length: table.numRows }, (_, row) =>
    Object.fromEntries(read.map(([name, value]) => [name, value(row)])),
  );
}
