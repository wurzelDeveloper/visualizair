import type { DatasetDetail, ResultInfo } from '@visualizair/sdk';
import { wrap } from '../picture/picture';
import { dataText } from '../status/dataText';
import { scopeText } from './scope';

/** What has to stand with a result that leaves the page: "Data: adsb.lol (ODbL-1.0). Made with visualizAIR." */
export const noteText = (detail: DatasetDetail): string => `${dataText(detail)}. Made with visualizAIR.`;

/** For tables. A CSV file has no place for it: most programs would read it as data. */
export function noteFile(info: ResultInfo, table: string, detail: DatasetDetail): string {
  const sources = detail.sources.flatMap(({ name, licence, attribution, url }) => [
    '',
    `Source: ${name ?? 'not stated'}`,
    `Licence: ${licence ?? 'not stated. Ask before you pass anything on.'}`,
    ...(attribution ? [`To be named as: ${attribution}`] : []),
    ...(url ? [url] : []),
  ]);
  return [
    `${info.title}: ${table}`,
    `Calculated with visualizAIR from the recording "${detail.title}", ${scopeText(info.scope, info.flights, detail)}.`,
    ...(sources.length > 0
      ? sources
      : ['', 'Source and licence: not stated. Ask before you pass anything on.']),
    '',
  ].join('\n');
}

const SIZE = 11;
const LINE = 15;
const PADDING = 6;
const COLOR = '#555555';
const FONT = `${SIZE}px`;

/** Measures with a canvas, because a picture that is not in the page has no sizes. */
function linesOf(note: string, width: number, fontFamily: string): string[] {
  const context = document.createElement('canvas').getContext('2d')!;
  context.font = `${FONT} ${fontFamily}`;
  return wrap(note, width - 2 * PADDING, (text) => context.measureText(text).width);
}

const heightOf = (lines: string[]) => lines.length * LINE + PADDING;
const baseline = (line: number) => (line + 1) * LINE - 3;

/** The drawing with the note below it. Its background takes 100 % of the height, so it grows with it. */
export function svgWithNote(svg: string, note: string, fontFamily: string): string {
  const { documentElement: root } = new DOMParser().parseFromString(svg, 'image/svg+xml');
  const [width, height] = [Number(root.getAttribute('width')), Number(root.getAttribute('height'))];
  const lines = linesOf(note, width, fontFamily);
  const total = height + heightOf(lines);
  root.setAttribute('height', String(total));
  root.setAttribute('viewBox', `0 0 ${width} ${total}`);
  for (const [i, line] of lines.entries()) {
    const text = root.ownerDocument.createElementNS('http://www.w3.org/2000/svg', 'text');
    const place = { x: PADDING, y: height + baseline(i), fill: COLOR, 'font-size': FONT };
    for (const [name, value] of Object.entries(place)) text.setAttribute(name, String(value));
    text.setAttribute('font-family', fontFamily);
    text.textContent = line;
    root.append(text);
  }
  return new XMLSerializer().serializeToString(root);
}

export function canvasWithNote(
  chart: HTMLCanvasElement,
  scale: number,
  note: string,
  fontFamily: string,
): HTMLCanvasElement {
  const lines = linesOf(note, chart.width / scale, fontFamily);
  const canvas = document.createElement('canvas');
  canvas.width = chart.width;
  canvas.height = chart.height + Math.ceil(heightOf(lines) * scale);
  const context = canvas.getContext('2d')!;
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(chart, 0, 0);
  context.setTransform(scale, 0, 0, scale, 0, chart.height);
  context.font = `${FONT} ${fontFamily}`;
  context.fillStyle = COLOR;
  lines.forEach((line, i) => context.fillText(line, PADDING, baseline(i)));
  return canvas;
}
