import { toCommon } from './hexagonGrid.ts';

/** Pixels that a letter and a line of a label take, roughly. */
const LETTER = 8;
const LINE = 18;
/** More cannot be read anyway. */
const MOST = 1500;

/**
 * The rows whose labels have room at a zoom level: the largest circles first, and no label where there is one already.
 * The boxes are laid out for the whole world, so moving the map changes nothing.
 */
export function chooseLabels(
  positions: Float64Array,
  radii: Float32Array | null,
  text: (row: number) => string,
  zoom: number,
): number[] {
  const scale = 2 ** zoom;
  const rows = Uint32Array.from({ length: positions.length / 2 }, (_, row) => row);
  if (radii) rows.sort((a, b) => radii[b]! - radii[a]! || a - b);
  const chosen: number[] = [];
  /** Boxes by the lines of the raster that they touch. */
  const taken = new Map<number, [left: number, right: number][]>();
  for (const row of rows) {
    if (chosen.length >= MOST) break;
    const [commonX, commonY] = toCommon(positions[2 * row]!, positions[2 * row + 1]!);
    const label = text(row);
    if (label === '' || !Number.isFinite(commonX + commonY)) continue;
    const half = (label.length * LETTER) / 2;
    const [left, right] = [commonX * scale - half, commonX * scale + half];
    const line = Math.floor((commonY * scale + (radii?.[row] ?? 0)) / LINE);
    const lines = [line, line + 1];
    const isFree = lines.every((at) => !taken.get(at)?.some(([from, to]) => from < right && to > left));
    if (!isFree) continue;
    chosen.push(row);
    for (const at of lines) {
      const boxes = taken.get(at);
      if (boxes) boxes.push([left, right]);
      else taken.set(at, [[left, right]]);
    }
  }
  return chosen;
}
