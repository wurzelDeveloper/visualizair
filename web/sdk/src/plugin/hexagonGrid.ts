/**
 * The hexagon grid of the engine (`visualizair/hexagons.py`) in the plane of the map: regular hexagons with a corner at
 * the top in Web Mercator, 2^level of them around the equator.
 *
 * All positions are whole numbers here: `x` in half widths of a hexagon east of the 180th meridian, `y` in half sides
 * north of the equator. Centres and corners are both on this raster, so hexagons side by side get exactly the same
 * corners, and the graphics card leaves no gap and draws no pixel twice.
 */

import type { Box } from '../state.ts';

/** The world is this wide in the coordinates that deck.gl calls "common"; y grows to the north. */
export const WORLD = 512;
/** From one row of centres to the next: a side and a half. */
const ROW = 3;

/** The corners around a centre, in the order in which two triangles after the other fill the hexagon. */
export const CORNERS = [
  [0, 2],
  [-1, 1],
  [1, 1],
  [-1, -1],
  [1, -1],
  [0, -2],
] as const;

/** Length of one step of the raster in common units. */
export function rasterStep(level: number): [x: number, y: number] {
  const width = WORLD / 2 ** level;
  return [width / 2, width / Math.sqrt(3) / 2];
}

const RADIANS = Math.PI / 180;

/** Longitude and latitude in common units. */
export function toCommon(longitude: number, latitude: number): [x: number, y: number] {
  return [
    ((longitude + 180) / 360) * WORLD,
    (0.5 + Math.log(Math.tan(Math.PI / 4 + (latitude * RADIANS) / 2)) / (2 * Math.PI)) * WORLD,
  ];
}

/** Centres on the raster from the numbers of the cells: level, row and column in one number, as `hex_cell` makes it. */
export function rasterCentres(cells: Float64Array, level: number): Int32Array {
  const centres = new Int32Array(2 * cells.length);
  for (let i = 0; i < cells.length; i++) {
    const cell = cells[i]!;
    const row = (Math.floor(cell / COLUMNS) % ROWS) - ROWS / 2;
    // A row without a cell is put where nobody sees it.
    centres[2 * i] = cell === cell ? turned(2 * (cell % COLUMNS) + row, level) : 0;
    centres[2 * i + 1] = cell === cell ? ROW * row : NOWHERE;
  }
  return centres;
}

const COLUMNS = 2 ** 20;
const ROWS = 2 ** 21;
/** Far outside the map, but still small enough for the numbers of the graphics card. */
const NOWHERE = -(2 ** 24);

/** The centre of the hexagon that contains a place, with x inside one turn around the world. */
export function centreAt(longitude: number, latitude: number, level: number): [x: number, y: number] {
  const [stepX, stepY] = rasterStep(level);
  const [commonX, commonY] = toCommon(longitude, latitude);
  const x = commonX / stepX;
  const y = (commonY - WORLD / 2) / stepY;
  // The centre is in the row above or below. Of the nearest one in each, the nearer one is it.
  const below = Math.floor(y / ROW);
  let best: [number, number] = [0, 0];
  let nearest = Infinity;
  for (const row of [below, below + 1]) {
    // In odd rows the centres are shifted by half a width.
    const shift = row & 1;
    const column = 2 * Math.round((x - shift) / 2) + shift;
    const distance = ((x - column) * stepX) ** 2 + ((y - ROW * row) * stepY) ** 2;
    if (distance < nearest) {
      nearest = distance;
      best = [column, ROW * row];
    }
  }
  return [turned(best[0], level), best[1]];
}

/** Longitudes and latitudes around the hexagon with this centre. */
export function hexagonBox(x: number, y: number, level: number): Box {
  const [stepX, stepY] = rasterStep(level);
  const longitude = (at: number) => ((at * stepX) / WORLD) * 360 - 180;
  const latitude = (at: number) =>
    (2 * Math.atan(Math.exp(((at * stepY) / WORLD) * 2 * Math.PI)) - Math.PI / 2) / RADIANS;
  return [longitude(x - 1), latitude(y - 2), longitude(x + 1), latitude(y + 2)];
}

/** Finds the row of a table by the place of its hexagon, without asking the graphics card. */
export class HexagonIndex {
  private readonly level: number;
  /** Places as one number each, sorted, and the row of each. */
  private readonly places: Float64Array;
  private readonly rows: Uint32Array;

  constructor(centres: Int32Array, level: number) {
    this.level = level;
    const length = centres.length / 2;
    const places = new Float64Array(length);
    for (let row = 0; row < length; row++) {
      places[row] = place(centres[2 * row]!, centres[2 * row + 1]!, level);
    }
    this.rows = Uint32Array.from(places.keys()).sort((a, b) => places[a]! - places[b]!);
    this.places = places.sort();
  }

  /** The row with this centre, or null. */
  rowAt(x: number, y: number): number | null {
    const wanted = place(x, y, this.level);
    let low = 0;
    let high = this.places.length;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (this.places[middle]! < wanted) low = middle + 1;
      else high = middle;
    }
    return this.places[low] === wanted ? this.rows[low]! : null;
  }
}

function place(x: number, y: number, level: number): number {
  return y * 2 ** (level + 1) + x;
}

/** The same place inside the first turn around the world. */
function turned(x: number, level: number): number {
  const turn = 2 ** (level + 1);
  return ((x % turn) + turn) % turn;
}
