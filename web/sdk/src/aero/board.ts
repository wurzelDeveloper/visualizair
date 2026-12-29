import { WebMercatorViewport } from '@deck.gl/core';
import { toCommon } from '../plugin/hexagonGrid.ts';
import type { Camera } from '../types.ts';

/** Size of the squares in which places are looked up, in pixels. */
const SQUARE = 64;
/** What is this many times farther away than the middle of the map gets no name: there are too many airspaces. */
const FAR = 2.2;
const NEAR = 0.25;
/** Pixels around the screen where a label may begin. */
const EDGE = 100;

/** Pixels, y to the bottom; null if a place cannot be seen. */
export type Projection = (
  longitude: number,
  latitude: number,
  metres: number,
) => [x: number, y: number] | null;

/** The map of the whole world at one zoom level. */
export function flatMap(zoom: number): Projection {
  const scale = 2 ** zoom;
  return (longitude, latitude) => {
    const [x, y] = toCommon(longitude, latitude);
    return [x * scale, -y * scale];
  };
}

/**
 * Pixels, y to the bottom, wherever a place is, also beside the picture. `away` says how far it is from the camera, where 1
 * is the middle of the map. Below 0 it is behind the camera, and the pixels say nothing.
 */
export function onScreen(
  camera: Camera,
  [width, height]: readonly [number, number],
  altitudeScale: number,
): (longitude: number, latitude: number, metres: number) => [x: number, y: number, away: number] {
  const viewport = new WebMercatorViewport({ ...camera, width, height });
  const { viewProjectionMatrix: matrix, focalDistance } = viewport;
  return (longitude, latitude, metres) => {
    const nearest = longitude + 360 * Math.round((camera.longitude - longitude) / 360);
    const [x, y, z = 0] = viewport.projectPosition([nearest, latitude, metres * altitudeScale]);
    const onAxis = (axis: number): number =>
      matrix[axis]! * x + matrix[4 + axis]! * y + matrix[8 + axis]! * z + matrix[12 + axis]!;
    const away = onAxis(3);
    return [
      (0.5 + (0.5 * onAxis(0)) / away) * width,
      (0.5 - (0.5 * onAxis(1)) / away) * height,
      away / focalDistance,
    ];
  };
}

/** The screen, for a camera that looks at the map from the side. */
export function tiltedMap(
  camera: Camera,
  size: readonly [number, number],
  altitudeScale: number,
): Projection {
  const [width, height] = size;
  const project = onScreen(camera, size, altitudeScale);
  return (longitude, latitude, metres) => {
    const [right, down, away] = project(longitude, latitude, metres);
    if (away < NEAR || away > FAR) return null;
    if (right < -EDGE || down < -EDGE || right > width + EDGE || down > height + EDGE) return null;
    return [right, down];
  };
}

/** Where labels are, so that none covers another one. */
export class LabelBoard {
  readonly place: Projection;
  private readonly squares = new Map<number, number[][]>();

  constructor(projection: Projection) {
    this.place = projection;
  }

  /** Takes the room between two corners. False if a part of it is taken. */
  take(left: number, top: number, right: number, bottom: number): boolean {
    const touched: number[][][] = [];
    for (let column = Math.floor(left / SQUARE); column <= Math.floor(right / SQUARE); column++) {
      for (let row = Math.floor(top / SQUARE); row <= Math.floor(bottom / SQUARE); row++) {
        const key = column * 2 ** 26 + row;
        let boxes = this.squares.get(key);
        if (!boxes) this.squares.set(key, (boxes = []));
        if (boxes.some(([l, t, r, b]) => l! < right && r! > left && t! < bottom && b! > top)) return false;
        touched.push(boxes);
      }
    }
    for (const boxes of touched) boxes.push([left, top, right, bottom]);
    return true;
  }
}
