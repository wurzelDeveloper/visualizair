import type { Box } from '../state.ts';
import { Columns } from './columns.ts';
import { drawnHeight } from './lineTable.ts';
import { boxAround } from './placeIndex.ts';
import type { LegRule, Procedure, ProcedureKind, ProcedureLeg, ProcedureRef } from './types.ts';

type Texts = (string | null)[];
type Part = Procedure['parts'][number];
export type Place = [longitude: number, latitude: number, metres: number];

/** Several codes stand in one text: "05/23". */
const codes = (text: string | null): string[] => (text ? text.split('/') : []);

/** The procedures of one set and their legs. The legs of a procedure follow each other, and so do those of a part. */
export class ProcedureTable {
  /** Id of the set. */
  readonly set: string;
  /** Number of procedures. */
  readonly length: number;
  readonly names: string[];
  readonly kinds: ProcedureKind[];
  readonly airports: Texts;
  readonly runways: string[][];
  /** 1 if there is something to draw. */
  readonly hasPath: Uint8Array;
  /** First leg of each procedure, and the number of legs at the end. */
  readonly firstLeg: Int32Array;

  /** Of each leg: the part it belongs to, counted in its procedure, and the runways that this part is for. */
  readonly part: Float64Array;
  readonly partRunways: string[][];
  /** The fix at the end of each leg, longitude and latitude. NaN if there is none. */
  readonly fixes: Float64Array;
  /** Whether one has to fly over the end of each leg. null: the source does not say. */
  readonly flyOver: (boolean | null)[];
  /** Height at the end of each leg in metres, for drawing. NaN: not known. */
  readonly endHeights: Float64Array;
  /** Longitude and latitude of the corners of all paths. */
  readonly corners: Float64Array;
  /** First corner of each leg, and the number of corners at the end. */
  readonly firstCorner: Int32Array;

  private readonly procedures: Columns;
  private readonly legs: Columns;
  /** Corner of its leg at which each piece begins. Only a path across the 180th meridian has several. */
  private readonly pieces: Int32Array;
  private readonly firstPiece: Int32Array;
  private readonly heights: Float64Array;
  private readonly firstHeight: Int32Array;
  private readonly byUid: Map<string, number>;

  constructor(set: string, procedureBytes: Uint8Array, legBytes: Uint8Array) {
    const procedures = new Columns(`Procedures of ${set}`, procedureBytes);
    const legs = new Columns(`Legs of ${set}`, legBytes);
    this.set = set;
    this.procedures = procedures;
    this.legs = legs;
    this.length = procedures.rows;
    this.names = procedures.text('name').map((name) => name ?? '');
    this.kinds = procedures.text('kind') as ProcedureKind[];
    this.airports = procedures.text('airport');
    this.runways = procedures.text('runways').map(codes);
    this.hasPath = procedures.truths('has_path');
    this.byUid = new Map(procedures.text('uid').map((uid, i) => [uid!, i]));

    this.firstLeg = new Int32Array(this.length + 1);
    for (const procedure of legs.numbers('procedure')) this.firstLeg[procedure + 1]!++;
    for (let i = 0; i < this.length; i++) this.firstLeg[i + 1]! += this.firstLeg[i]!;
    this.part = legs.numbers('part');
    this.partRunways = legs.text('part_runways').map(codes);
    this.fixes = legs.places('longitude', 'latitude');
    this.flyOver = legs.answers('fly_over');
    this.endHeights = legs.numbers('end_height_m');
    this.firstCorner = legs.offsets('path');
    this.corners = legs.corners('path');
    this.firstPiece = legs.offsets('path_starts');
    this.pieces = (legs.data('path_starts')?.children[0]?.values ?? new Int32Array()) as Int32Array;
    this.firstHeight = legs.offsets('heights');
    this.heights = legs.items('heights');
  }

  /** Whether this leg has a path. */
  isDrawn(leg: number): boolean {
    return this.firstCorner[leg + 1]! > this.firstCorner[leg]!;
  }

  /** Number of legs of all procedures. */
  get legCount(): number {
    return this.legs.rows;
  }

  /** The corners of the published path of a leg, with their heights in metres. */
  placesOf(leg: number): Place[] {
    const { corners, firstCorner, firstHeight, heights } = this;
    const [first, end] = [firstCorner[leg]!, firstCorner[leg + 1]!];
    const metres = heights.subarray(firstHeight[leg], firstHeight[leg + 1]);
    return Array.from({ length: end - first }, (_, i) => [
      corners[2 * (first + i)]!,
      corners[2 * (first + i) + 1]!,
      drawnHeight(metres[i] ?? 0),
    ]);
  }

  /** The corners of each piece of a leg, as numbers in `corners`: first one and the one after the last. */
  private piecesOf(leg: number): [from: number, to: number][] {
    const [from, to] = [this.firstCorner[leg]!, this.firstCorner[leg + 1]!];
    const starts = this.pieces.subarray(this.firstPiece[leg], this.firstPiece[leg + 1]);
    return Array.from(starts, (start, i) => [
      from + start,
      i + 1 < starts.length ? from + starts[i + 1]! : to,
    ]);
  }

  get designators(): Texts {
    return this.procedures.text('designator');
  }

  /** Names of all fixes of a procedure, some of them more than once. */
  fixNames(procedure: number): string[] {
    const [starts, ends] = [this.legTexts('start_fix'), this.legTexts('end_fix')];
    const names: (string | null)[] = [];
    for (let leg = this.firstLeg[procedure]!; leg < this.firstLeg[procedure + 1]!; leg++)
      names.push(starts[leg]!, ends[leg]!);
    return names.filter((name) => name !== null);
  }

  /** One text per leg. */
  legTexts(column: string): Texts {
    return this.legs.text(column);
  }

  /**
   * Around the path, or around the fixes if there is no path. `more` are other lines of it, each as longitude, latitude,
   * longitude, ...
   */
  box(procedure: number, more: readonly Float64Array[] = []): Box | null {
    const boxes: number[] = [];
    const add = (places: Float64Array, from: number, to: number): void => {
      const box = [Infinity, Infinity, -Infinity, -Infinity] as [number, number, number, number];
      for (let i = 2 * from; i < 2 * to; i += 2) {
        const [x, y] = [places[i]!, places[i + 1]!];
        if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
        box[0] = Math.min(box[0], x);
        box[1] = Math.min(box[1], y);
        box[2] = Math.max(box[2], x);
        box[3] = Math.max(box[3], y);
      }
      if (box[0] <= box[2]) boxes.push(...box);
    };
    const [first, end] = [this.firstLeg[procedure]!, this.firstLeg[procedure + 1]!];
    for (let leg = first; leg < end; leg++) {
      if (this.hasPath[procedure]) for (const [from, to] of this.piecesOf(leg)) add(this.corners, from, to);
      else add(this.fixes, leg, leg + 1);
    }
    for (const line of more) add(line, 0, line.length / 2);
    return boxAround(Float64Array.from(boxes), 0, boxes.length / 4);
  }

  /** The procedure that a reference means, or -1. In the next date of a source it may have another id. */
  indexOf({ uid, name }: Omit<ProcedureRef, 'set'>): number {
    const index = this.byUid.get(uid);
    if (index !== undefined) return index;
    const first = this.names.indexOf(name);
    return first === this.names.lastIndexOf(name) ? first : -1;
  }

  /** Without its parts, as in lists. */
  procedure(index: number): Procedure {
    const text = (name: string): string | null => this.procedures.text(name)[index] ?? null;
    const name = this.names[index]!;
    return {
      ref: { set: this.set, uid: text('uid')!, name },
      ...{ name, designator: text('designator'), kind: this.kinds[index]!, airport: this.airports[index]! },
      ...{ runways: this.runways[index]!, rnav: this.procedures.value('rnav', index) as boolean | null },
      ...{ description: text('description'), remarks: text('remarks'), incomplete: text('incomplete') },
      ...{ sourceType: text('source_type') ?? '', hasPath: this.hasPath[index] === 1, parts: [] },
    };
  }

  wholeProcedure(index: number): Procedure {
    const parts: Part[] = [];
    for (let leg = this.firstLeg[index]!; leg < this.firstLeg[index + 1]!; leg++) {
      if (leg === this.firstLeg[index] || this.part[leg] !== this.part[leg - 1])
        parts.push({
          name: this.legTexts('part_name')[leg]!,
          role: (this.legTexts('part_role')[leg] ?? 'common') as Part['role'],
          ...{ runways: this.partRunways[leg]!, legs: [] },
        });
      parts.at(-1)!.legs.push(this.leg(leg));
    }
    return { ...this.procedure(index), parts };
  }

  private leg(leg: number): ProcedureLeg {
    const text = (name: string): string | null => this.legTexts(name)[leg] ?? null;
    const number = (name: string): number | null => this.legs.value(name, leg) as number | null;
    const holdSpeed = text('hold_speed_text');
    return {
      ...{ type: text('type'), start: text('start_fix'), end: text('end_fix') },
      ...{ height: text('height_text'), heightRule: text('height_rule') as LegRule | null },
      ...{ speed: text('speed_text'), course: number('course'), length: number('length_m') },
      ...{
        turn: text('turn') as ProcedureLeg['turn'],
        flyOver: this.flyOver[leg]!,
        estimatedTurn: text('turn_speed_text'),
        estimatedHold:
          holdSpeed === null ? null : { speed: holdSpeed, isPublished: text('hold_speed_from') !== 'icao' },
      },
      ...{ remarks: text('remarks'), hasPath: this.isDrawn(leg) },
    };
  }
}
