import earcut from 'earcut';
import type { AirspaceTable } from './airspaceTable.ts';

/** The areas of some volumes as triangles. */
export interface Areas {
  /** On the raster of `shapes.ts`. */
  corners: Int32Array;
  /** Row of the volume of each corner. */
  rows: Uint32Array;
  /** Three corners each. */
  triangles: Uint32Array;
}

/**
 * Cuts areas into triangles, a few milliseconds at a time, because one country can take a tenth of a second and the map
 * has to go on moving. The result is null after `signal`.
 */
export async function areasOf(
  table: AirspaceTable,
  raster: Int32Array,
  rows: ArrayLike<number>,
  signal: AbortSignal,
): Promise<Areas | null> {
  const { rowRings, ringStart, ringPolygon } = table;
  let count = 0;
  for (let i = 0; i < rows.length; i++)
    count += ringStart[rowRings[rows[i]! + 1]!]! - ringStart[rowRings[rows[i]!]!]!;
  const corners = new Int32Array(2 * count);
  const rowOf = new Uint32Array(count);
  const triangles: number[] = [];
  let at = 0;
  let begin = performance.now();
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i]!;
    for (let ring = rowRings[row]!, next = ring; ring < rowRings[row + 1]!; ring = next) {
      const from = ringStart[ring]!;
      const holes: number[] = [];
      for (next = ring + 1; next < rowRings[row + 1]! && ringPolygon[next] === ringPolygon[ring]; next++)
        holes.push(ringStart[next]! - from);
      const polygon = raster.subarray(2 * from, 2 * ringStart[next]!);
      corners.set(polygon, 2 * at);
      rowOf.fill(row, at, at + polygon.length / 2);
      for (const corner of earcut(polygon, holes)) triangles.push(at + corner);
      at += polygon.length / 2;
    }
    if (performance.now() - begin > SLICE_MS) {
      await new Promise((resolve) => setTimeout(resolve, 0));
      if (signal.aborted) return null;
      begin = performance.now();
    }
  }
  return signal.aborted ? null : { corners, rows: rowOf, triangles: Uint32Array.from(triangles) };
}

const SLICE_MS = 8;
