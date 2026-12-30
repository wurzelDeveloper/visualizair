import { expect, it } from 'vitest';
import { readGrouped, readNumber } from '../src/ui/readNumber';

it('takes a point or a comma before the decimals, and both only as the page writes them', () => {
  const same: [string, number | null][] = [
    ...([
      ['1.5', 1.5],
      ['1,5', 1.5],
      ['-0,25', -0.25],
      ['.5', 0.5],
      ['1.234', 1.234],
    ] as [string, number][]),
    ...([
      ['1,234.5', 1234.5],
      ['1,234,567', 1234567],
      ['+7', 7],
      ['0,125', 0.125],
    ] as [string, number][]),
    ...(['1.234,5', '1,23,4', '1 5', 'Infinity', '1e5', '0x10', '', '-', '9'.repeat(400)].map((text) => [
      text,
      null,
    ]) as [string, null][]),
  ];
  for (const [text, number] of same) {
    expect(readNumber(text), text).toBe(number);
    expect(readGrouped(text), text).toBe(number);
  }
});

it('takes a comma before three digits for thousands in a filter, and for nothing in a label', () => {
  expect(readGrouped('10,000')).toBe(10_000);
  expect(readNumber('10,000')).toBeNull();
});
