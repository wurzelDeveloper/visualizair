import type { Box } from '../state.ts';
import type { AirspaceTable } from './airspaceTable.ts';

/** Width and height of a box in degrees, also across the 180th meridian. */
export const extentOf = ([west, south, east, north]: Box): [across: number, along: number] => [
  east < west ? east - west + 360 : east - west,
  north - south,
];

/**
 * Around the boxes from number `from` to number `to`, each with west, south, east and north. West is larger than east if
 * they lie on both sides of the 180th meridian.
 */
export function boxAround(boxes: Float64Array, from: number, to: number): Box | null {
  let [west, south, east, north] = [Infinity, Infinity, -Infinity, -Infinity];
  let [westOfLine, eastOfLine] = [Infinity, -Infinity];
  for (let box = 4 * from; box < 4 * to; box += 4) {
    west = Math.min(west, boxes[box]!);
    south = Math.min(south, boxes[box + 1]!);
    east = Math.max(east, boxes[box + 2]!);
    north = Math.max(north, boxes[box + 3]!);
    if (boxes[box]! >= 0) westOfLine = Math.min(westOfLine, boxes[box]!);
    else eastOfLine = Math.max(eastOfLine, boxes[box + 2]!);
  }
  if (west > east) return null;
  const isCut = west === -180 && east === 180 && westOfLine < Infinity && eastOfLine > -Infinity;
  return isCut && westOfLine > eastOfLine
    ? [westOfLine, south, eastOfLine, north]
    : [west, south, east, north];
}

/** Finds the volumes at a place on the ground, without the graphics card. */
export class PlaceIndex {
  private readonly table: AirspaceTable;
  /** west, south, east, north of each ring */
  private readonly boxes: Float64Array;

  constructor(table: AirspaceTable) {
    const { ringStart, corners } = table;
    this.table = table;
    this.boxes = new Float64Array(4 * (ringStart.length - 1));
    for (let ring = 0; ring < ringStart.length - 1; ring++) {
      let [west, south, east, north] = [Infinity, Infinity, -Infinity, -Infinity];
      for (let i = 2 * ringStart[ring]!; i < 2 * ringStart[ring + 1]!; i += 2) {
        const [x, y] = [corners[i]!, corners[i + 1]!];
        if (x < west) west = x;
        if (x > east) east = x;
        if (y < south) south = y;
        if (y > north) north = y;
      }
      this.boxes.set([west, south, east, north], 4 * ring);
    }
  }

  /** The rows with a flag in `among` that contain the place. */
  at(longitude: number, latitude: number, among: Uint8Array): number[] {
    const { rows } = this.table;
    const found: number[] = [];
    for (let row = 0; row < rows; row++)
      if (among[row] && this.contains(row, longitude, latitude)) found.push(row);
    return found;
  }

  /**
   * An odd number of rings around the place: inside a polygon and not in one of its holes. The polygons of a volume do
   * not overlap, so they need not be told apart.
   */
  private contains(row: number, x: number, y: number): boolean {
    const { boxes } = this;
    const { rowRings, ringStart, corners } = this.table;
    let inside = false;
    for (let ring = rowRings[row]!; ring < rowRings[row + 1]!; ring++) {
      const box = 4 * ring;
      if (x < boxes[box]! || x > boxes[box + 2]! || y < boxes[box + 1]! || y > boxes[box + 3]!) continue;
      const end = 2 * ringStart[ring + 1]!;
      // Counts how many edges a ray to the east crosses.
      for (let i = 2 * ringStart[ring]!, j = end - 2; i < end; j = i, i += 2) {
        const yi = corners[i + 1]!;
        const yj = corners[j + 1]!;
        if (yi > y === yj > y) continue;
        const xi = corners[i]!;
        if (x < ((corners[j]! - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
      }
    }
    return inside;
  }

  /** Around some volumes, see `boxAround`. */
  box(from: number, to: number): Box | null {
    const { rowRings } = this.table;
    return boxAround(this.boxes, rowRings[from]!, rowRings[to]!);
  }
}
