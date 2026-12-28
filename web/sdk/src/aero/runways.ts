import type { Layer } from '@deck.gl/core';
import { LineLayer } from '@deck.gl/layers';
import type { ResolvedStyle } from '../types.ts';
import type { LabelBoard } from './board.ts';
import { Columns } from './columns.ts';
import { type Piece, rgb } from './labels.ts';
import type { AeroScene } from './parts.ts';
import type { Region } from './region.ts';

/** Before that they are shorter than the symbol of an airport. */
export const RUNWAYS_FROM = 9;
const NAMED_FROM = 12;
/** For those without a width in the list. */
const USUAL_WIDTH_M = 30;
/** The name stands on the ground in front of the strip. */
const NAME_AWAY_M = 160;
const METRES_PER_DEGREE = 111_320;

type Place = [longitude: number, latitude: number];

export interface Strip {
  from: Place;
  to: Place;
  width: number;
}

/** The bundled list of runways. It has a row for each direction. */
export class Runways {
  private readonly strips: Strip[] = [];
  private readonly names: { at: Place; text: string }[] = [];

  constructor(bytes: Uint8Array) {
    const columns = new Columns('Runways', bytes);
    const [airports, names, opposites] = ['airport', 'runway', 'opposite'].map((name) => columns.text(name));
    const thresholds = columns.places('longitude', 'latitude');
    const ends = columns.places('end_longitude', 'end_latitude');
    const [headings, widths] = [columns.numbers('heading'), columns.numbers('width_m')];
    const place = (places: Float64Array, row: number): Place => [places[2 * row]!, places[2 * row + 1]!];
    const byName = new Map<string, number[]>();
    for (let row = 0; row < columns.rows; row++) {
      const name = `${airports![row]} ${names![row]}`;
      const rows = byName.get(name);
      if (rows) rows.push(row);
      else byName.set(name, [row]);
    }
    for (let row = 0; row < columns.rows; row++) {
      const threshold = place(thresholds, row);
      const end = place(ends, row);
      // The threshold may be displaced, but where the other direction ends, there the strip begins. Some airports have a
      // grass and a hard runway of the same name.
      const other = (byName.get(`${airports![row]} ${opposites![row]}`) ?? [])
        .map((candidate) => ({ candidate, away: distance(threshold, place(ends, candidate)) }))
        .filter(({ away }) => away < distance(threshold, end) / 2)
        .sort((a, b) => a.away - b.away)[0]?.candidate;
      const start = other === undefined ? threshold : place(ends, other);
      this.names.push({ at: inFront(start, headings[row]!), text: names![row]! });
      if (other !== undefined && other < row) continue;
      this.strips.push({
        from: start,
        to: end,
        width: widths[row]! > 0 ? widths[row]! : USUAL_WIDTH_M,
      });
    }
  }

  choose(region: Region, board: LabelBoard, style: ResolvedStyle): { strips: Strip[]; pieces: Piece[] } {
    if (region.zoom < RUNWAYS_FROM) return { strips: [], pieces: [] };
    const color = rgb(String(style.page.text));
    const size = style.airspaces.label_size;
    const isFree = (at: Place): boolean => {
      const place = region.contains(...at) ? board.place(...at, 0) : null;
      return (
        place !== null &&
        board.take(place[0] - size, place[1] - size / 2, place[0] + size, place[1] + size / 2)
      );
    };
    const names = region.zoom < NAMED_FROM ? [] : this.names.filter(({ at }) => isFree(at));
    return {
      strips: this.strips.filter(({ from }) => region.contains(...from)),
      pieces: names.map(({ at, text }) => ({
        ...{ at: [...at, 0], text, offset: [0, 0], align: 'middle' },
        ...{ size, color },
      })),
    };
  }
}

function distance([x1, y1]: Place, [x2, y2]: Place): number {
  return Math.hypot((x2 - x1) * Math.cos((y1 * Math.PI) / 180), y2 - y1);
}

function inFront([longitude, latitude]: Place, heading: number): Place {
  const angle = (heading * Math.PI) / 180;
  const back = NAME_AWAY_M / METRES_PER_DEGREE;
  return [
    longitude - (back * Math.sin(angle)) / Math.cos((latitude * Math.PI) / 180),
    latitude - back * Math.cos(angle),
  ];
}

/** Strips in their true size, but never so narrow that they get lost. They lie below the tracks, as in the world. */
export function runwayLayers(strips: Strip[], { style, beforeId }: AeroScene): Layer[] {
  const line = (name: string, color: string, more: number) =>
    new LineLayer<Strip>({
      ...({ beforeId } as object),
      id: `runways${name}`,
      data: strips,
      getSourcePosition: ({ from }) => from,
      getTargetPosition: ({ to }) => to,
      getColor: rgb(color),
      getWidth: ({ width }) => width,
      widthUnits: 'meters',
      widthMinPixels: 2 + more,
      antialiasing: true,
      parameters: { depthCompare: 'always', depthWriteEnabled: false },
    });
  return [line('-edge', String(style.basemap.label_halo), 2.5), line('', String(style.page.text_muted), 0)];
}
