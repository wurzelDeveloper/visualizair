import type { Layer, LayerProps } from '@deck.gl/core';
import { _TextBackgroundLayer as RectangleLayer, TextLayer } from '@deck.gl/layers';
import { packedColor } from '../style/color.ts';
import type { ResolvedStyle, Rgb } from '../types.ts';
import type { AirspaceTable } from './airspaceTable.ts';
import type { LabelBoard } from './board.ts';
import { kindLook } from './kinds.ts';
import { extentOf, type PlaceIndex } from './placeIndex.ts';
import type { Region } from './region.ts';
import { SAME_SIZE } from './sameSize.ts';

type Matrix = Exclude<LayerProps['modelMatrix'], null | undefined>;
type Place = [longitude: number, latitude: number, metres: number];

/** One line of text, or a part of one, near a place. */
export interface Piece {
  at: Place;
  text: string;
  /** Pixels from the place to the middle of the text, or to one of its ends. */
  offset: [x: number, y: number];
  align: 'start' | 'middle' | 'end';
  size: number;
  color: Rgb;
}

/** The line between the upper and the lower limit. */
interface Bar {
  at: Place;
  offset: [x: number, y: number];
  width: number;
  color: Rgb;
}

export interface Labels {
  pieces: Piece[];
  bars: Bar[];
}

/** Letters for a size of about 12 pixels: drawn from much larger ones they would have holes. */
const FONT = { sdf: true, fontSize: 32, buffer: 10, radius: 10, smoothing: 0.2 };
/** Width of a letter and height of a line, as parts of the size of the text. Roughly, for capitals and digits. */
export const LETTER = 0.66;
export const LINE = 1.25;
const LONGEST_NAME = 24;
/** Between label and label. */
const MARGIN = 6;
/** So many times the size of its label an airspace must have, or the label hides what it names. */
const ROOMY = 1.5;
/** From farther away the map shows where airspaces are, and names would only cover the traffic. */
export const LABELS_FROM = 6.5;

export const rgb = (hex: string): Rgb => {
  const color = packedColor(hex);
  return [color >> 16, (color >> 8) & 255, color & 255];
};

/** Heights as short as on a chart: feet above the sea are a plain number. */
export function shortLimit(text: string): string {
  const [height = ''] = text.split(/,| \(/);
  if (height === 'unlimited') return 'UNL';
  if (height === 'not published' || height === '') return '?';
  if (height === '0 m') return '0';
  return height.replace(/^([\d.]+) ft( MSL)?$/, '$1').replace(/^([\d.]+) ft AGL$/, '$1 AGL');
}

/** "EDR302": country, prohibited, restricted or danger, and number. Charts write ED-R302. */
export const chartNumber = (text: string): string => text.replace(/^([A-Z]{2})([PRD])(\d)/, '$1-$2$3');

/** Restricted areas are known by their number, others by their name. */
function labelName(table: AirspaceTable, row: number, longest: number): string {
  const name = table.column('name')[row] ?? '';
  const isNumbered = table.groups[row] === 'special_use';
  const text = chartNumber((isNumbered && table.column('designator')[row]) || name);
  if (text.length <= longest) return text;
  const [first = ''] = text.split(/ ?[/(,]/);
  return first.length >= 3 && first.length <= longest ? first : `${text.slice(0, longest - 1)}…`;
}

export interface LabelRoom {
  style: ResolvedStyle;
  region: Region;
  board: LabelBoard;
  /** Whether each volume gets a label, even if there is no room. */
  always: boolean;
}

/**
 * Name, class and limits of the volumes in `rows`, the most important first. A label appears when its airspace is large
 * enough for it, and if there is no room, the name goes first.
 */
export function airspaceLabels(
  table: AirspaceTable,
  index: PlaceIndex,
  rows: readonly number[],
  { style, region, board, always }: LabelRoom,
): Labels {
  const { labelPlaces, upper, lower } = table;
  const size = style.airspaces.label_size;
  const ink = rgb(String(style.page.text));
  const labels: Labels = { pieces: [], bars: [] };
  const pixelsPerDegree = (512 * 2 ** region.zoom) / 360;
  for (const row of rows) {
    const [longitude, latitude] = [labelPlaces[2 * row]!, labelPlaces[2 * row + 1]!];
    const box = index.box(row, row + 1);
    if (!box || !region.contains(longitude, latitude)) continue;
    const name = labelName(table, row, always ? Infinity : LONGEST_NAME);
    const letter = table.classes[row] ?? '';
    const top = shortLimit(table.column('upper_text')[row] ?? '');
    const bottom = shortLimit(table.column('lower_text')[row] ?? '');
    // An area of the user has a name only. Two question marks would say nothing.
    const hasLimits = !table.isPlain(row);

    const fraction = hasLimits ? Math.max(top.length, bottom.length) * size * LETTER : 0;
    const letterWidth = letter && size * 1.35;
    const inner = fraction + Number(letterWidth || 0);
    const [across, along] = extentOf(box);
    const room = [
      across * pixelsPerDegree,
      (along * pixelsPerDegree) / Math.cos((latitude * Math.PI) / 180),
    ] as const;
    if (!always && (room[0] < ROOMY * inner || room[1] < ROOMY * 2 * LINE * size)) continue;

    const height = Number.isNaN(upper[row]!) ? (Number.isNaN(lower[row]!) ? 0 : lower[row]!) : upper[row]!;
    const place = board.place(longitude, latitude, height);
    if (!place) continue;
    const [x, y] = place;
    const nameWidth = name.length * size * 0.9 * LETTER;
    const half = 0.5 * inner + MARGIN;
    const fractionHalf = hasLimits ? LINE * size + MARGIN : 0;
    const nameHeight = LINE * size * 0.9;
    const withName =
      name !== '' &&
      (always || nameWidth < room[0]) &&
      board.take(
        x - Math.max(half, 0.5 * nameWidth + MARGIN),
        y - fractionHalf - nameHeight,
        x + Math.max(half, 0.5 * nameWidth + MARGIN),
        y + fractionHalf,
      );
    if (!withName && !board.take(x - half, y - fractionHalf, x + half, y + fractionHalf) && !always) continue;

    const at: Place = [longitude, latitude, height];
    const color = rgb(style.airspaces.groups[table.groups[row]!] ?? style.airspaces.groups.other!);
    const middle = 0.5 * Number(letterWidth || 0);
    const piece = (text: string, offset: [number, number], scale = 1, own: Rgb = ink): void =>
      void labels.pieces.push({ at, text, offset, align: 'middle', size: size * scale, color: own });
    if (letter) piece(letter, [-0.5 * fraction, 0], 1.35, color);
    if (hasLimits) {
      piece(top, [middle, -0.56 * LINE * size]);
      piece(bottom, [middle, 0.56 * LINE * size]);
      labels.bars.push({ at, offset: [middle, 0], width: fraction, color });
    }
    if (withName) piece(name, [0, -fractionHalf - 0.4 * nameHeight], 0.9);
  }
  return labels;
}

/** Rows in the order in which they get their labels. */
export function byImportance(table: AirspaceTable, index: PlaceIndex, rows: number[]): number[] {
  const rank = (row: number): number =>
    kindLook(table.kinds[row]!, table.groups[row]!, table.classes[row]!).rank;
  const area = new Map(
    rows.map((row) => {
      const box = index.box(row, row + 1);
      const [across, along] = box ? extentOf(box) : [0, 0];
      return [row, across * along];
    }),
  );
  return rows.toSorted((a, b) => rank(b) - rank(a) || area.get(b)! - area.get(a)!);
}

/** Moves things up to their heights without making them anew. */
export const heightMatrix = (altitudeScale: number): Matrix =>
  [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, altitudeScale, 0, 0, 0, 0, 1] as Matrix;

/** `altitudeScale` moves the labels up to the airspaces. */
export function labelLayers(
  id: string,
  labels: Labels,
  style: ResolvedStyle,
  altitudeScale: number,
): Layer[] {
  const paper = rgb(String(style.basemap.label_halo));
  const common = {
    billboard: true,
    extensions: SAME_SIZE,
    modelMatrix: heightMatrix(altitudeScale),
    parameters: { depthCompare: 'always', depthWriteEnabled: false },
  } as const;
  const bar = (name: string, more: number, color: ((bar: Bar) => Rgb) | Rgb) =>
    new RectangleLayer<Bar>({
      ...common,
      id: `${id}-${name}`,
      data: labels.bars,
      getPosition: ({ at }) => at,
      getPixelOffset: ({ offset }) => offset,
      getBoundingRect: ({ width }) => [-0.5 * width - more, -0.5 - more, width + 2 * more, 1 + 2 * more],
      getSize: 1,
      fontSize: 1,
      getFillColor: color as never,
      getLineWidth: 0,
    });
  return [
    bar('bar-halo', 1.5, paper),
    new TextLayer<Piece>({
      ...common,
      id: `${id}-text`,
      data: labels.pieces,
      getPosition: ({ at }) => at,
      getText: ({ text }) => text,
      getPixelOffset: ({ offset }) => offset,
      getTextAnchor: ({ align }) => align,
      getAlignmentBaseline: 'center',
      getSize: ({ size }) => size,
      getColor: ({ color }) => color,
      fontFamily: String(style.page.font),
      fontWeight: 600,
      characterSet: 'auto',
      fontSettings: FONT,
      outlineWidth: FONT.radius * 0.7,
      outlineColor: paper,
    }),
    bar('bar', 0, ({ color }) => color),
  ];
}
