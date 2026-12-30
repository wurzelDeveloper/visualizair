import type { LoadedAttributes } from './plugin/attributeTable.ts';
import type { AttributeTable } from './plugin/types.ts';
import type { ColumnCondition, FlightFilter, FlightTable, Moments, Range } from './types.ts';

type Value = string | number | boolean | null;

const SEARCHED = ['callsign', 'registration', 'icao24', 'typecode'];

/**
 * 1 for each flight that passes the filter, by flight index. `areaIds` are the flights that cross the area of the
 * filter, as the server found them; null if there is no answer yet, and then the area does not hide anything. Of the
 * altitude band, flights pass that reach it at any time. `attributes` gives the tables that the filter names. A condition
 * on a table that is not there, or on a column that this recording does not have, does not hide anything either. `moments`
 * are the time limits for rows that say when they happened.
 */
export function visibleFlights(
  flights: FlightTable,
  filter: FlightFilter,
  areaIds: ArrayLike<number> | null,
  [lowest, highest]: Range = [null, null],
  attributes: (name: string) => AttributeTable | null = () => null,
  moments: Moments | null = null,
): Uint8Array {
  const visible = new Uint8Array(flights.length).fill(1);
  if (filter.area && areaIds) keepOnly(visible, areaIds, flights);
  if (filter.flights) keepOnly(visible, filter.flights.ids, flights);
  for (const [column, condition] of Object.entries(filter.columns)) {
    const values = flights.column(column);
    if (values) applyCondition(visible, values, condition);
  }
  for (const [name, wanted] of Object.entries(filter.attributes)) {
    // There is only this one kind of tables. The type for the page and for plugins does not show how it filters.
    (attributes(name) as LoadedAttributes | null)?.keep(visible, wanted, moments);
  }
  if (lowest !== null) applyCondition(visible, flights.column('altitude_max_m'), { min: lowest });
  if (highest !== null) applyCondition(visible, flights.column('altitude_min_m'), { max: highest });
  const words = filter.text.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length > 0) {
    const texts = searchTexts(flights);
    for (const word of words) {
      const matches = matcher(word);
      for (let i = 0; i < visible.length; i++) {
        if (visible[i] === 1 && !matches(texts[i]!)) visible[i] = 0;
      }
    }
  }
  return visible;
}

function keepOnly(visible: Uint8Array, ids: ArrayLike<number>, flights: FlightTable): void {
  const wanted = new Uint8Array(visible.length);
  for (let i = 0; i < ids.length; i++) {
    const index = flights.indexOf(ids[i]!);
    if (index >= 0) wanted[index] = 1;
  }
  for (let i = 0; i < visible.length; i++) if (wanted[i] === 0) visible[i] = 0;
}

export interface FacetValue {
  value: Value;
  /** All flights with this value, and those of them that are in `visible`. */
  count: number;
  visible: number;
}

/** The values of a column with the number of flights, the most frequent first. Empty for an unknown column. */
export function facet(flights: FlightTable, column: string, visible?: Uint8Array): FacetValue[] {
  const values = flights.column(column);
  const facets = new Map<Value, FacetValue>();
  if (!values) return [];
  for (let i = 0; i < flights.length; i++) {
    const value = known(values[i]);
    let entry = facets.get(value);
    if (!entry) facets.set(value, (entry = { value, count: 0, visible: 0 }));
    entry.count += 1;
    if (!visible || visible[i] === 1) entry.visible += 1;
  }
  return [...facets.values()].sort(
    (a, b) => b.count - a.count || String(a.value).localeCompare(String(b.value)),
  );
}

/** NaN and empty text both mean "no value". */
function known(value: Value | undefined): Value {
  return value === undefined || value === '' || Number.isNaN(value) ? null : value;
}

function applyCondition(
  visible: Uint8Array,
  values: ReturnType<FlightTable['column']>,
  condition: ColumnCondition,
): void {
  if ('in' in condition) {
    const wanted = new Set<Value>(condition.in);
    for (let i = 0; i < visible.length; i++) {
      if (visible[i] === 1 && !wanted.has(known(values?.[i]))) visible[i] = 0;
    }
    return;
  }
  if ('match' in condition) {
    const matching = Array.isArray(values) ? matchingValues(values, condition.match) : null;
    for (let i = 0; i < visible.length; i++) if (!matching || matching[i] === 0) visible[i] = 0;
    return;
  }
  let { min = -Infinity, max = Infinity } = condition;
  if (values instanceof Float32Array) {
    // 37,000 ft typed as a limit and 37,000 ft stored in metres differ in the last digit of such a number.
    min -= Math.abs(min) * 1e-6;
    max += Math.abs(max) * 1e-6;
  }
  for (let i = 0; i < visible.length; i++) {
    const value = values?.[i];
    if (!(typeof value === 'number' && value >= min && value <= max)) visible[i] = 0;
  }
}

/** The searched columns of each flight in one text, each value between line breaks: "\ndlh123\nd-aiab\n3c6444\n". */
const texts = new WeakMap<FlightTable, string[]>();

function searchTexts(flights: FlightTable): string[] {
  let all = texts.get(flights);
  if (!all) {
    const columns = SEARCHED.map((name) => flights.column(name)).filter((column) => column !== null);
    all = Array.from({ length: flights.length }, (_, i) => {
      let text = '\n';
      for (const column of columns) if (known(column[i])) text += `${column[i]}\n`;
      return text.toLowerCase();
    });
    texts.set(flights, all);
  }
  return all;
}

const matches = new WeakMap<readonly Value[], { word: string; found: Uint8Array }>();

/**
 * 1 for each of the values that a condition `{ match: word }` accepts. The answer for the last word of a list is kept: the
 * page asks again at every change of another filter.
 */
export function matchingValues(values: readonly Value[], word: string): Uint8Array {
  const last = matches.get(values);
  if (last?.word === word) return last.found;
  const accepts = matcher(word.toLowerCase().replaceAll('\n', ' '));
  const found = new Uint8Array(values.length);
  for (let i = 0; i < found.length; i++) {
    const value = values[i];
    // A line break in a value would look like the end of the value.
    if (typeof value === 'string' && value !== '')
      found[i] = accepts(`\n${value.toLowerCase().replaceAll('\n', ' ')}\n`) ? 1 : 0;
  }
  matches.set(values, { word, found });
  return found;
}

/**
 * For texts with each value between line breaks. A plain word is found anywhere in a value. With `*` it describes the whole
 * value: "dlh*" starts with "dlh".
 */
function matcher(word: string): (text: string) => boolean {
  if (!word.includes('*')) return (text) => text.includes(word);
  const parts = word.split('*');
  const [first, last] = [parts[0]!, parts.at(-1)!];
  // Without a star in front or at the end, plain search for a line break is the fastest.
  if (parts.length === 2 && last === '') {
    const start = `\n${first}`;
    return (text) => text.includes(start);
  }
  const between = parts.slice(1, -1).filter(Boolean);
  // Taking each part where it comes first is enough, and unlike a regular expression it never tries again from the start.
  return (text) => {
    for (let begin = 1; begin < text.length;) {
      const end = text.indexOf('\n', begin);
      if (describes(text, begin, end)) return true;
      begin = end + 1;
    }
    return false;
  };
  function describes(text: string, begin: number, end: number): boolean {
    if (end - begin < first.length + last.length) return false;
    if (!text.startsWith(first, begin) || !text.startsWith(last, end - last.length)) return false;
    let at = begin + first.length;
    for (const part of between) {
      const place = text.indexOf(part, at);
      if (place < 0 || place + part.length > end - last.length) return false;
      at = place + part.length;
    }
    return true;
  }
}
