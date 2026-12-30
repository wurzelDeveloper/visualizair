// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { type SortOrder, VirtualTable } from '../src/ui/VirtualTable';

vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
let root: Root;
let host: HTMLElement;
beforeEach(() => {
  host = document.body.appendChild(document.createElement('div'));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

let ids: Int32Array;
const chosen: number[] = [];
const draw = (rows: number[], order: SortOrder | null = null) => {
  ids = Int32Array.from(rows);
  const columns = [{ key: 'id', width: 100, numeric: true, label: 'Flight' }];
  act(() =>
    root.render(
      <VirtualTable
        {...{ label: 'Flights', columns, order, ids, onOrder: () => undefined }}
        rows={ids.length}
        cell={(_, position) => String(ids[position])}
        onChoose={(position) => chosen.push(ids[position]!)}
      />,
    ),
  );
};
/** Presses the keys, and says which flight is chosen then. */
const press = (...keys: string[]) => {
  const grid = host.querySelector('[role=grid]')!;
  chosen.length = 0;
  for (const key of [...keys, 'Enter'])
    act(
      () => void grid.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })),
    );
  return chosen.at(-1) ?? null;
};

it('goes on with the next row after the current one has left the list', () => {
  draw([1, 2, 3, 4, 5, 6]);
  expect(press('ArrowDown', 'ArrowDown')).toBe(2);
  draw([1, 3, 4, 5, 6]);
  // No other row takes its place by itself.
  expect(press()).toBeNull();
  expect(press('ArrowDown')).toBe(3);
  draw([1, 4, 5, 6]);
  draw([1, 6]);
  expect(press('ArrowDown')).toBe(6);
  draw([1]);
  expect(press('ArrowDown')).toBe(1);
  draw([1, 6, 7]);
  expect(press('ArrowDown')).toBe(6);
});

it('goes back from there as well', () => {
  draw([1, 2, 3, 4]);
  press('ArrowDown', 'ArrowDown', 'ArrowDown');
  draw([1, 2, 4]);
  expect(press('ArrowUp')).toBe(2);
});

it('goes on at the same place when a label moves the row to another one', () => {
  const byLabel = { column: 'label', descending: false };
  draw([1, 2, 3, 4, 5], byLabel);
  expect(press('ArrowDown')).toBe(1);
  draw([2, 3, 4, 5, 1], byLabel);
  expect(press('ArrowDown')).toBe(2);
});

it('stays with the row when rows before it come or go, and when somebody sorts by hand', () => {
  draw([1, 2, 3, 4]);
  expect(press('ArrowDown', 'ArrowDown', 'ArrowDown')).toBe(3);
  draw([2, 3, 4]);
  expect(press()).toBe(3);
  draw([4, 3, 2], { column: 'id', descending: true });
  expect(press()).toBe(3);
  expect(press('ArrowDown')).toBe(2);
});
