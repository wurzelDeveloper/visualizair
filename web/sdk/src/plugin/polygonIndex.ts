/** Finds the polygon at a place. The rings are flat lists: longitude, latitude, longitude, ... */
export class PolygonIndex {
  private readonly rings: number[][];
  /** west, south, east, north of each ring */
  private readonly boxes: Float64Array;

  constructor(rings: number[][]) {
    this.rings = rings;
    this.boxes = new Float64Array(4 * rings.length);
    rings.forEach((ring, row) => {
      const box = [Infinity, Infinity, -Infinity, -Infinity];
      for (let i = 0; i < ring.length; i += 2) {
        box[0] = Math.min(box[0]!, ring[i]!);
        box[1] = Math.min(box[1]!, ring[i + 1]!);
        box[2] = Math.max(box[2]!, ring[i]!);
        box[3] = Math.max(box[3]!, ring[i + 1]!);
      }
      this.boxes.set(box, 4 * row);
    });
  }

  /** The last one of several, because it is drawn on top. A ring may go on beyond 180 degrees. */
  rowAt(longitude: number, latitude: number): number | null {
    const { boxes, rings } = this;
    for (let row = rings.length - 1; row >= 0; row--) {
      if (latitude < boxes[4 * row + 1]! || latitude > boxes[4 * row + 3]!) continue;
      for (const x of [longitude, longitude + 360, longitude - 360]) {
        if (x < boxes[4 * row]! || x > boxes[4 * row + 2]!) continue;
        if (contains(rings[row]!, x, latitude)) return row;
      }
    }
    return null;
  }
}

/** Counts how many edges a ray to the east crosses. */
function contains(ring: number[], x: number, y: number): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 2; i < ring.length; j = i, i += 2) {
    const [xi, yi, xj, yj] = [ring[i]!, ring[i + 1]!, ring[j]!, ring[j + 1]!];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
