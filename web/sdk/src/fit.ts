import { WebMercatorViewport } from '@deck.gl/core';
import { onScreen } from './aero/board.ts';
import { type Box, cameraFor, CLOSEST_FIT } from './state.ts';
import type { Camera } from './types.ts';

/** Pixels at the edges of the map that something covers. */
export interface Insets {
  top: number;
  right: number;
  bottom: number;
  left: number;
  /** At the lower right of what the others leave. */
  corner?: { width: number; height: number };
}

/** The height is that in which it is drawn, so already exaggerated. */
export type Place = readonly [longitude: number, latitude: number, metres: number];

/**
 * Pixels for the names beside the outermost places: "calculated 4000 ft" stands to the right of its place. Below, the
 * source of the data is written on the map.
 */
const NAMES: Insets = { top: 30, right: 115, bottom: 75, left: 30 };
/** Pixels between a place and what covers the corner. */
const CORNER_MARGIN = 10;
/** On a small map they get this part of it at most, on each side. */
const MOST = 0.15;
/** Zoom levels. */
const SMALLEST_STEP = 0.01;
/** Of the middle, at each zoom level. */
const CORRECTIONS = 8;
/** So many zoom levels a procedure may become smaller to leave the corner free. Otherwise a part of it stays covered. */
const MOST_FARTHER = 1.2;
/** No place comes nearer to the camera, or a climb towards it would be all around it. 1: as far as the middle of the map. */
const NEAR = 0.3;

/** On the screen: how far the middle of the places is from where it should be, and how much of the room they take. */
interface Fit {
  right: number;
  down: number;
  share: number;
}

/** The camera with this pitch and bearing for which all places are in the part of the map that is free. */
export function cameraAround(
  box: Box,
  places: readonly Place[],
  angles: Pick<Camera, 'pitch' | 'bearing'>,
  size: readonly [width: number, height: number],
  { corner, ...edges }: Insets,
): Camera {
  const camera = cameraBetween(box, places, angles, size, edges);
  if (!corner) return camera;
  const project = onScreen(camera, size, 1);
  const [left, top] = [
    size[0] - edges.right - corner.width - CORNER_MARGIN,
    size[1] - edges.bottom - corner.height - CORNER_MARGIN,
  ];
  const isCovered = places.some((place) => {
    const [x, y] = project(...place);
    return x > left && y > top;
  });
  if (!isCovered) return camera;
  const above = { ...edges, bottom: edges.bottom + corner.height };
  const [aside, over] = [
    cameraBetween(box, places, angles, size, { ...edges, right: edges.right + corner.width }),
    // The line with the source of the data is below the top of the corner.
    cameraBetween(box, places, angles, size, above, { ...NAMES, bottom: NAMES.top }),
  ];
  const better = aside.zoom > over.zoom ? aside : over;
  return better.zoom >= camera.zoom - MOST_FARTHER ? better : camera;
}

/**
 * The same without the corner. Seen from the side, high places are far above their place on the ground, and near ones are
 * larger, so the camera is found step by step.
 */
function cameraBetween(
  box: Box,
  places: readonly Place[],
  { pitch, bearing }: Pick<Camera, 'pitch' | 'bearing'>,
  size: readonly [width: number, height: number],
  insets: Omit<Insets, 'corner'>,
  names = NAMES,
): Camera {
  const [width, height] = size;
  const free = [width - insets.left - insets.right, height - insets.top - insets.bottom] as const;
  const left = insets.left + Math.min(names.left, MOST * free[0]);
  const top = insets.top + Math.min(names.top, MOST * free[1]);
  const across = Math.max(64, width - insets.right - Math.min(names.right, MOST * free[0]) - left);
  const along = Math.max(64, height - insets.bottom - Math.min(names.bottom, MOST * free[1]) - top);

  /** Null if a place is too near to the camera, or behind it. */
  const fitOf = (camera: Camera): Fit | null => {
    const project = onScreen(camera, size, 1);
    let [west, north, east, south] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const place of places) {
      const [x, y, away] = project(...place);
      if (away < NEAR) return null;
      west = Math.min(west, x);
      east = Math.max(east, x);
      north = Math.min(north, y);
      south = Math.max(south, y);
    }
    return {
      right: (west + east) / 2 - (left + across / 2),
      down: (north + south) / 2 - (top + along / 2),
      share: Math.max((east - west) / across, (south - north) / along),
    };
  };

  /** The camera at the same zoom level with the places in the middle, or null if they do not fit then. */
  const centred = (from: Camera): Camera | null => {
    let camera = from;
    for (let i = 0; i < CORRECTIONS; i++) {
      const now = fitOf(camera);
      if (!now) return null;
      if (Math.abs(now.right) < 1 && Math.abs(now.down) < 1) return now.share <= 1 ? camera : null;
      // How the picture answers to a small step aside and one back.
      const aside = fitOf(moved(camera, size, 1, 0));
      const back = fitOf(moved(camera, size, 0, 1));
      if (!aside || !back) return null;
      const [a, b] = [aside.right - now.right, back.right - now.right];
      const [c, d] = [aside.down - now.down, back.down - now.down];
      const whole = a * d - b * c;
      if (!(Math.abs(whole) > 1e-6)) return null;
      const right = (b * now.down - d * now.right) / whole;
      const down = (c * now.right - a * now.down) / whole;
      if (Math.hypot(right, down) > 3 * (width + height)) return null;
      camera = moved(camera, size, right, down);
    }
    return null;
  };

  const flat = { ...cameraFor(box, across, along), pitch, bearing };
  let best = centred({ ...flat, zoom: Math.max(0, flat.zoom - 5) });
  if (!best) return flat;
  // From far away nearer and nearer, in smaller steps where a step was too long.
  for (let step = 2; step > SMALLEST_STEP;) {
    const nearer = centred({ ...best, zoom: Math.min(best.zoom + step, CLOSEST_FIT) });
    if (nearer) best = nearer;
    if (!nearer || best.zoom === CLOSEST_FIT) step /= 2;
  }
  return best;
}

/** The camera after a step over the ground that moves the middle of the map by these pixels of the screen. */
function moved(
  camera: Camera,
  [width, height]: readonly [number, number],
  right: number,
  down: number,
): Camera {
  const viewport = new WebMercatorViewport({ ...camera, width, height });
  const scale = 2 ** camera.zoom;
  const [pitch, bearing] = [(camera.pitch * Math.PI) / 180, (camera.bearing * Math.PI) / 180];
  // The ground is seen from the side.
  const back = down / Math.cos(pitch) / scale;
  const aside = right / scale;
  const [x, y] = viewport.projectFlat([camera.longitude, camera.latitude]) as [number, number];
  const [longitude, latitude] = viewport.unprojectFlat([
    x + aside * Math.cos(bearing) - back * Math.sin(bearing),
    y - aside * Math.sin(bearing) - back * Math.cos(bearing),
  ]) as [number, number];
  return { ...camera, longitude, latitude };
}

/**
 * The box around places on the ground. Their longitudes count on beyond 180, as those of a map that was moved across it do.
 * Null if one of them is nowhere.
 */
export function boxAround(places: readonly (readonly [longitude: number, latitude: number])[]): Box | null {
  if (places.length === 0 || !places.flat().every(Number.isFinite)) return null;
  const [longitudes, latitudes] = [places.map(([value]) => value), places.map(([, value]) => value)];
  const [west, east] = [Math.min(...longitudes), Math.max(...longitudes)];
  const [south, north] = [Math.max(-90, Math.min(...latitudes)), Math.min(90, Math.max(...latitudes))];
  if (east - west >= 360) return [-180, south, 180, north];
  const turned = (value: number) => ((((value + 180) % 360) + 360) % 360) - 180;
  // The same meridian is 180 as an eastern side.
  return [turned(west), south, turned(east) === -180 ? 180 : turned(east), north];
}
