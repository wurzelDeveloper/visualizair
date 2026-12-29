import type { LineTable } from './lineTable.ts';
import type { Place, ProcedureTable } from './procedureTable.ts';
import { RASTER, toRaster } from './shapes.ts';

/**
 * In the lowest bits of a mark, below the colour of the line: here an edge begins, and it is dashed, has arrows, is dotted, or
 * has one arrow in its middle.
 */
export const WAY_EDGE = 1;
export const WAY_DASHED = 2;
export const WAY_ARROWS = 4;
export const WAY_DOTTED = 8;
export const WAY_MIDDLE_ARROW = 16;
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

/** The lines of a set, and what is known about them for each picture. */
export class LinePaths {
  /** Of the corners of all lines. */
  readonly raster: Int32Array;
  readonly heights: Float32Array;
  /** For each line the first one that is exactly the same. Procedures share many legs, above all near the runways. */
  readonly sameAs: Int32Array;
  private readonly lines: LineTable;
  private readonly distances: Float32Array;
  /** For the first and the last corner of a line: the corner of the line before or after it, or the corner itself. */
  private readonly before: Int32Array;
  private readonly after: Int32Array;

  constructor(lines: LineTable, { part }: ProcedureTable) {
    const { corners, firstCorner, length, procedure, leg, kinds } = lines;
    this.lines = lines;
    this.raster = toRaster(corners);
    this.heights = lines.cornerHeights();
    this.distances = new Float32Array(this.heights.length);
    this.sameAs = new Int32Array(length);
    this.before = new Int32Array(length);
    this.after = new Int32Array(length);
    const known = new Map<string, number>();
    let way = 0;
    let previous = -1;
    for (let line = 0; line < length; line++) {
      const [from, to] = [firstCorner[line]!, firstCorner[line + 1]!];
      const key = `${this.raster.subarray(2 * from, 2 * to).join()} ${this.heights.subarray(from, to).join()}`;
      this.sameAs[line] = known.get(key) ?? line;
      if (this.sameAs[line] === line) known.set(key, line);
      this.before[line] = from;
      this.after[line] = to - 1;
      // Both lie beside the published way, which goes on in the next line.
      if (kinds[line] === 'turn') {
        this.measure(from, to, way);
        continue;
      }
      if (kinds[line] === 'hold') {
        this.measure(from, to, 0);
        if (this.isSamePlace(from, to - 1)) [this.before[line], this.after[line]] = [to - 2, from + 1];
        continue;
      }
      const isSamePart =
        previous >= 0 && procedure[previous] === procedure[line] && part[leg[previous]!] === part[leg[line]!];
      if (!isSamePart) [way, previous] = [0, -1];
      way = this.measure(from, to, way);
      if (previous >= 0 && this.isSamePlace(firstCorner[previous + 1]! - 1, from)) {
        this.before[line] = firstCorner[previous + 1]! - 2;
        this.after[previous] = from + 1;
      }
      previous = line;
    }
  }

  /** `marks` gives the look of a line. Of several that are the same and look the same only one is drawn. */
  ways(chosen: readonly number[], markOf: (line: number) => number): Ways {
    const { raster, heights, distances, sameAs } = this;
    const { firstCorner } = this.lines;
    const seen = new Map<number, Set<number>>();
    const taken: number[] = [];
    const marks: number[] = [];
    for (const line of chosen) {
      const mark = markOf(line);
      let drawn = seen.get(mark);
      if (!drawn) seen.set(mark, (drawn = new Set()));
      if (drawn.has(sameAs[line]!)) continue;
      drawn.add(sameAs[line]!);
      const [from, to] = [firstCorner[line]!, firstCorner[line + 1]!];
      taken.push(this.before[line]!);
      marks.push(0);
      const outbound = mark & WAY_MIDDLE_ARROW ? this.outboundEdge(from, to) : -1;
      for (let corner = from; corner < to; corner++) {
        taken.push(corner);
        const look = corner === outbound ? mark : mark & ~WAY_MIDDLE_ARROW;
        marks.push(corner < to - 1 ? look | WAY_EDGE : 0);
      }
      taken.push(this.after[line]!);
      marks.push(0);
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

  /** The corners of a line, with their heights in metres. */
  placesOf(line: number): Place[] {
    const { corners, firstCorner } = this.lines;
    const from = firstCorner[line]!;
    return Array.from({ length: firstCorner[line + 1]! - from }, (_, i) => [
      ...([corners[2 * (from + i)]!, corners[2 * (from + i) + 1]!] as const),
      this.heights[from + i]!,
    ]);
  }

  /**
   * The corner where the way back of a holding pattern begins: the longest edge of its first half. The turns have only short
   * ones, and on the inbound track lies mostly the way that leads to the fix, with arrows of its own.
   */
  private outboundEdge(from: number, to: number): number {
    const { distances } = this;
    const lengthAt = (i: number): number => distances[i + 1]! - distances[i]!;
    const half = 0.5 * (distances[from]! + distances[to - 1]!);
    let longest = from;
    for (let i = from + 1; i < to - 1 && 0.5 * (distances[i]! + distances[i + 1]!) < half; i++)
      if (lengthAt(i) > lengthAt(longest)) longest = i;
    return longest;
  }

  /** Length of a line in units of the map at zoom 0. */
  lengthOf(line: number): number {
    const { firstCorner } = this.lines;
    return this.distances[firstCorner[line + 1]! - 1]! - this.distances[firstCorner[line]!]!;
  }

  /** The place after a part of the length of a line, from 0 to 1. */
  placeOn(line: number, share: number): Place {
    const { distances, heights } = this;
    const { corners, firstCorner } = this.lines;
    const last = firstCorner[line + 1]! - 1;
    const wanted = distances[firstCorner[line]!]! + share * this.lengthOf(line);
    let i = firstCorner[line]!;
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

  /** Paths come from calculations, and a line may begin some metres from where the last one ends. */
  private isSamePlace(a: number, b: number): boolean {
    const { raster } = this;
    const apart = Math.hypot(raster[2 * a]! - raster[2 * b]!, raster[2 * a + 1]! - raster[2 * b + 1]!);
    return apart < NEAR;
  }
}

/** Steps of the raster, about 50 m in the middle latitudes. */
const NEAR = 2000;
