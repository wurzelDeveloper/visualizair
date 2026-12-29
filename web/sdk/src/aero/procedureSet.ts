import type { Layer } from '@deck.gl/core';
import { LineLayer } from '@deck.gl/layers';
import type { Box } from '../state.ts';
import { lessSaturated, neighbour, packedColor } from '../style/color.ts';
import type { ResolvedStyle } from '../types.ts';
import { plain } from './airspaceSet.ts';
import type { Finger } from './finger.ts';
import { PROCEDURE_KINDS } from './kinds.ts';
import { heightMatrix, rgb } from './labels.ts';
import type { LineKind, LineTable } from './lineTable.ts';
import type { AeroScene } from './parts.ts';
import { chosenLegs, chosenProcedures, type ProcedureChoice } from './procedureChoice.ts';
import type { Place, ProcedureTable } from './procedureTable.ts';
import type { ProcedureKind } from './types.ts';
import { WayLayer } from './wayLayer.ts';
import {
  COLOR_SHIFT,
  LinePaths,
  WAY_ARROWS,
  WAY_DASHED,
  WAY_DOTTED,
  WAY_MIDDLE_ARROW,
  type Ways,
} from './ways.ts';

export type ProcedureEmphasis = 'selected' | 'highlighted';

/**
 * All others, while a procedure is selected: they go this far towards the background, and are a little transparent. With
 * transparency alone, many that lie on each other would be as bright as before.
 */
const PALE = 0.65;
const DIMMED = 0.6;
/** The one that is selected, as a part of the width of the others. Its arrows can be seen from farther away. */
const WIDER = 1.8;
const ARROWS_FROM = 7.5;

/** What is left of the saturation of a colour in the corners that an estimated turn cuts off. */
const CORNER_SATURATION = 0.7;

/** VFR routes are dashed as on charts. They and other lines may be flown in both directions, so they have no arrows. */
const MARKS: Record<ProcedureKind, number> = {
  sid: WAY_ARROWS,
  star: WAY_ARROWS,
  approach: WAY_ARROWS,
  vfr_route: WAY_DASHED,
  other: 0,
};

export const procedureColor = ({ procedures: { kinds } }: ResolvedStyle, kind: ProcedureKind): string =>
  kinds[kind] ?? kinds.other!;

/** Of its holding patterns: seen as belonging to it, but not as the way itself. */
export const holdColor = (style: ResolvedStyle, kind: ProcedureKind): string =>
  neighbour(procedureColor(style, kind), String(style.basemap.land));

const markOf = (color: string, look: number): number => ((packedColor(color) << COLOR_SHIFT) | look) >>> 0;

/** The procedures of one set on the map. */
export class ProcedureSet {
  readonly table: ProcedureTable;
  readonly lines: LineTable;
  readonly paths: LinePaths;
  /** 1 for each procedure that is on the map. */
  private isShown: Uint8Array;
  private choice: ProcedureChoice | null = null;
  /** Lines on the map in the order in which they are drawn. */
  private shownLines: number[] = [];
  private made: { style: ResolvedStyle; lines: number[]; ways: Ways } | null = null;
  private readonly chosen = new Map<
    ProcedureEmphasis,
    { style: ResolvedStyle; procedure: number; ways: Ways }
  >();
  private searched: string[][] | null = null;
  private readonly id: string;

  constructor(table: ProcedureTable, lines: LineTable) {
    this.table = table;
    this.lines = lines;
    this.id = `procedures:${table.set}`;
    this.paths = new LinePaths(lines, table);
    this.isShown = new Uint8Array(table.length);
  }

  choose(choice: ProcedureChoice): void {
    if (choice === this.choice) return;
    this.choice = choice;
    // One for the chosen runway may have its line for another one only.
    this.isShown = chosenProcedures(this.table, choice).map((passes, i) =>
      passes && this.drawn(chosenLegs(this.table, i, choice.runways)).length > 0 ? 1 : 0,
    );
    this.shownLines = PROCEDURE_KINDS.flatMap((kind) => this.shown(kind)).flatMap((i) => this.linesOf(i));
    this.chosen.clear();
  }

  /** Procedures of a kind that are on the map. */
  shown(kind: ProcedureKind): number[] {
    const { kinds } = this.table;
    const found: number[] = [];
    for (let i = 0; i < kinds.length; i++) if (this.isShown[i] && kinds[i] === kind) found.push(i);
    return found;
  }

  get shownCount(): number {
    return this.isShown.reduce((sum, shown) => sum + shown, 0);
  }

  /** Its legs for the chosen runways. All of them if there is none: then it was selected in a list. */
  legsOf(procedure: number): number[] {
    const legs = chosenLegs(this.table, procedure, this.choice?.runways);
    return this.drawn(legs).length > 0 ? legs : chosenLegs(this.table, procedure);
  }

  /** Those with a line. */
  drawnLegsOf(procedure: number): number[] {
    return this.drawn(this.legsOf(procedure));
  }

  /** What is drawn of it: its published way, its holds, its estimated turns, and the corners that they cut off. */
  linesOf(procedure: number): number[] {
    return this.lines.ofLegs(this.drawnLegsOf(procedure));
  }

  /** The way from its beginning to its end, without holds and without the corners that estimated turns cut off. */
  flownLinesOf(procedure: number): number[] {
    const { kinds } = this.lines;
    return this.linesOf(procedure).filter((line) => kinds[line] === 'solid' || kinds[line] === 'turn');
  }

  /** Whether there is such a line on the map, or of the selected procedure. */
  draws(kind: LineKind, selected: number | null): boolean {
    const isIt = (line: number): boolean => this.lines.kinds[line] === kind;
    return this.shownLines.some(isIt) || (selected !== null && this.linesOf(selected).some(isIt));
  }

  /** The corners of its published way and of its holds, with their heights in metres. */
  placesOf(procedure: number): Place[] {
    return [
      ...this.drawnLegsOf(procedure).flatMap((leg) => this.table.placesOf(leg)),
      ...this.linesOf(procedure).flatMap((line) =>
        this.lines.kinds[line] === 'hold' ? this.paths.placesOf(line) : [],
      ),
    ];
  }

  /** Around its whole way and its holds. */
  boxOf(procedure: number): Box | null {
    const { kinds, corners, firstCorner } = this.lines;
    const holds = this.lines
      .ofLegs(chosenLegs(this.table, procedure))
      .filter((line) => kinds[line] === 'hold')
      .map((line) => corners.subarray(2 * firstCorner[line]!, 2 * firstCorner[line + 1]!));
    return this.table.box(procedure, holds);
  }

  private drawn(legs: number[]): number[] {
    return legs.filter((leg) => this.table.isDrawn(leg) || this.lines.ofLegs([leg]).length > 0);
  }

  /** `isDimmed`: something else is selected. */
  layers(scene: AeroScene, isDimmed: boolean): Layer[] {
    const { style } = scene;
    const { shownLines: lines } = this;
    if (lines.length === 0) return [];
    if (this.made?.style !== style || this.made.lines !== lines)
      this.made = { style, lines, ways: this.waysOf(lines, style) };
    const { line_width: width, opacity } = style.procedures;
    return [
      new WayLayer({
        ...this.common(scene),
        id: `${this.id}-lines`,
        ways: this.made.ways,
        ...{ width, opacity: opacity * (isDimmed ? DIMMED : 1), pale: isDimmed ? PALE : 0 },
        ...{ casingWidth: 1.25, casingOpacity: 0.6 },
      }),
    ];
  }

  /** One procedure that stands out, also if the filter hides it. */
  emphasized(procedure: number, emphasis: ProcedureEmphasis, scene: AeroScene): Layer[] {
    const { style, altitudeScale } = scene;
    let chosen = this.chosen.get(emphasis);
    if (chosen?.procedure !== procedure || chosen.style !== style) {
      const ways = this.waysOf(this.linesOf(procedure), style);
      this.chosen.set(emphasis, (chosen = { style, procedure, ways }));
    }
    if (chosen.ways.marks.length === 0) return [];
    const line = new WayLayer({
      ...this.common(scene),
      id: `${this.id}-${emphasis}`,
      ways: chosen.ways,
      ...{ width: WIDER * style.procedures.line_width, arrowsFrom: ARROWS_FROM },
      ...{ casingWidth: 2, casingOpacity: 0.9 },
    });
    if (emphasis !== 'selected' || altitudeScale === 0) return [line];
    return [this.uprights(procedure, scene), line];
  }

  /** From the fixes down to the ground, so that one sees where they are and how high. */
  private uprights(procedure: number, { style, altitudeScale, beforeId }: AeroScene): Layer {
    const { lines, paths } = this;
    const places = this.drawnLegsOf(procedure).flatMap((leg) => {
      const hold = lines.ofLegs([leg]).find((line) => lines.kinds[line] === 'hold');
      // Its inbound track begins somewhere beside the way, and its line at the fix.
      if (hold !== undefined) return [paths.placesOf(hold)[0]!];
      const corners = this.table.placesOf(leg);
      return [corners[0]!, corners.at(-1)!];
    });
    const color = rgb(procedureColor(style, this.table.kinds[procedure]!));
    return new LineLayer<Place>({
      ...({ beforeId } as object),
      id: `${this.id}-uprights`,
      data: places.filter(([, , metres]) => metres > 0),
      getSourcePosition: ([longitude, latitude]) => [longitude, latitude, 0],
      getTargetPosition: (place) => place,
      getColor: [...color, 170],
      getWidth: 1.25,
      modelMatrix: heightMatrix(altitudeScale),
      parameters: { depthCompare: 'always', depthWriteEnabled: false },
    });
  }

  private common({ style, altitudeScale, beforeId }: AeroScene) {
    return {
      ...({ beforeId } as object),
      altitudeScale,
      casingColor: rgb(String(style.basemap.label_halo)),
    };
  }

  private waysOf(lines: readonly number[], style: ResolvedStyle): Ways {
    const marks = new Map(
      PROCEDURE_KINDS.map((kind) => {
        const color = procedureColor(style, kind);
        const corner = lessSaturated(color, CORNER_SATURATION);
        const way = markOf(color, MARKS[kind]);
        return [
          kind,
          {
            ...{ solid: way, turn: way, corner: markOf(corner, WAY_DOTTED) },
            hold: markOf(holdColor(style, kind), WAY_MIDDLE_ARROW),
          },
        ];
      }),
    );
    const { kinds, procedure } = this.lines;
    const isWay = (line: number): boolean => kinds[line] === 'solid' || kinds[line] === 'turn';
    // What one procedure cuts off, or where one waits, can be the way of another one, which has to be seen.
    const ordered = [
      ...lines.filter((line) => kinds[line] === 'corner'),
      ...lines.filter((line) => kinds[line] === 'hold'),
      ...lines.filter(isWay),
    ];
    return this.paths.ways(ordered, (line) => {
      const mark = marks.get(this.table.kinds[procedure[line]!]!) ?? marks.get('other')!;
      return mark[kinds[line]!];
    });
  }

  /** Procedures with a line at most `reach` pixels away: of those in `selected`, and if `isShown`, of the others too. */
  near(
    finger: Finger,
    reach: number,
    selected: readonly number[],
    isShown: boolean,
  ): { procedure: number; distance: number }[] {
    const { raster, heights, sameAs } = this.paths;
    const { firstCorner, procedure: procedureOf } = this.lines;
    const distances = new Map<number, number>();
    const found = new Map<number, number>();
    const lines = [...(isShown ? this.shownLines : []), ...selected.flatMap((i) => this.linesOf(i))];
    for (const line of lines) {
      const same = sameAs[line]!;
      let distance = distances.get(same);
      if (distance === undefined) {
        distance = finger.distance(raster, heights, firstCorner[same]!, firstCorner[same + 1]!);
        distances.set(same, distance);
      }
      const procedure = procedureOf[line]!;
      if (distance <= reach && distance < (found.get(procedure) ?? Infinity)) found.set(procedure, distance);
    }
    return Array.from(found, ([procedure, distance]) => ({ procedure, distance }));
  }

  /**
   * Procedures with all words in name, designator, airport or the names of the fixes. A lower `quality` fits better: first
   * those that are called so, then those whose name begins so, then those of the airport, then the rest.
   */
  find(text: string): { procedure: number; quality: number }[] {
    const { table } = this;
    const whole = plain(text);
    const words = text.split(/\s+/).map(plain).filter(Boolean);
    if (whole === '') return [];
    this.searched ??= table.names.map((name, i) => [
      ...[plain(name), plain(table.designators[i]), plain(table.airports[i])],
      ...new Set(table.fixNames(i).map(plain)),
    ]);
    return this.searched.flatMap((texts, procedure) => {
      const has = (part: string): boolean => texts.some((entry) => entry.includes(part));
      if (!has(whole) && !words.every(has)) return [];
      const [name = '', designator = '', airport] = texts;
      const isName = name === whole || designator === whole;
      const begins = name.startsWith(whole) || designator.startsWith(whole);
      return [{ procedure, quality: isName ? 0 : begins ? 1 : airport === whole ? 2 : 3 }];
    });
  }
}
