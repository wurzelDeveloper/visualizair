import { visibleFlights } from '@visualizair/sdk';
import type {
  AttributesApi,
  AttributeColumn,
  ColumnCondition,
  FlightFilter,
  OpenDataset,
  Range,
  ShownResult,
  ViewerApi,
  ViewerState,
} from '@visualizair/sdk';
import {
  categoryLabel,
  columnLabel,
  columnUnit,
  count,
  feet,
  type Kind,
  moment,
  number,
  plural,
} from '../format';
import { recurringText } from './recurring';
import { valueText } from './values';

export const NO_FILTER: FlightFilter = { text: '', columns: {}, area: null, flights: null, attributes: {} };
const NO_LIMITS: Range = [null, null];

export function setFilter(viewer: ViewerApi, patch: Partial<FlightFilter>): void {
  viewer.store.set({ filter: { ...viewer.store.get().filter, ...patch } });
}

/** Sets or, with null, removes the condition of one column. */
export function setCondition(viewer: ViewerApi, column: string, condition: ColumnCondition | null): void {
  const { [column]: _removed, ...columns } = viewer.store.get().filter.columns;
  setFilter(viewer, { columns: condition ? { ...columns, [column]: condition } : columns });
}

type AttributeConditions = FlightFilter['attributes'][string];

/** The same for all conditions on the attributes of one plugin. */
export function setAttributes(viewer: ViewerApi, name: string, conditions: AttributeConditions | null): void {
  const { [name]: _removed, ...attributes } = viewer.store.get().filter.attributes;
  const isEmpty = !conditions || ('columns' in conditions && Object.keys(conditions.columns).length === 0);
  setFilter(viewer, { attributes: isEmpty ? attributes : { ...attributes, [name]: conditions } });
}

/** One column of the attributes. It ends the choice of flights without any. */
export function setAttribute(
  viewer: ViewerApi,
  name: string,
  column: string,
  condition: ColumnCondition | null,
): void {
  const { [column]: _removed, ...columns } = attributeColumns(viewer.store.get().filter, name);
  setAttributes(viewer, name, { columns: condition ? { ...columns, [column]: condition } : columns });
}

export function attributeColumns(filter: FlightFilter, name: string): Record<string, ColumnCondition> {
  const conditions = filter.attributes[name];
  return conditions && 'columns' in conditions ? conditions.columns : {};
}

export function clearFilters(viewer: ViewerApi): void {
  viewer.store.set({ filter: NO_FILTER, altitude: NO_LIMITS, recurring: null });
}

/** What the filter needs beside the flights. */
export type Around = Pick<ViewerApi, 'attributes' | 'moments'>;

function passing(
  current: OpenDataset,
  filter: FlightFilter,
  altitude: Range,
  { attributes, moments }: Around,
) {
  // A condition on a table that is not there hides nothing yet.
  const table = (name: string) => attributes.state(name).table;
  return visibleFlights(current.flights, filter, current.areaIds, altitude, table, moments);
}

/**
 * The flights that pass everything except the condition of `column`. The numbers beside the values of a column have
 * to count these: they say what one would get by ticking another value.
 */
export function passingWithout(
  current: OpenDataset,
  filter: FlightFilter,
  altitude: Range,
  around: Around,
  column: string,
): Uint8Array {
  if (!(column in filter.columns)) return current.visible;
  const { [column]: _own, ...columns } = filter.columns;
  return passing(current, { ...filter, columns }, altitude, around);
}

/** The same for the attributes of one plugin. Among themselves they count by row, which only their table can. */
export function passingWithoutAttributes(
  current: OpenDataset,
  filter: FlightFilter,
  altitude: Range,
  around: Around,
  name: string,
): Uint8Array {
  if (!(name in filter.attributes)) return current.visible;
  const { [name]: _own, ...attributes } = filter.attributes;
  return passing(current, { ...filter, attributes }, altitude, around);
}

/** The same for the altitude band. */
export function passingWithoutBand(
  current: OpenDataset,
  filter: FlightFilter,
  altitude: Range,
  around: Around,
): Uint8Array {
  if (altitude[0] === null && altitude[1] === null) return current.visible;
  return passing(current, filter, NO_LIMITS, around);
}

/** Whether time limits decide which flights pass, and not only what is drawn of them. */
export const asksForTime = ({ area, attributes }: FlightFilter, known: AttributesApi): boolean =>
  area !== null || Object.keys(attributes).some((name) => known.state(name).table?.hasMoments);

export interface Chip {
  key: string;
  text: string;
  /** Why it hides nothing, or not yet what it should: what it needs is still on its way, or could not be found. */
  idle?: string;
  remove(viewer: ViewerApi): void;
}

/** "Altitude up to 5,000 ft", empty without any limit. */
export const bandText = ([low, high]: Range): string =>
  low === null && high === null ? '' : `Altitude ${rangeText(low, high, feet, 'ft')}`;

/** Every active filter in words, in the order in which the panel shows them. */
export function chips(
  { filter, altitude, recurring }: Pick<ViewerState, 'filter' | 'altitude' | 'recurring'>,
  { flights, areaProblem }: Pick<OpenDataset, 'flights' | 'areaProblem'>,
  attributes: AttributesApi,
): Chip[] {
  const list: Chip[] = [];
  if (filter.text.trim() !== '')
    list.push({
      key: 'text',
      text: `“${filter.text.trim()}”`,
      remove: (viewer) => setFilter(viewer, { text: '' }),
    });
  if (altitude[0] !== null || altitude[1] !== null)
    list.push({
      key: 'altitude',
      text: bandText(altitude),
      remove: (viewer) => viewer.store.set({ altitude: NO_LIMITS }),
    });
  if (recurring)
    list.push({
      key: 'recurring',
      text: recurringText(recurring),
      remove: (viewer) => viewer.store.set({ recurring: null }),
    });
  if (filter.area)
    list.push({
      key: 'area',
      text: areaText(filter.area),
      idle: areaProblem === null ? undefined : 'The flights in the area are not known, so it hides nothing.',
      remove: (viewer) => setFilter(viewer, { area: null }),
    });
  for (const [name, conditions] of Object.entries(filter.attributes))
    list.push({
      key: `attributes ${name}`,
      text: attributesText(name, conditions, attributes),
      idle: idleText(name, conditions, attributes),
      remove: (viewer) => setAttributes(viewer, name, null),
    });
  for (const [column, condition] of Object.entries(filter.columns))
    list.push({
      key: `column ${column}`,
      text: conditionText(column, condition, flights.kind(column)),
      idle:
        flights.column(column) === null
          ? `This recording has no column “${columnLabel(column)}”, so it hides nothing.`
          : undefined,
      remove: (viewer) => setCondition(viewer, column, null),
    });
  if (filter.flights)
    list.push({
      key: 'flights',
      text: `${filter.flights.label} · ${plural(filter.flights.ids.length, 'flight')}`,
      remove: (viewer) => setFilter(viewer, { flights: null }),
    });
  return list;
}

/** The filters that a result was calculated with, except time and altitude: its scope has those. */
export function resultFilters(
  { filter }: Pick<ShownResult, 'filter'>,
  current: Pick<OpenDataset, 'flights' | 'areaProblem'>,
  attributes: AttributesApi,
): string[] {
  if (!filter) return [];
  return chips({ filter, altitude: NO_LIMITS, recurring: null }, current, attributes).map(({ text }) => text);
}

function idleText(
  name: string,
  conditions: AttributeConditions,
  attributes: AttributesApi,
): string | undefined {
  const { status, table } = attributes.state(name);
  if (table && status === 'loading') return 'It is being calculated again. Until then it is as before.';
  if (table) {
    const asked = 'columns' in conditions ? Object.keys(conditions.columns) : [];
    const gone = asked.filter((column) => !table.columns.some((info) => info.name === column));
    return gone.length > 0 ? `There is no “${gone.join(', ')}” any more, so it hides nothing.` : undefined;
  }
  if (status === 'loading') return 'It is being calculated and hides nothing yet.';
  return 'Its values are not there, so it hides nothing.';
}

const areaText = (area: NonNullable<FlightFilter['area']>) =>
  'airspace' in area ? `Through ${area.airspace.name}` : `Area with ${count(area.polygon.length)} corners`;

/** "Runway use: landing, EDDH, 23". The conditions stand in the order of the table, whichever was chosen first. */
export function attributesText(
  name: string,
  conditions: AttributeConditions,
  attributes: AttributesApi,
): string {
  const title = attributes.list.find((entry) => entry.name === name)?.title ?? name;
  if ('none' in conditions) return `${title}: none`;
  const known = attributes.state(name).table?.columns ?? [];
  const place = (column: string) => known.findIndex((info) => info.name === column);
  const parts = Object.entries(conditions.columns)
    .sort(([a], [b]) => place(a) - place(b))
    .map(([column, condition]) => attributeText(known[place(column)] ?? null, column, condition));
  return `${title}: ${parts.join(', ')}`;
}

function attributeText(info: AttributeColumn | null, column: string, condition: ColumnCondition): string {
  if ('in' in condition)
    return namesText(
      condition.in.map((value) => valueText(info, value)),
      ' or ',
    );
  if ('match' in condition) return `“${condition.match}”`;
  const show = (value: number) => valueText(info, value);
  const range = rangeText(condition.min ?? null, condition.max ?? null, show, info?.unit ?? '');
  return `${info?.title ?? column} ${range}`;
}

/** At most three names. */
const namesText = (names: string[], between: string) =>
  names.length > 3 ? `${names.slice(0, 2).join(', ')} and ${names.length - 2} more` : names.join(between);

export function conditionText(column: string, condition: ColumnCondition, kind: Kind): string {
  const label = columnLabel(column);
  if ('in' in condition)
    return `${label}: ${namesText(
      condition.in.map((value) => categoryLabel(column, value, kind)),
      ', ',
    )}`;
  if ('match' in condition) return `${label}: “${condition.match}”`;
  const { factor, unit } = columnUnit(column);
  const show = (value: number) =>
    kind ? moment(value, kind) : number(Math.round(value * factor * 100) / 100);
  return `${label} ${rangeText(condition.min ?? null, condition.max ?? null, show, unit)}`;
}

function rangeText(
  min: number | null,
  max: number | null,
  show: (value: number) => string,
  unit: string,
): string {
  const end = unit ? ` ${unit}` : '';
  if (min === null) return `up to ${show(max!)}${end}`;
  if (max === null) return `from ${show(min)}${end}`;
  return `${show(min)} to ${show(max)}${end}`;
}
