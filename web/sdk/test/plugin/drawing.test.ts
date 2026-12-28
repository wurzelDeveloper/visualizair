import { flightAlpha } from '@visualizair/tracks';
import { describe, expect, it } from 'vitest';
import { chooseLabels } from '../../src/plugin/labels.ts';
import { PolygonIndex } from '../../src/plugin/polygonIndex.ts';
import { tintFlights } from '../../src/plugin/tint.ts';

describe('chooseLabels', () => {
  const positions = Float64Array.of(8.5, 50, 8.51, 50, 20, 50, NaN, 50);
  const radii = Float32Array.of(5, 20, 5, 99);
  const name = (row: number) => ['EDDF', 'EDDM', 'EPWA', 'none'][row]!;

  it('keeps the largest where there is room for only one', () => {
    expect(chooseLabels(positions, radii, name, 5)).toEqual([1, 2]);
  });

  it('shows more after zooming in', () => {
    expect(chooseLabels(positions, radii, name, 16).sort()).toEqual([0, 1, 2]);
  });

  it('leaves out rows without a text', () => {
    expect(chooseLabels(positions, null, () => '', 5)).toEqual([]);
  });
});

describe('PolygonIndex', () => {
  const square = (west: number, south: number, size: number) => [
    ...[west, south, west + size, south],
    ...[west + size, south + size, west, south + size],
  ];
  const index = new PolygonIndex([
    square(0, 0, 10),
    square(5, 5, 1),
    square(175, 0, 10),
    [],
    [0, 0, 9, 0, 0, 9],
  ]);

  it('finds the polygon on top', () => {
    expect(index.rowAt(5.5, 5.5)).toBe(1);
    expect(index.rowAt(8, 8)).toBe(0);
    expect(index.rowAt(1, 1)).toBe(4);
    expect(index.rowAt(50, 5)).toBeNull();
  });

  it('goes on beyond the 180th meridian', () => {
    expect(index.rowAt(-178, 3)).toBe(2);
    expect(index.rowAt(178, 3)).toBe(2);
  });
});

describe('tintFlights', () => {
  const plain = flightAlpha(1, false, false);
  const bytes = () => Uint8Array.of(1, 2, 3, plain, 1, 2, 3, plain, 1, 2, 3, 0);

  it('gives flights their colour and leaves hidden ones hidden', () => {
    const colors = bytes();
    tintFlights(colors, Int32Array.of(0x0a0b0c, -1, 0x0a0b0c));
    expect([...colors.subarray(0, 3)]).toEqual([10, 11, 12]);
    expect(colors[3]).toBe(flightAlpha(1, true, false));
    expect([...colors.subarray(4)]).toEqual([1, 2, 3, plain, 1, 2, 3, 0]);
  });

  it('dims flights without a value, and hides what a plugin hides', () => {
    const colors = bytes();
    tintFlights(colors, Int32Array.of(-1, 0x0a0b0c, -1), { others: 0.2, hidden: Uint8Array.of(0, 1, 0) });
    expect(colors[3]).toBe(flightAlpha(0.2, false, false));
    expect(colors[7]).toBe(0);
    expect(colors[11]).toBe(0);
  });
});
