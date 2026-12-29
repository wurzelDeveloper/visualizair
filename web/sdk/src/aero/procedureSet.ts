import type { Layer } from '@deck.gl/core';
import { LineLayer } from '@deck.gl/layers';
import { packedColor } from '../style/color.ts';
import type { ResolvedStyle } from '../types.ts';
import { plain } from './airspaceSet.ts';
import type { Finger } from './finger.ts';
import { PROCEDURE_KINDS } from './kinds.ts';
import { heightMatrix, rgb } from './labels.ts';
import type { AeroScene } from './parts.ts';
import { chosenLegs, chosenProcedures, type ProcedureChoice } from './procedureChoice.ts';
import type { ProcedureTable } from './procedureTable.ts';
import type { ProcedureKind } from './types.ts';
import { WayLayer } from './wayLayer.ts';
import { COLOR_SHIFT, LegPaths, WAY_ARROWS, WAY_DASHED, type Ways } from './ways.ts';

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

/** The procedures of one set on the map. */
export class ProcedureSet {
  readonly table: ProcedureTable;
  readonly paths: LegPaths;
  /** 1 for each procedure that is on the map. */
  private isShown: Uint8Array;
  private choice: ProcedureChoice | null = null;
  /** Legs on the map in the order in which they are drawn. */
  private legs: number[] = [];
  private made: { style: ResolvedStyle; legs: number[]; ways: Ways } | null = null;
  private readonly chosen = new Map<
    ProcedureEmphasis,
    { style: ResolvedStyle; procedure: number; legs: number[]; ways: Ways }
  >();
  private readonly procedureOf: Int32Array;
  private searched: string[][] | null = null;
  private readonly id: string;

  constructor(table: ProcedureTable) {
    this.table = table;
    this.id = `procedures:${table.set}`;
    this.paths = new LegPaths(table);
    this.isShown = new Uint8Array(table.length);
    this.procedureOf = new Int32Array(table.firstLeg[table.length]!);
    for (let i = 0; i < table.length; i++) this.procedureOf.fill(i, table.firstLeg[i], table.firstLeg[i + 1]);
  }

  choose(choice: ProcedureChoice): void {
    if (choice === this.choice) return;
    this.choice = choice;
    // One for the chosen runway may have its line for another one only.
    this.isShown = chosenProcedures(this.table, choice).map((passes, i) =>
      passes && this.drawn(chosenLegs(this.table, i, choice.runways)).length > 0 ? 1 : 0,
    );
    this.legs = PROCEDURE_KINDS.flatMap((kind) => this.shown(kind)).flatMap((i) => this.drawnLegsOf(i));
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

  /** Those with a path. */
  drawnLegsOf(procedure: number): number[] {
    return this.drawn(this.legsOf(procedure));
  }

  /** The corners of its lines, with their heights in metres. */
  placesOf(procedure: number): [longitude: number, latitude: number, metres: number][] {
    const { corners, firstCorner } = this.table;
    const places: [number, number, number][] = [];
    for (const leg of this.drawnLegsOf(procedure))
      for (let i = firstCorner[leg]!; i < firstCorner[leg + 1]!; i++)
        places.push([corners[2 * i]!, corners[2 * i + 1]!, this.paths.heights[i]!]);
    return places;
  }

  private drawn(legs: number[]): number[] {
    return legs.filter((leg) => this.table.isDrawn(leg));
  }

  /** `isDimmed`: something else is selected. */
  layers(scene: AeroScene, isDimmed: boolean): Layer[] {
    const { style } = scene;
    if (this.legs.length === 0) return [];
    if (this.made?.style !== style || this.made.legs !== this.legs)
      this.made = { style, legs: this.legs, ways: this.waysOf(this.legs, style) };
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
      const legs = this.drawnLegsOf(procedure);
      this.chosen.set(emphasis, (chosen = { style, procedure, legs, ways: this.waysOf(legs, style) }));
    }
    if (chosen.legs.length === 0) return [];
    const line = new WayLayer({
      ...this.common(scene),
      id: `${this.id}-${emphasis}`,
      ways: chosen.ways,
      ...{ width: WIDER * style.procedures.line_width, arrowsFrom: ARROWS_FROM },
      ...{ casingWidth: 2, casingOpacity: 0.9 },
    });
    if (emphasis !== 'selected' || altitudeScale === 0) return [line];
    return [this.uprights(chosen.legs, procedure, scene), line];
  }

  /** From the fixes down to the ground, so that one sees where they are and how high. */
  private uprights(legs: number[], procedure: number, { style, altitudeScale, beforeId }: AeroScene): Layer {
    const places = legs.flatMap((leg) => [this.paths.placeOn(leg, 0), this.paths.placeOn(leg, 1)]);
    const color = rgb(procedureColor(style, this.table.kinds[procedure]!));
    return new LineLayer<[number, number, number]>({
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

  private waysOf(legs: readonly number[], style: ResolvedStyle): Ways {
    const marks = new Map(
      PROCEDURE_KINDS.map((kind) => [
        kind,
        ((packedColor(procedureColor(style, kind)) << COLOR_SHIFT) | MARKS[kind]) >>> 0,
      ]),
    );
    const { kinds } = this.table;
    return this.paths.ways(legs, (leg) => marks.get(kinds[this.procedureOf[leg]!]!) ?? marks.get('other')!);
  }

  /** Procedures with a line at most `reach` pixels away: of those in `selected`, and if `isShown`, of the others too. */
  near(
    finger: Finger,
    reach: number,
    selected: readonly number[],
    isShown: boolean,
  ): { procedure: number; distance: number }[] {
    const { paths, table } = this;
    const distances = new Map<number, number>();
    const found = new Map<number, number>();
    const legs = [...(isShown ? this.legs : []), ...selected.flatMap((i) => this.drawnLegsOf(i))];
    for (const leg of legs) {
      const same = paths.sameAs[leg]!;
      let distance = distances.get(same);
      if (distance === undefined) {
        const pieces = table
          .piecesOf(same)
          .map(([from, to]) => finger.distance(paths.raster, paths.heights, from, to));
        distances.set(same, (distance = Math.min(...pieces)));
      }
      const procedure = this.procedureOf[leg]!;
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
