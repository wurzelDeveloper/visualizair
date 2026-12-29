import type { ProcedureTable } from './procedureTable.ts';
import { RASTER, toRaster } from './shapes.ts';

/** In the lowest bits of a mark, below the colour of the line: here an edge begins, it is dashed, it has arrows. */
export const WAY_EDGE = 1;
export const WAY_DASHED = 2;
export const WAY_ARROWS = 4;
export const COLOR_SHIFT = 8;

/** Lines in space, ready for the graphics card. */
export interface Ways {
  /** On the raster of `shapes.ts`. Each piece with the corner before its first one, and the one after its last one. */
  corners: Int32Array;
  /** Metres, for each corner. */
  heights: Float32Array;
  /** Along the way from its beginning, in units of the map at zoom 0. Dashes and arrows follow it. */
  distances: Float32Array;
  /** Colour and `WAY_...` of the edge that begins at each corner. 0 where a piece ends. */
  marks: Uint32Array;
}

export const NO_WAYS: Ways = {
  ...{ corners: new Int32Array(), heights: new Float32Array() },
  ...{ distances: new Float32Array(), marks: new Uint32Array() },
};

/** The paths of all legs of a table, and what is known about them for each picture. */
export class LegPaths {
  /** Of all corners of the table. */
  readonly raster: Int32Array;
  readonly heights: Float32Array;
  /** For each leg the first one with exactly the same path. Procedures share many legs, above all near the runways. */
  readonly sameAs: Int32Array;
  private readonly table: ProcedureTable;
  private readonly distances: Float32Array;
  /** For the first and the last corner of a leg: the corner of the leg before or after it, or the corner itself. */
  private readonly before: Int32Array;
  private readonly after: Int32Array;

  constructor(table: ProcedureTable) {
    const { corners, firstCorner, part, firstLeg } = table;
    const legs = firstCorner.length - 1;
    this.table = table;
    this.raster = toRaster(corners);
    this.heights = table.cornerHeights();
    this.distances = new Float32Array(this.heights.length);
    this.sameAs = new Int32Array(legs);
    this.before = new Int32Array(legs);
    this.after = new Int32Array(legs);
    const begins = new Set(firstLeg);
    const known = new Map<string, number>();
    let way = 0;
    let previous = -1;
    for (let leg = 0; leg < legs; leg++) {
      if (begins.has(leg) || part[leg] !== part[leg - 1]) [way, previous] = [0, -1];
      const [from, to] = [firstCorner[leg]!, firstCorner[leg + 1]!];
      if (from === to) continue;
      way = this.measure(from, to, way);
      const isNext = previous >= 0 && this.isSamePlace(firstCorner[previous + 1]! - 1, from);
      this.before[leg] = isNext ? firstCorner[previous + 1]! - 2 : from;
      this.after[leg] = to - 1;
      if (isNext) this.after[previous] = from + 1;
      previous = leg;
      const key = `${this.raster.subarray(2 * from, 2 * to).join()} ${this.heights.subarray(from, to).join()}`;
      this.sameAs[leg] = known.get(key) ?? leg;
      if (this.sameAs[leg] === leg) known.set(key, leg);
    }
  }

  /** `marks` gives the look of a leg. Of several legs with the same path and look only one is drawn. */
  ways(legs: readonly number[], markOf: (leg: number) => number): Ways {
    const { table, raster, heights, distances, sameAs } = this;
    const seen = new Map<number, Set<number>>();
    const taken: number[] = [];
    const marks: number[] = [];
    for (const leg of legs) {
      const mark = markOf(leg);
      let drawn = seen.get(mark);
      if (!drawn) seen.set(mark, (drawn = new Set()));
      if (drawn.has(sameAs[leg]!)) continue;
      drawn.add(sameAs[leg]!);
      const [first, end] = [table.firstCorner[leg]!, table.firstCorner[leg + 1]!];
      for (const [from, to] of table.piecesOf(leg)) {
        taken.push(from === first ? this.before[leg]! : from);
        marks.push(0);
        for (let corner = from; corner < to; corner++) {
          taken.push(corner);
          marks.push(corner < to - 1 ? mark | WAY_EDGE : 0);
        }
        taken.push(to === end ? this.after[leg]! : to - 1);
        marks.push(0);
      }
    }
    if (taken.length === 0) return NO_WAYS;
    const corners = new Int32Array(2 * taken.length);
    taken.forEach((corner, i) => {
      corners[2 * i] = raster[2 * corner]!;
      corners[2 * i + 1] = raster[2 * corner + 1]!;
    });
    return {
      corners,
      heights: Float32Array.from(taken, (corner) => heights[corner]!),
      distances: Float32Array.from(taken, (corner) => distances[corner]!),
      marks: Uint32Array.from(marks),
    };
  }

  /** Length of a leg in units of the map at zoom 0. */
  lengthOf(leg: number): number {
    const { firstCorner } = this.table;
    return this.distances[firstCorner[leg + 1]! - 1]! - this.distances[firstCorner[leg]!]!;
  }

  /** The place after a part of the length of a leg, from 0 to 1. */
  placeOn(leg: number, share: number): [longitude: number, latitude: number, metres: number] {
    const { distances, heights } = this;
    const { corners, firstCorner } = this.table;
    const last = firstCorner[leg + 1]! - 1;
    const wanted = distances[firstCorner[leg]!]! + share * this.lengthOf(leg);
    let i = firstCorner[leg]!;
    while (i < last - 1 && distances[i + 1]! < wanted) i++;
    const step = distances[i + 1]! - distances[i]!;
    const part = step > 0 ? Math.min(1, (wanted - distances[i]!) / step) : 0;
    const between = (a: number, b: number): number => a + part * (b - a);
    return [
      between(corners[2 * i]!, corners[2 * i + 2]!),
      between(corners[2 * i + 1]!, corners[2 * i + 3]!),
      between(heights[i]!, heights[i + 1]!),
    ];
  }

  private measure(from: number, to: number, begin: number): number {
    const { raster, distances } = this;
    let way = begin;
    distances[from] = way;
    for (let i = from + 1; i < to; i++) {
      const across = raster[2 * i]! - raster[2 * i - 2]!;
      const step = Math.hypot(across, raster[2 * i + 1]! - raster[2 * i - 1]!);
      // From one side of the 180th meridian to the other: the two corners are the same place.
      if (Math.abs(across) < RASTER / 2) way += step / (RASTER / 512);
      distances[i] = way;
    }
    return way;
  }

  /** Paths come from calculations, and a leg may begin some metres from where the last one ends. */
  private isSamePlace(a: number, b: number): boolean {
    const { raster } = this;
    const apart = Math.hypot(raster[2 * a]! - raster[2 * b]!, raster[2 * a + 1]! - raster[2 * b + 1]!);
    return apart < NEAR;
  }
}

/** Steps of the raster, about 50 m in the middle latitudes. */
const NEAR = 2000;
