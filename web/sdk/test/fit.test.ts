import { describe, expect, it } from 'vitest';
import { onScreen } from '../src/aero/board.ts';
import { boxAround, cameraAround, type Insets, type Place } from '../src/fit.ts';
import type { Box } from '../src/state.ts';
import type { Camera } from '../src/types.ts';

const size = [1440, 760] as const;
const insets: Insets = { top: 0, right: 0, bottom: 60, left: 324 };

/** A departure that climbs away from a runway, `scale` times too high. */
const climb = (direction: number, scale: number): Place[] =>
  Array.from({ length: 20 }, (_, i) => {
    const angle = (direction * Math.PI) / 180;
    const way = 0.025 * i;
    return [10 + (way * Math.sin(angle)) / 0.6, 53.6 + way * Math.cos(angle), 180 * i * scale];
  });
const boxOf = (places: Place[]): Box => {
  const [x, y] = [places.map(([value]) => value), places.map(([, value]) => value)];
  return [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)];
};

describe('the camera around a procedure', () => {
  const views = [0, 50, 70].flatMap((pitch) => [0, 60, 200].map((bearing) => ({ pitch, bearing })));
  it.each(views)('shows all of it beside what covers the map: $pitch, $bearing', ({ pitch, bearing }) => {
    for (const direction of [0, 45, 90, 180, 270]) {
      const places = climb(direction, pitch === 0 ? 0 : 10);
      const camera = cameraAround(boxOf(places), places, { pitch, bearing }, size, insets);
      const project = onScreen(camera, size, 1);
      const seen = places.map((place) => project(...place));
      const xs = seen.map(([x]) => x);
      const ys = seen.map(([, y]) => y);
      expect(Math.min(...xs)).toBeGreaterThan(insets.left + 20);
      // A name stands to the right of its place.
      expect(Math.max(...xs)).toBeLessThan(size[0] - 100);
      expect(Math.min(...ys)).toBeGreaterThan(20);
      expect(Math.max(...ys)).toBeLessThan(size[1] - insets.bottom - 60);
      // And as large as possible, unless it comes towards the camera.
      const nearest = Math.min(...seen.map(([, , away]) => away));
      const share = Math.max(
        (Math.max(...xs) - Math.min(...xs)) / (size[0] - 324 - 145),
        (Math.max(...ys) - Math.min(...ys)) / (size[1] - 60 - 105),
      );
      if (nearest > 0.32) expect(share).toBeGreaterThan(0.9);
      expect(nearest).toBeGreaterThan(0.29);
      expect(camera).toMatchObject({ pitch, bearing });
    }
  });

  it.each(views)('keeps it out of a covered corner: $pitch, $bearing', ({ pitch, bearing }) => {
    const corner = { width: 282, height: 250 };
    for (const direction of [0, 45, 135, 180, 270]) {
      const places = climb(direction, pitch === 0 ? 0 : 10);
      const around = (covered: Insets) =>
        cameraAround(boxOf(places), places, { pitch, bearing }, size, covered);
      const inCorner = (camera: Camera) =>
        places.some((place) => {
          const [x, y] = onScreen(camera, size, 1)(...place);
          return x > size[0] - corner.width && y > size[1] - insets.bottom - corner.height;
        });
      const [usual, camera] = [around(insets), around({ ...insets, corner })];
      expect(inCorner(camera)).toBe(false);
      if (!inCorner(usual)) expect(camera.zoom).toBeCloseTo(usual.zoom);
      else expect(camera.zoom).toBeGreaterThan(usual.zoom - 1.2);
    }
  });

  it('leaves a part covered if it would become too small otherwise', () => {
    const places = climb(135, 0);
    const box = boxOf(places);
    const flat = { pitch: 0, bearing: 0 };
    const huge = { ...insets, corner: { width: 1000, height: 640 } };
    expect(cameraAround(box, places, flat, size, huge)).toEqual(
      cameraAround(box, places, flat, size, insets),
    );
  });

  it('is not nearer than that of an airport, and stays sane on a map without room', () => {
    const near: Place[] = [
      [10, 50, 0],
      [10.001, 50, 0],
    ];
    const flat = { pitch: 0, bearing: 0 };
    expect(cameraAround(boxOf(near), near, flat, size, insets).zoom).toBeLessThanOrEqual(12);
    const places = climb(0, 10);
    const small = cameraAround(boxOf(places), places, { pitch: 50, bearing: 0 }, [300, 60], insets);
    for (const value of Object.values(small)) expect(Number.isFinite(value)).toBe(true);
  });

  it('knows the shorter way across the 180th meridian', () => {
    const places: Place[] = [
      [179.5, -17, 0],
      [-179.5, -17.2, 0],
    ];
    const flat = { pitch: 0, bearing: 0 };
    const { longitude, zoom } = cameraAround([179.5, -17.2, -179.5, -17], places, flat, size, insets);
    expect(Math.abs(longitude)).toBeGreaterThan(178);
    expect(zoom).toBeGreaterThan(8);
  });
});

describe('the box around what the map shows', () => {
  it('has the places inside', () => {
    expect(
      boxAround([
        [9, 54],
        [11, 53.9],
        [8.5, 52],
        [10, 52.1],
      ]),
    ).toEqual([8.5, 52, 11, 54]);
  });
  it('goes across 180 degrees, with west above east', () => {
    expect(
      boxAround([
        [170, -20],
        [190, -10],
      ]),
    ).toEqual([170, -20, -170, -10]);
    expect(
      boxAround([
        [-200, 0],
        [-180, 1],
      ]),
    ).toEqual([160, 0, 180, 1]);
  });
  it('is the whole world if that is in sight', () => {
    expect(
      boxAround([
        [-250, -95],
        [250, 85],
      ]),
    ).toEqual([-180, -90, 180, 85]);
  });
  it('is nothing without ground', () => {
    expect(boxAround([])).toBeNull();
    expect(
      boxAround([
        [1, 2],
        [Number.NaN, 2],
      ]),
    ).toBeNull();
  });
});
