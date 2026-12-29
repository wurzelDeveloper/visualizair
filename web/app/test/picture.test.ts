import { expect, it } from 'vitest';
import { CaptionDrawing, type LineLook, shorten, wrap } from '../src/picture/picture';

const measure = (text: string) => text.length;

it('breaks long texts into lines', () => {
  expect(wrap('one two three four', 9, measure)).toEqual(['one two', 'three', 'four']);
  expect(wrap('incomprehensibilities no', 9, measure)).toEqual(['incomprehensibilities', 'no']);
});

it('shortens a name and never its number', () => {
  expect(shorten('A320', ' (12)', 20, measure)).toBe('A320 (12)');
  expect(shorten('a very long name', ' (1,234)', 14, measure)).toBe('a ver… (1,234)');
});

it('draws the entries of lines as they look on the map', () => {
  let arcs = 0;
  let holds = 0;
  const boxes: { color: string; left: number; width: number }[] = [];
  const context = {
    fillStyle: '',
    measureText: (text: string) => ({ width: text.length }),
    fillText: () => undefined,
    fillRect: (left: number, _top: number, width: number) =>
      boxes.push({ color: context.fillStyle, left, width }),
    ...{ beginPath: () => undefined, moveTo: () => undefined, lineTo: () => undefined },
    ...{ arcTo: () => arcs++, roundRect: () => holds++, stroke: () => undefined },
  };
  const colors = { background: '#000', text: '#fff', muted: '#999', line: '#333' };
  const entry = (label: string, color: string | null, look?: LineLook) => ({
    ...{ label, color, count: null, hidden: false, look },
  });
  const legend = {
    ...{ title: 'Procedures', unit: '', ramp: null, missing: null, rules: [] },
    entries: [
      ...[entry('SID', 'red'), entry('VFR routes', 'green', 'dashed')],
      ...[entry('Turn', null, 'turn'), entry('Hold', null, 'hold')],
    ],
  };
  new CaptionDrawing(context as unknown as CanvasRenderingContext2D, 1000, colors, 'sans-serif').draw(
    { title: '', period: '', flights: '', filters: '', legends: [legend], source: '' },
    0,
  );
  const widths = (color: string) => boxes.filter((box) => box.color === color).map(({ width }) => width);
  expect(widths('red')).toEqual([16]);
  expect(widths('green')).toEqual([6, 6]);
  expect([arcs, holds]).toEqual([1, 1]);
  expect(widths(colors.muted)).toEqual([2, 2, 2, 2, 2]);
});
