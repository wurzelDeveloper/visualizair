// @vitest-environment happy-dom
import { beforeEach, expect, it, vi } from 'vitest';
import type { DatasetDetail, ResultInfo } from '@visualizair/sdk';
import { canvasWithNote, noteFile, noteText, svgWithNote } from '../src/analyses/sourceNote';

const source = {
  name: 'adsb.lol',
  licence: 'ODbL-1.0',
  attribution: 'adsb.lol contributors',
  url: 'https://a.example',
};
const detail = { title: 'My day', start: 0, end: 86_400, sources: [source] } as unknown as DatasetDetail;
const info = {
  title: 'Density map',
  flights: 12,
  scope: { start: null, end: null, altitudeMin: null, altitudeMax: 3048, recurring: null, where: null },
} as unknown as ResultInfo;
const NOTE = 'Data: adsb.lol (ODbL-1.0). Made with visualizAIR.';

const context = { measureText: (text: string) => ({ width: 6 * text.length }), fillText: vi.fn() };
beforeEach(() => {
  context.fillText.mockClear();
  Object.assign(context, { fillRect: vi.fn(), drawImage: vi.fn(), setTransform: vi.fn() });
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(context as never);
});

it('names source and licence, also if nobody has stated them', () => {
  expect(noteText(detail)).toBe(NOTE);
  expect(noteText({ ...detail, sources: [] })).toContain('source not stated');
});

it('writes a file for tables', () => {
  const text = noteFile(info, 'cells', detail);
  for (const part of ['Density map: cells', '"My day", 12 flights, up to 10,000 ft.', 'Licence: ODbL-1.0'])
    expect(text).toContain(part);
  expect(text).toContain('To be named as: adsb.lol contributors\nhttps://a.example');
  expect(noteFile(info, 'cells', { ...detail, sources: [] })).toContain('Ask before you pass anything on.');
});

it('writes the note below a drawing, in lines that fit', () => {
  const svg =
    '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100"><rect width="100%" height="100%" fill="#ffffff"/></svg>';
  const note = noteText({ ...detail, sources: [{ ...source, name: '<b>A&B</b>' }] });
  const made = svgWithNote(svg, note, 'Inter, sans-serif');
  const { documentElement: root } = new DOMParser().parseFromString(made, 'image/svg+xml');
  const lines = [...root.querySelectorAll('text')];
  expect(lines.length).toBeGreaterThan(1);
  expect(lines.map((line) => line.textContent).join(' ')).toBe(note);
  const height = Number(root.getAttribute('height'));
  expect(root.getAttribute('viewBox')).toBe(`0 0 200 ${height}`);
  for (const line of lines) expect(Number(line.getAttribute('y'))).toBeGreaterThan(100);
  expect(Number(lines.at(-1)!.getAttribute('y'))).toBeLessThan(height);
});

it('makes a picture higher by its note', () => {
  const chart = Object.assign(document.createElement('canvas'), { width: 1200, height: 600 });
  const canvas = canvasWithNote(chart, 3, NOTE, 'Inter');
  expect(canvas.width).toBe(1200);
  expect(canvas.height).toBeGreaterThan(600);
  expect(context.fillText.mock.calls.map(([text]) => text).join(' ')).toBe(NOTE);
});
