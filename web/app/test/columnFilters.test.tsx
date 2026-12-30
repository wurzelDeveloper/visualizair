// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import {
  type AttributesApi,
  type AttributeTable,
  createStore,
  type FlightFilter,
  type OpenDataset,
  type ViewerApi,
  type ViewerState,
} from '@visualizair/sdk';
import { attributesOfPoints } from '../../sdk/src/plugin/points';
import { ColumnFilters } from '../src/filters/ColumnFilters';
import { ServicesContext } from '../src/hooks';
import { flightTable } from './table';

vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
let close = () => {};
beforeEach(() => localStorage.clear());
afterEach(() => close());

const MANY = 700;
/** Of the recordings, because the page remembers for each which sections are open. */
let number = 0;
const flights = flightTable(
  {
    callsign: Array.from({ length: MANY }, (_, i) => `${i % 7 === 0 ? 'DLH' : 'BAW'}${i}`),
    kind: Array.from({ length: MANY }, (_, i) => (i % 2 ? 'flight' : 'ground')),
    operator: Array.from({ length: MANY }, () => 'one'),
    seen: Float64Array.from({ length: MANY }, (_, i) => 1789689600 + i),
  },
  { seen: 'time' },
);

function show(
  filter: Partial<FlightFilter> = {},
  points: Record<string, string> = {},
  extras: string[] = [],
  table = flights,
) {
  const store = createStore<ViewerState>({
    filter: { text: '', columns: {}, area: null, flights: null, attributes: {}, ...filter },
    altitude: [null, null],
  } as ViewerState);
  const load = vi.fn(async () => undefined as unknown as AttributeTable);
  const attributes = {
    list: attributesOfPoints({ manifest: { extra_columns: { points } } } as never),
    state: () => ({ status: 'off', table: null, progress: 0, text: '', error: null }),
    onChange: () => () => undefined,
    load,
  } as unknown as AttributesApi;
  const viewer = { store, attributes, moments: null, on: () => () => undefined };
  const current = {
    flights: table,
    visible: new Uint8Array(MANY).fill(1),
    detail: { id: `day ${number++}`, start: 1789689600, extraFlightColumns: extras },
  } as unknown as OpenDataset;
  const host = document.body.appendChild(document.createElement('div'));
  const root = createRoot(host);
  close = () => {
    close = () => {};
    act(() => root.unmount());
    host.remove();
  };
  act(() =>
    root.render(
      <ServicesContext value={{ viewer: viewer as unknown as ViewerApi } as never}>
        <ColumnFilters current={current} />
      </ServicesContext>,
    ),
  );
  const click = (element: Element | undefined) => act(() => (element as HTMLElement).click());
  const line = (text: string) => {
    const label = [...document.querySelectorAll('label')].find((label) => label.textContent.includes(text));
    return label && { box: label.querySelector('input')!, count: label.querySelector('.count')?.textContent };
  };
  return {
    ...{ host, store, load, line, click },
    titles: () => [...host.querySelectorAll('.fold h3')].map((title) => title.textContent),
    openChooser: () => {
      const panel = host.querySelector('[popover]')!;
      act(() => void panel.dispatchEvent(Object.assign(new Event('toggle'), { newState: 'open' })));
      return panel;
    },
    type: (label: string, text: string) =>
      act(() => {
        const field = document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
        // React compares with the value that it has set itself.
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, text);
        field.dispatchEvent(new Event('input', { bubbles: true }));
      }),
  };
}

const START = ['Squawk', 'sector', 'Kind'];

it('offers all other columns in a chooser, and remembers what somebody has chosen', () => {
  const page = show({}, { sector: 'BIGINT', notes: 'VARCHAR[]' });
  expect(page.titles()).toEqual(START);
  const panel = page.openChooser();
  const names = [...panel.querySelectorAll('.name')].map((name) => name.textContent);
  expect(names).toEqual(['Callsign', 'operator', 'seen', 'Callsign during the flight']);
  page.type('Search the columns', 'OPER');
  expect(panel.querySelectorAll('li')).toHaveLength(1);
  page.click(page.line('operator')!.box);
  expect(page.titles()).toEqual(['operator', ...START]);
  page.type('Search the columns', 'nothing');
  expect(panel.textContent).toContain('No column has this text in its name.');
  close();
  expect(show({}, { sector: 'BIGINT' }).titles()).toEqual(['operator', ...START]);
});

it('never hides a filter that is used, and takes it away with its column', () => {
  const page = show({
    columns: { callsign: { match: 'dlh*' } },
    attributes: { 'points.callsign': { columns: { value: { in: ['DLH1'] } } } },
  });
  expect(page.titles()).toEqual(['Callsign', 'Squawk', 'Callsign during the flight', 'Kind']);
  page.openChooser();
  expect(page.line('operator')!.box.checked).toBe(false);
  const panel = page.host.querySelector('[popover]')!;
  const [flight, during] = [...panel.querySelectorAll('input[type=checkbox]')].filter(
    (box) => (box as HTMLInputElement).checked,
  );
  page.click(flight);
  expect(page.store.get().filter.columns).toEqual({});
  page.click(during);
  expect(page.store.get().filter.attributes).toEqual({});
  expect(page.titles()).toEqual(['Squawk', 'Kind']);
});

it('searches in very many values, and never shows more than fifty', () => {
  localStorage.setItem('visualizair.filterColumns', '["flights.callsign"]');
  const page = show();
  const hint = () => page.host.querySelector('[role=status]')!.textContent;
  const lines = () => page.host.querySelectorAll('section:first-of-type .facet li label').length;
  expect(lines()).toBe(6);
  expect(hint()).toContain('6 most frequent of 700 values');
  page.type('Search in Callsign', 'baw');
  expect(hint()).toBe('600 values match this text. The 50 most frequent are shown.');
  expect(lines()).toBe(51); // with the line for all of them
  page.type('Search in Callsign', 'dlh*');
  expect(page.line('All 100 values like “dlh*”')!.count).toBe('100');
  page.click(page.line('All 100 values')!.box);
  expect(page.store.get().filter.columns).toEqual({ callsign: { match: 'dlh*' } });
  // The filter follows what is typed, until there is nothing left to ask for.
  page.type('Search in Callsign', 'dlh7');
  expect(page.store.get().filter.columns).toEqual({ callsign: { match: 'dlh7' } });
  page.type('Search in Callsign', '');
  expect(page.store.get().filter.columns).toEqual({});
  page.type('Search in Callsign', 'nobody');
  expect(hint()).toBe('No value matches this text.');
  page.type('Search in Callsign', 'DLH7');
  page.click(page.line('DLH700')?.box ?? page.line('DLH77')!.box);
  expect(page.store.get().filter.columns).toEqual({ callsign: { in: [expect.stringMatching(/^DLH7/)] } });
});

it('keeps a ticked value in sight, whatever is searched', () => {
  const page = show({ columns: { callsign: { in: ['DLH7'] } } });
  page.type('Search in Callsign', 'baw');
  expect(page.line('DLH7')!.box.checked).toBe(true);
});

it('gives a range to times, and calculates a column of the positions only when it is opened', () => {
  localStorage.setItem('visualizair.filterColumns', '["flights.seen"]');
  const page = show();
  expect(page.host.querySelectorAll('[aria-label^="seen, at"]')).toHaveLength(2);
  expect(page.load).not.toHaveBeenCalled();
  page.click(
    [...page.host.querySelectorAll('.fold-button')].find(({ textContent }) => textContent === 'Squawk'),
  );
  expect(page.load).toHaveBeenCalledExactlyOnceWith('points.squawk');
});

it('closes long lists of own columns at first', () => {
  const extras = Array.from({ length: 6 }, (_, i) => `own ${i}`);
  const values = Array.from({ length: MANY }, (_, i) => (i % 2 ? 'a' : 'b'));
  const many = flightTable({ kind: values, ...Object.fromEntries(extras.map((name) => [name, values])) });
  const isOpen = (table: typeof flights, columns: string[]) => {
    const { host } = show({}, {}, columns, table);
    const open = [...host.querySelectorAll('.fold-button')].filter(
      (button) => button.getAttribute('aria-expanded') === 'true',
    );
    const names = open.map(({ textContent }) => textContent);
    close();
    return names;
  };
  expect(isOpen(many, extras)).toEqual(['Kind']);
  expect(isOpen(many, extras.slice(1))).toEqual(['Kind', ...extras.slice(1)]);
});
