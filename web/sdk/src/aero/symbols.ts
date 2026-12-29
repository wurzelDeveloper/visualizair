import type { Layer } from '@deck.gl/core';
import { IconLayer } from '@deck.gl/layers';
import type { ResolvedStyle } from '../types.ts';
import { heightMatrix } from './labels.ts';
import type { AeroScene } from './parts.ts';
import { SAME_SIZE } from './sameSize.ts';

/** Pixels of one symbol in the picture that holds all of them, and the size in which it is drawn there. */
const CELL = 64;

type Draw = (path: Path2D) => void;

const polygon =
  (corners: number, radius: number, turn = 0): Draw =>
  (path) => {
    for (let i = 0; i < corners; i++) {
      const angle = turn + (2 * Math.PI * i) / corners;
      path.lineTo(radius * Math.sin(angle), -radius * Math.cos(angle));
    }
    path.closePath();
  };
const circle =
  (radius: number, x = 0, y = 0): Draw =>
  (path) => {
    path.moveTo(x + radius, y);
    path.arc(x, y, radius, 0, 2 * Math.PI);
  };
const all =
  (...draws: Draw[]): Draw =>
  (path) =>
    draws.forEach((draw) => draw(path));
const square =
  (half: number): Draw =>
  (path) =>
    path.rect(-half, -half, 2 * half, 2 * half);

const HEXAGON = polygon(6, 17, Math.PI / 6);
const DOT = circle(3.5);

/** As on aeronautical charts (ICAO Annex 4), from -32 to 32. `lines` are drawn, `areas` are filled. */
const SYMBOLS = {
  vor: { lines: HEXAGON, areas: DOT },
  vor_dme: { lines: all(HEXAGON, square(19)), areas: DOT },
  dme: { lines: square(17), areas: DOT },
  tacan: { lines: polygon(3, 20, Math.PI), areas: DOT },
  ndb: {
    lines: circle(9),
    areas: all(DOT, ...Array.from({ length: 12 }, (_, i) => around(17, i / 12)), ...halfway(23, 18)),
  },
  beacon: { lines: circle(14), areas: DOT },
  /** Every flight has to report there; at the others only on request. */
  compulsory: { lines: polygon(3, 17), areas: polygon(3, 17) },
  report: { lines: polygon(3, 17), areas: null },
  /** The source does not say which of the two it is. Charts have nothing for this. */
  vfr_point: { lines: polygon(3, 17), areas: circle(4.5) },
  waypoint: { lines: star(19), areas: null },
  compulsory_waypoint: { lines: star(19), areas: star(19) },
  /** A fix over which one has to fly before the turn: the symbol of a waypoint in a circle. */
  fly_over: { lines: all(star(19), circle(23)), areas: null },
  /** The same around the symbol of a navaid. */
  ring: { lines: circle(23), areas: null },
  dot: { lines: circle(3), areas: circle(5) },
  airport: { lines: circle(13), areas: circle(4) },
  airfield: { lines: circle(11), areas: null },
  heliport: { lines: all(circle(15), letterH), areas: null },
} satisfies Record<string, { lines: Draw; areas: Draw | null }>;
export type SymbolName = keyof typeof SYMBOLS;

function around(radius: number, turn: number): Draw {
  return circle(1.8, radius * Math.sin(2 * Math.PI * turn), radius * Math.cos(2 * Math.PI * turn));
}

/** With four points and hollow sides. */
function star(radius: number): Draw {
  const inner = 0.3 * radius;
  return (path) => {
    for (let i = 0; i < 8; i++) {
      const reach = i % 2 === 0 ? radius : inner;
      path.lineTo(reach * Math.sin((Math.PI * i) / 4), -reach * Math.cos((Math.PI * i) / 4));
    }
    path.closePath();
  };
}

function halfway(radius: number, count: number): Draw[] {
  return Array.from({ length: count }, (_, i) => around(radius, (i + 0.5) / count));
}

function letterH(path: Path2D): void {
  for (const x of [-5, 5]) {
    path.moveTo(x, -7);
    path.lineTo(x, 7);
  }
  path.moveTo(-5, 0);
  path.lineTo(5, 0);
}

const SYMBOL_NAMES = Object.keys(SYMBOLS) as SymbolName[];

/** All symbols side by side in the colours of a style, each with an edge that sets it off from the tracks. */
export function symbolSheet(ink: string, paper: string): HTMLCanvasElement {
  const canvas = document.createElement('canvas');
  canvas.width = CELL * SYMBOL_NAMES.length;
  canvas.height = CELL;
  const context = canvas.getContext('2d')!;
  context.lineJoin = 'round';
  SYMBOL_NAMES.forEach((name, i) => {
    const { lines, areas } = SYMBOLS[name];
    const [outline, area] = [new Path2D(), new Path2D()];
    lines(outline);
    areas?.(area);
    context.setTransform(1, 0, 0, 1, CELL * (i + 0.5), CELL / 2);
    context.strokeStyle = context.fillStyle = paper;
    context.lineWidth = 12;
    context.stroke(outline);
    context.lineWidth = 7;
    context.stroke(area);
    context.strokeStyle = context.fillStyle = ink;
    context.lineWidth = 4.5;
    context.stroke(outline);
    context.fill(area);
  });
  return canvas;
}

const CELLS = Object.fromEntries(
  SYMBOL_NAMES.map((name, i) => [
    name,
    { x: CELL * i, y: 0, width: CELL, height: CELL, anchorX: CELL / 2, anchorY: CELL / 2 },
  ]),
);

/** Text colour and paper of a style, as they are drawn for all symbols and names. */
export const symbolColors = ({ page, basemap }: ResolvedStyle): [ink: string, paper: string] => [
  String(page.text),
  String(basemap.label_halo),
];

export interface PlacedSymbol {
  at: [longitude: number, latitude: number, metres?: number];
  symbol: SymbolName;
  /** Pixels, with the empty edge around the symbol. */
  size: number;
}

export function symbolLayer(
  symbols: PlacedSymbol[],
  sheet: HTMLCanvasElement,
  { altitudeScale, beforeId }: Pick<AeroScene, 'altitudeScale' | 'beforeId'>,
): Layer {
  return new IconLayer<PlacedSymbol>({
    ...({ beforeId } as object),
    id: 'aero-symbols',
    data: symbols,
    iconAtlas: sheet as never,
    iconMapping: CELLS,
    getPosition: ({ at: [longitude, latitude, metres = 0] }) => [longitude, latitude, metres],
    modelMatrix: heightMatrix(altitudeScale),
    getIcon: ({ symbol }) => symbol,
    getSize: ({ size }) => size,
    billboard: true,
    extensions: SAME_SIZE,
    parameters: { depthCompare: 'always', depthWriteEnabled: false },
  });
}
