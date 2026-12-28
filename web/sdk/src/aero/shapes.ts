import type { AirspaceTable } from './airspaceTable.ts';

/**
 * Corners as the graphics card gets them: on a raster of whole numbers over the map of the world in Web Mercator, x to
 * the east and y to the north. A step is at most 4 cm. The card takes the middle of the picture off without rounding, so
 * nothing shakes when zoomed in, and airspaces side by side share exactly the same corners.
 */
export const RASTER = 2 ** 30;

/** In the numbers below, beside the row of the volume: here an edge begins, and here is a corner that has an upright edge. */
export const EDGE = 1;
export const UPRIGHT = 2;
export const ROW_SHIFT = 2;

/** The outlines of some volumes, ready for the graphics card. */
export interface Outlines {
  /** Each ring with its last corner before the first one, and the first two after the last. */
  corners: Int32Array;
  /** Along the ring from its first corner, in units of the map at zoom 0. Dashes follow it. */
  distances: Float32Array;
  /** Row of the volume and what begins at this corner. 0 where a ring ends. */
  marks: Uint32Array;
}

/** A line that turns less than this is an arc, and has no upright edge at each of its corners. */
const SHARP = Math.cos((25 * Math.PI) / 180);
/**
 * A coast, a river or a border of a country turns sharply all the time, and upright edges at each turn would be a curtain in
 * front of everything. So a corner only counts if the two edges that meet in it are this share of the way around.
 */
const SHORT = 0.01;
/** Upright edges of a ring without such a corner, for example a circle. */
const ROUND_EDGES = 4;
/** Corners that the ring has twice. */
const REPEATED = 3;

export function toRaster(corners: Float64Array): Int32Array {
  const raster = new Int32Array(corners.length);
  const perDegree = RASTER / 360;
  const perRadian = RASTER / (4 * Math.PI);
  for (let i = 0; i < corners.length; i += 2) {
    raster[i] = Math.round((corners[i]! + 180) * perDegree);
    const sine = Math.sin((Math.max(-85.051129, Math.min(85.051129, corners[i + 1]!)) * Math.PI) / 180);
    raster[i + 1] = Math.round(RASTER / 2 + Math.log((1 + sine) / (1 - sine)) * perRadian);
  }
  return raster;
}

/**
 * `rows` in the order in which they shall be drawn. `raster` are the corners of the whole table. With `cell`, a size in steps
 * of the raster that is less than a pixel, corners are left out that nobody could see.
 */
export function outlinesOf(
  table: AirspaceTable,
  raster: Int32Array,
  rows: ArrayLike<number>,
  cell = 0,
): Outlines {
  const { rowRings, ringStart } = table;
  let size = 0;
  for (let i = 0; i < rows.length; i++) {
    const [from, to] = [rowRings[rows[i]!]!, rowRings[rows[i]! + 1]!];
    size += ringStart[to]! - ringStart[from]! + REPEATED * (to - from);
  }
  const corners = new Int32Array(2 * size);
  const distances = new Float32Array(size);
  const marks = new Uint32Array(size);
  let at = 0;
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i]!;
    for (let ring = rowRings[row]!; ring < rowRings[row + 1]!; ring++) {
      const [from, to] = [ringStart[ring]!, ringStart[ring + 1]!];
      const count = to - from;
      corners.set(raster.subarray(2 * to - 2, 2 * to), 2 * at);
      corners.set(raster.subarray(2 * from, 2 * to), 2 * at + 2);
      corners.set(raster.subarray(2 * from, 2 * from + 4), 2 * (at + 1 + count));
      markRing(corners, distances, marks, at, count, row);
      at += (cell > 0 ? thinRing({ corners, distances, marks }, at, count, cell) : count) + REPEATED;
    }
  }
  if (at === size) return { corners, distances, marks };
  return { corners: corners.slice(0, 2 * at), distances: distances.slice(0, at), marks: marks.slice(0, at) };
}

/** The ring lies from `at` on, and its first corner is at `at + 1`. */
function markRing(
  corners: Int32Array,
  distances: Float32Array,
  marks: Uint32Array,
  at: number,
  count: number,
  row: number,
): void {
  const mark = row << ROW_SHIFT;
  let around = 0;
  for (let i = 2 * at + 2; i < 2 * (at + 1 + count); i += 2)
    around += Math.hypot(corners[i + 2]! - corners[i]!, corners[i + 3]! - corners[i + 1]!);
  let way = 0;
  let uprights = 0;
  let backX = corners[2 * at + 2]! - corners[2 * at]!;
  let backY = corners[2 * at + 3]! - corners[2 * at + 1]!;
  let back = Math.sqrt(backX * backX + backY * backY);
  for (let i = at + 1; i <= at + count; i++) {
    const x = corners[2 * i]!;
    const aheadX = corners[2 * i + 2]! - x;
    const aheadY = corners[2 * i + 3]! - corners[2 * i + 1]!;
    const ahead = Math.sqrt(aheadX * aheadX + aheadY * aheadY);
    distances[i] = way / (RASTER / 512);
    way += ahead;
    marks[i] = mark;
    // An airspace across the 180th meridian was cut there. The cut is not one of its borders.
    const isCut = aheadX === 0 && (x === 0 || x === RASTER);
    if (!isCut) marks[i]! |= EDGE;
    if (back + ahead > SHORT * around && backX * aheadX + backY * aheadY < SHARP * back * ahead) {
      marks[i]! |= UPRIGHT;
      uprights++;
    }
    backX = aheadX;
    backY = aheadY;
    back = ahead;
  }
  distances[at + count + 1] = way / (RASTER / 512);
  if (uprights > 0) return;
  for (let i = 0; i < ROUND_EDGES; i++) marks[at + 1 + Math.floor((i * count) / ROUND_EDGES)]! |= UPRIGHT;
}

/**
 * Leaves one of several corners that follow each other in the same cell, and gives the number of those that are left. Which
 * one depends only on the corners and not on where the ring begins or which way round it goes, so the common border of two
 * neighbours stays one line.
 */
function thinRing({ corners, distances, marks }: Outlines, at: number, count: number, cell: number): number {
  const [from, to] = [at + 1, at + 1 + count];
  const kept: number[] = [];
  for (let i = from; i < to;) {
    let best = i;
    let next = i + 1;
    for (; next < to && isSameCell(corners, i, next, cell); next++)
      if (comesFirst(corners, next, best)) best = next;
    for (let k = i; k < next; k++) if (k === best || isNeeded(corners, marks, k)) kept.push(k);
    i = next;
  }
  // What is smaller than a pixel stays as it is.
  if (kept.length < 3 || kept.length === count) return count;
  const end = distances[to]!;
  const move = (index: number, place: number): void => {
    corners[2 * place] = corners[2 * index]!;
    corners[2 * place + 1] = corners[2 * index + 1]!;
  };
  // Each one moves towards the beginning, so none is overwritten before it was read.
  kept.forEach((index, i) => {
    move(index, from + i);
    distances[from + i] = distances[index]!;
    marks[from + i] = marks[index]!;
  });
  const after = from + kept.length;
  move(after - 1, at);
  move(from, after);
  move(from + 1, after + 1);
  distances[after] = end;
  marks.fill(0, after, to);
  return kept.length;
}

const isSameCell = (corners: Int32Array, a: number, b: number, cell: number): boolean =>
  Math.floor(corners[2 * a]! / cell) === Math.floor(corners[2 * b]! / cell) &&
  Math.floor(corners[2 * a + 1]! / cell) === Math.floor(corners[2 * b + 1]! / cell);

const comesFirst = (corners: Int32Array, a: number, b: number): boolean =>
  corners[2 * a]! < corners[2 * b]! ||
  (corners[2 * a] === corners[2 * b] && corners[2 * a + 1]! < corners[2 * b + 1]!);

/** Corners with an upright edge, and those of the cut at 180 degrees, whose line is not drawn. */
const isNeeded = (corners: Int32Array, marks: Uint32Array, i: number): boolean =>
  (marks[i]! & UPRIGHT) !== 0 || corners[2 * i] === 0 || corners[2 * i] === RASTER;
