import { describe, expect, it } from 'vitest';
import { outlineLevel } from '../../src/aero/airspaceSet.ts';
import { areasOf } from '../../src/aero/areas.ts';
import { EDGE, outlinesOf, RASTER, ROW_SHIFT, toRaster, UPRIGHT } from '../../src/aero/shapes.ts';
import { airspaces, type Ring, square, type VolumeRow } from './sets.ts';

const METRES_AROUND = 40_075_016.68;

describe('corners for the graphics card', () => {
  it('are within 4 cm of the corner in Web Mercator', () => {
    const places = [8.5706, 50.0333, -179.999999, -61.2, 0, 0, 180, 84];
    const raster = toRaster(Float64Array.from(places));
    for (let i = 0; i < places.length; i += 2) {
      const [longitude, latitude] = [places[i]!, places[i + 1]!];
      const north = Math.log(Math.tan(Math.PI / 4 + (latitude * Math.PI) / 360)) / (2 * Math.PI) + 0.5;
      const [x, y] = [(longitude + 180) / 360, north];
      expect(Math.abs(raster[i]! / RASTER - x) * METRES_AROUND).toBeLessThan(0.04);
      expect(Math.abs(raster[i + 1]! / RASTER - y) * METRES_AROUND).toBeLessThan(0.04);
    }
  });

  it('are the same for airspaces side by side', () => {
    const raster = toRaster(Float64Array.of(8.123456789, 50.987654321, 8.123456789, 50.987654321));
    expect(raster.slice(0, 2)).toEqual(raster.slice(2));
  });
});

const outlines = (rows: VolumeRow[], order = rows.map((_, row) => row)) => {
  const table = airspaces(rows);
  return outlinesOf(table, toRaster(table.corners), order);
};
const flagged = (marks: Uint32Array, flag: number): number =>
  marks.reduce((sum, mark) => sum + (mark & flag ? 1 : 0), 0);

describe('outlines', () => {
  it('have one edge for each corner of each ring', () => {
    const { corners, marks } = outlines([
      { uid: 'a', polygons: [[square(0, 0, 10), square(2, 2, 6)]] },
      { uid: 'b', polygons: [[square(20, 0)]] },
    ]);
    expect(flagged(marks, EDGE)).toBe(12);
    expect(corners).toHaveLength(2 * marks.length);
    // The edges of the first ring go round: the last one ends where the first one begins.
    const [first, last] = [2 * 1, 2 * 4];
    expect(corners.slice(last + 2, last + 4)).toEqual(corners.slice(first, first + 2));
  });

  it('name the volume, in the order in which they are drawn', () => {
    const rows = [
      { uid: 'a', polygons: [[square(0, 0)]] },
      { uid: 'b', polygons: [[square(1, 0)]] },
    ];
    const { marks } = outlines(rows, [1, 0]);
    expect([...marks].filter((mark) => mark & EDGE).map((mark) => mark >> ROW_SHIFT)).toEqual([
      1, 1, 1, 1, 0, 0, 0, 0,
    ]);
  });

  it('have upright edges at real corners and not along an arc', () => {
    const circle: Ring = Array.from({ length: 90 }, (_, i) => {
      const angle = (2 * Math.PI * i) / 90;
      return [Math.cos(angle), Math.sin(angle)];
    });
    const half: Ring = circle.filter(([, y]) => y >= 0);
    const count = (ring: Ring) => flagged(outlines([{ uid: 'a', polygons: [[ring]] }]).marks, UPRIGHT);
    expect(count(square(0, 0))).toBe(4);
    expect(count(circle)).toBe(4);
    expect(count(half)).toBe(2);
  });

  it('have no upright edge at each turn of a coast, only at the corners beside it', () => {
    const coast: Ring = Array.from({ length: 1000 }, (_, i) => [10 - i / 100, 5 + (i % 2) / 100]);
    const land: Ring = [[0, 0], [10, 0], ...coast];
    const { marks } = outlines([{ uid: 'a', polygons: [[land]] }]);
    expect(flagged(marks, UPRIGHT)).toBe(4);
  });

  it('do not draw the cut at the 180th meridian as a border', () => {
    const { marks } = outlines([{ uid: 'a', polygons: [[square(170, -40, 10)], [square(-180, -40, 10)]] }]);
    expect(flagged(marks, EDGE)).toBe(6);
  });
});

describe('outlines for a map from far away', () => {
  const thin = (rows: VolumeRow[], cell: number) => {
    const table = airspaces(rows);
    return outlinesOf(
      table,
      toRaster(table.corners),
      rows.map((_, row) => row),
      cell,
    );
  };
  /** Corners at which an edge begins, as texts, in any order. */
  const places = ({ corners, marks }: ReturnType<typeof thin>, row = 0): string[] =>
    [...marks.keys()]
      .filter((i) => marks[i]! & EDGE && marks[i]! >> ROW_SHIFT === row)
      .map((i) => `${corners[2 * i]} ${corners[2 * i + 1]}`)
      .toSorted();
  const DEGREE = RASTER / 360;
  /** A coast between two countries, from south to north. */
  const coast: Ring = Array.from({ length: 2001 }, (_, i) => [10.025 + Math.sin(i) / 200, i / 1000]);

  it('leave out corners that nobody could tell apart, but none with an upright edge', () => {
    const rows: VolumeRow[] = [{ uid: 'a', polygons: [[[[0, 2], [0, 0], ...coast]]] }];
    const [all, few] = [thin(rows, 0), thin(rows, DEGREE / 20)];
    expect(few.marks.length).toBeLessThan(all.marks.length / 10);
    expect(flagged(few.marks, UPRIGHT)).toBe(flagged(all.marks, UPRIGHT));
    expect([few.corners.length, few.distances.length]).toEqual([2 * few.marks.length, few.marks.length]);
    // It still goes round, and is as long as before.
    const last = few.marks.findLastIndex((mark) => (mark & EDGE) !== 0);
    expect(few.corners.slice(2 * last + 2, 2 * last + 4)).toEqual(few.corners.slice(2, 4));
    expect(few.distances[last + 1]).toBeCloseTo(all.distances[all.marks.length - 2]!, 3);
  });

  it('give neighbours the same common border, whichever way round they go', () => {
    const { length } = coast;
    const west: Ring = [[0, 2], [0, 0], ...coast];
    const east: Ring = [[20, 0], [20, 2], ...coast.toReversed()];
    const both = thin(
      [
        { uid: 'west', polygons: [[west]] },
        { uid: 'east', polygons: [[east]] },
      ],
      DEGREE / 20,
    );
    // Without both ends of the coast, which are a corner of the one and not of the other.
    const [south, north] = [0.05, 1.95].map((latitude) => toRaster(Float64Array.of(0, latitude))[1]!);
    const common = (row: number) =>
      places(both, row).filter((place) => {
        const [x, y] = place.split(' ').map(Number) as [number, number];
        return Math.abs(x / DEGREE - 190) < 1 && y > south! && y < north!;
      });
    expect(common(0).length).toBeGreaterThan(20);
    expect(common(0).length).toBeLessThan(length / 10);
    expect(common(1)).toEqual(common(0));
  });

  it('keep small airspaces and the first row whole, and the cut at the 180th meridian without a line', () => {
    const rows: VolumeRow[] = [
      { uid: 'a', polygons: [[square(170, -40, 10)], [square(-180, -40, 10)]] },
      { uid: 'dot', polygons: [[square(0, 0, 0.001)]] },
    ];
    const { marks } = thin(rows, DEGREE);
    expect(flagged(marks, EDGE)).toBe(6 + 4);
    expect(marks[marks.length - 1]).toBe(0);
  });

  it('depend on the zoom level in steps, and are finer where a tilted map is seen from near', () => {
    expect([0, 0.1, 2, 2.1, 7.9, 8, 12, 17].map((zoom) => outlineLevel({ zoom, altitudeScale: 0 }))).toEqual([
      0, 2, 2, 4, 8, 8, 12, 12,
    ]);
    expect(outlineLevel({ zoom: 8, altitudeScale: 5 })).toBe(10);
  });
});

describe('areas', () => {
  const areas = async (rows: VolumeRow[], signal = new AbortController().signal) => {
    const table = airspaces(rows);
    return areasOf(
      table,
      toRaster(table.corners),
      rows.map((_, row) => row),
      signal,
    );
  };

  it('fill each polygon and leave its holes open', async () => {
    const found = (await areas([
      { uid: 'a', polygons: [[square(0, 0, 10), square(2, 2, 6)], [square(20, 0, 1)]] },
    ]))!;
    let size = 0;
    const { corners, triangles } = found;
    for (let i = 0; i < triangles.length; i += 3) {
      const [a, b, c] = [0, 1, 2].map((k) => 2 * triangles[i + k]!) as [number, number, number];
      const width = (corners[b]! - corners[a]!) * (corners[c + 1]! - corners[a + 1]!);
      const height = (corners[c]! - corners[a]!) * (corners[b + 1]! - corners[a + 1]!);
      size += Math.abs(width - height) / 2;
    }
    // In degrees at the equator, where Web Mercator is nearly true.
    expect(size / (RASTER / 360) ** 2).toBeCloseTo(100 - 36 + 1, 0);
  });

  it('end when nobody needs them any more', async () => {
    const controller = new AbortController();
    controller.abort();
    expect(await areas([{ uid: 'a', polygons: [[square(0, 0)]] }], controller.signal)).toBeNull();
  });
});
