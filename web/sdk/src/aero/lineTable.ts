import { Columns } from './columns.ts';

/**
 * `solid`: the published way. `corner`: published, but an estimated turn cuts it off. `turn`: that turn. `hold`: once around a
 * holding pattern, from its fix back to it, with a published inbound track and an estimated size.
 */
export type LineKind = 'solid' | 'corner' | 'turn' | 'hold';

/** The pieces of line that make up the procedures of one set, those of a leg in the direction of flight. */
export class LineTable {
  readonly length: number;
  readonly kinds: LineKind[];
  /** Number of the procedure. */
  readonly procedure: Float64Array;
  /** Number of the leg, as in `ProcedureTable`. Of a turn: the one before it. */
  readonly leg: Float64Array;
  /** Longitude and latitude of the corners of all lines. */
  readonly corners: Float64Array;
  /** First corner of each line, and the number of corners at the end. */
  readonly firstCorner: Int32Array;
  /** The leg after a turn, NaN for other lines. */
  private readonly nextLeg: Float64Array;
  private readonly heights: Float64Array;
  private readonly firstHeight: Int32Array;
  /** First line of each leg, and the number of lines at the end. */
  private readonly firstLine: Int32Array;

  /** `legs` is how many legs the set has. */
  constructor(set: string, bytes: Uint8Array, legs: number) {
    const columns = new Columns(`Lines of ${set}`, bytes);
    this.length = columns.rows;
    this.kinds = columns.text('kind') as LineKind[];
    this.procedure = columns.numbers('procedure');
    this.leg = columns.numbers('leg');
    this.nextLeg = columns.numbers('next_leg');
    this.firstCorner = columns.offsets('path');
    this.corners = columns.corners('path');
    this.firstHeight = columns.offsets('heights');
    this.heights = columns.items('heights');
    this.firstLine = new Int32Array(legs + 1);
    for (const leg of this.leg) this.firstLine[leg + 1]!++;
    for (let leg = 0; leg < legs; leg++) this.firstLine[leg + 1]! += this.firstLine[leg]!;
  }

  /** The lines of some legs. A turn leads from one leg into another, so it is there only with both of them. */
  ofLegs(legs: readonly number[]): number[] {
    const chosen = new Set(legs);
    const lines: number[] = [];
    for (const leg of legs)
      for (let line = this.firstLine[leg]!; line < this.firstLine[leg + 1]!; line++)
        if (this.kinds[line] !== 'turn' || chosen.has(this.nextLeg[line]!)) lines.push(line);
    return lines;
  }

  /** Metres at each corner of all lines, 0 where nothing is known: these are drawn on the ground. */
  cornerHeights(): Float32Array {
    const { firstCorner, firstHeight, heights } = this;
    const all = new Float32Array(firstCorner[this.length]!);
    for (let line = 0; line < this.length; line++) {
      const from = firstHeight[line]!;
      if (firstHeight[line + 1]! - from === firstCorner[line + 1]! - firstCorner[line]!)
        all.set(heights.subarray(from, firstHeight[line + 1]), firstCorner[line]);
    }
    return all.map(drawnHeight);
  }
}

/** Not known, or below sea level: on the ground. */
export const drawnHeight = (metres: number): number => (metres > 0 ? metres : 0);
