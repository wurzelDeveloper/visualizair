import { WebMercatorViewport } from '@deck.gl/core';
import type { Camera } from '../types.ts';
import { METRE, RASTER_STEP, WORLD } from './looks.ts';

/** A place on the screen, and how far lines are from it. This is calculated without the graphics card. */
export class Finger {
  private readonly x: number;
  private readonly y: number;
  private readonly halfWidth: number;
  private readonly halfHeight: number;
  private readonly matrix: readonly number[];
  private readonly middle: number;
  private readonly nearest: number;
  private readonly altitudeScale: number;

  constructor(
    camera: Camera,
    [width, height]: readonly [number, number],
    altitudeScale: number,
    x: number,
    y: number,
  ) {
    const viewport = new WebMercatorViewport({ ...camera, width, height });
    this.halfWidth = width / 2;
    this.halfHeight = height / 2;
    this.matrix = viewport.viewProjectionMatrix;
    this.middle = viewport.center[0]!;
    this.nearest = 0.01 * viewport.focalDistance;
    this.altitudeScale = altitudeScale;
    // From the middle of the picture, as the matrix gives it.
    this.x = x - this.halfWidth;
    this.y = this.halfHeight - y;
  }

  /**
   * Pixels to the line through the corners `from` to `to` (without that one), which must not go across the 180th meridian.
   * Infinity: it is not in the picture.
   */
  distance(raster: Int32Array, heights: Float32Array, from: number, to: number): number {
    const { matrix, altitudeScale, halfWidth, halfHeight, nearest } = this;
    // The copy of the world that is nearest to the middle.
    const turn = WORLD * Math.round((this.middle - raster[2 * from]! * RASTER_STEP) / WORLD);
    let least = Infinity;
    let [oldX, oldY, oldAway] = [0, 0, 0];
    for (let i = from; i < to; i++) {
      const x = raster[2 * i]! * RASTER_STEP + turn;
      const y = raster[2 * i + 1]! * RASTER_STEP;
      let z = 0;
      if (altitudeScale > 0)
        z = heights[i]! * altitudeScale * METRE * Math.cosh((y / WORLD - 0.5) * 2 * Math.PI);
      const away = matrix[3]! * x + matrix[7]! * y + matrix[11]! * z + matrix[15]!;
      const across = matrix[0]! * x + matrix[4]! * y + matrix[8]! * z + matrix[12]!;
      const along = matrix[1]! * x + matrix[5]! * y + matrix[9]! * z + matrix[13]!;
      if (i > from && (away >= nearest || oldAway >= nearest)) {
        // An edge that reaches behind the camera is drawn up to there, see `atCamera` in looks.ts.
        const [begin, end] = [
          oldAway < nearest ? (nearest - oldAway) / (away - oldAway) : 0,
          away < nearest ? (nearest - oldAway) / (away - oldAway) : 1,
        ];
        const pixels = (share: number, old: number, now: number, half: number, wanted: number): number =>
          ((old + share * (now - old)) / (oldAway + share * (away - oldAway))) * half - wanted;
        least = Math.min(
          least,
          distanceToZero(
            pixels(begin, oldX, across, halfWidth, this.x),
            pixels(begin, oldY, along, halfHeight, this.y),
            pixels(end, oldX, across, halfWidth, this.x),
            pixels(end, oldY, along, halfHeight, this.y),
          ),
        );
      }
      [oldX, oldY, oldAway] = [across, along, away];
    }
    return least;
  }
}

/** From (0, 0) to the edge between two places. */
function distanceToZero(ax: number, ay: number, bx: number, by: number): number {
  const [dx, dy] = [bx - ax, by - ay];
  const square = dx * dx + dy * dy;
  const share = square > 0 ? Math.min(1, Math.max(0, -(ax * dx + ay * dy) / square)) : 0;
  return Math.hypot(ax + share * dx, ay + share * dy);
}
