import { visibleFlights } from '@visualizair/sdk';
import type {
  ColumnCondition,
  FlightFilter,
  FlightTable,
  OpenDataset,
  Range,
  ViewerApi,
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

export const NO_FILTER: FlightFilter = { text: '', columns: {}, area: null, flights: null };
const NO_LIMITS: Range = [null, null];

export function setFilter(viewer: ViewerApi, patch: Partial<FlightFilter>): void {
  viewer.store.set({ filter: { ...viewer.store.get().filter, ...patch } });
}

/** Sets or, with null, removes the condition of one column. */
export function setCondition(viewer: ViewerApi, column: string, condition: ColumnCondition | null): void {
  const { [column]: _removed, ...columns } = viewer.store.get().filter.columns;
  setFilter(viewer, { columns: condition ? { ...columns, [column]: condition } : columns });
}

export function clearFilters(viewer: ViewerApi): void {
  viewer.store.set({ filter: NO_FILTER, altitude: NO_LIMITS });
}

/**
 * The flights that pass everything except the condition of `column`. The numbers beside the values of a column have
 * to count these: they say what one would get by ticking another value.
 */
export function passingWithout(
  current: OpenDataset,
  filter: FlightFilter,
  altitude: Range,
  column: string,
): Uint8Array {
  if (!(column in filter.columns)) return current.visible;
  const { [column]: _own, ...columns } = filter.columns;
  return visibleFlights(current.flights, { ...filter, columns }, current.areaIds, altitude);
}

/** The same for the altitude band. */
export function passingWithoutBand(current: OpenDataset, filter: FlightFilter, altitude: Range): Uint8Array {
  if (altitude[0] === null && altitude[1] === null) return current.visible;
  return visibleFlights(current.flights, filter, current.areaIds);
}

export interface Chip {
  key: string;
  text: string;
  remove(viewer: ViewerApi): void;
}

/** Every active filter in words, in the order in which the panel shows them. */
export function chips(filter: FlightFilter, altitude: Range, flights: FlightTable): Chip[] {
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
      text: `Altitude ${rangeText(altitude[0], altitude[1], feet, 'ft')}`,
      remove: (viewer) => viewer.store.set({ altitude: NO_LIMITS }),
    });
  for (const [column, condition] of Object.entries(filter.columns))
    list.push({
      key: `column ${column}`,
      text: conditionText(column, condition, flights.kind(column)),
      remove: (viewer) => setCondition(viewer, column, null),
    });
  if (filter.area)
    list.push({
      key: 'area',
      text: `Area with ${count(filter.area.polygon.length)} corners`,
      remove: (viewer) => setFilter(viewer, { area: null }),
    });
  if (filter.flights)
    list.push({
      key: 'flights',
      text: `${filter.flights.label} · ${plural(filter.flights.ids.length, 'flight')}`,
      remove: (viewer) => setFilter(viewer, { flights: null }),
    });
  return list;
}

function conditionText(column: string, condition: ColumnCondition, kind: Kind): string {
  const label = columnLabel(column);
  if ('in' in condition) {
    const names = condition.in.map((value) => categoryLabel(column, value, kind));
    const shown =
      names.length > 3 ? `${names.slice(0, 2).join(', ')} and ${names.length - 2} more` : names.join(', ');
    return `${label}: ${shown}`;
  }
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
