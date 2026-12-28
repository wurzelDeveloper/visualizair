import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
  centreAt,
  CORNERS,
  hexagonBox,
  HexagonIndex,
  rasterCentres,
  rasterStep,
  toCommon,
  WORLD,
} from '../../src/plugin/hexagonGrid.ts';

type Cell = [lon: number, lat: number, level: number, cell: number, centreLon: number, centreLat: number];
const { cells } = JSON.parse(readFileSync(new URL('hexagon_cells.json', import.meta.url), 'utf8')) as {
  cells: Cell[];
};

describe('the hexagon grid of the engine', () => {
  it('has the centre of each cell where the engine has it', () => {
    for (const [, , level, cell, longitude, latitude] of cells) {
      const [x, y] = rasterCentres(Float64Array.of(cell), level);
      const [stepX, stepY] = rasterStep(level);
      const [commonX, commonY] = toCommon(longitude, latitude);
      expect((x! * stepX) / WORLD).toBeCloseTo((commonX % WORLD) / WORLD, 9);
      // The engine moves centres beyond the end of the map back to it.
      if (Math.abs(latitude) < 85) expect((y! * stepY) / WORLD + 0.5).toBeCloseTo(commonY / WORLD, 9);
    }
  });

  it('puts every place into the same cell as hex_cell', () => {
    for (const [longitude, latitude, level, cell] of cells) {
      const centre = [...rasterCentres(Float64Array.of(cell), level)];
      expect(centreAt(longitude, latitude, level), `${longitude}, ${latitude}, level ${level}`).toEqual(
        centre,
      );
    }
  });

  it('gives neighbours exactly the same corners', () => {
    const corners = ([x, y]: readonly [number, number]) =>
      new Set(CORNERS.map(([dx, dy]) => `${x + dx} ${y + dy}`));
    const middle = corners([100, 300]);
    const around = [
      [98, 300],
      [102, 300],
      [99, 303],
      [101, 303],
      [99, 297],
      [101, 297],
    ] as const;
    for (const neighbour of around) {
      expect([...corners(neighbour)].filter((corner) => middle.has(corner))).toHaveLength(2);
    }
  });

  it('knows the box around a cell', () => {
    for (const [, , level, cell, longitude, latitude] of cells.filter(([, lat]) => Math.abs(lat) < 80)) {
      const [x, y] = rasterCentres(Float64Array.of(cell), level);
      const [west, south, east, north] = hexagonBox(x!, y!, level);
      const width = 360 / 2 ** level;
      expect(east - west).toBeCloseTo(width, 9);
      expect(Math.abs(((((west + east) / 2 - longitude) % 360) + 540) % 360) - 180).toBeCloseTo(0, 6);
      expect(south).toBeLessThan(latitude);
      expect(north).toBeGreaterThan(latitude);
      // Corner to corner a regular hexagon is this much higher than wide, and near the poles less in degrees.
      const middle = ((south + north) / 2) * (Math.PI / 180);
      expect((north - south) / (width * (2 / Math.sqrt(3)) * Math.cos(middle))).toBeCloseTo(1, 1);
    }
  });

  it('puts missing cells where nobody sees them', () => {
    const [x, y] = rasterCentres(Float64Array.of(NaN), 12);
    expect(x).toBe(0);
    expect(y).toBeLessThan(-1e6);
  });
});

describe('HexagonIndex', () => {
  it('finds the row of a place, and nothing beside the cells', () => {
    const level = 12;
    const own = cells.filter((cell) => cell[2] === level);
    const index = new HexagonIndex(
      rasterCentres(
        Float64Array.from(own, (cell) => cell[3]),
        level,
      ),
      level,
    );
    own.forEach(([longitude, latitude, , cell]) => {
      const row = index.rowAt(...centreAt(longitude, latitude, level));
      expect(own[row!]![3]).toBe(cell);
    });
    expect(index.rowAt(...centreAt(33.3, 33.3, level))).toBeNull();
    expect(new HexagonIndex(new Int32Array(), level).rowAt(0, 0)).toBeNull();
  });
});
