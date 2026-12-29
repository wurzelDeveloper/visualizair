import type { Layer } from '@deck.gl/core';
import { equal } from '../store.ts';
import type { ResolvedStyle } from '../types.ts';
import type { LabelBoard } from './board.ts';
import { Finger } from './finger.ts';
import { DEFAULT_PROCEDURE_KINDS } from './kinds.ts';
import type { Piece } from './labels.ts';
import type { LineKind } from './lineTable.ts';
import type { AeroScene } from './parts.ts';
import { chosenProcedures, type ProcedureChoice } from './procedureChoice.ts';
import { procedureNames, selectedLabels } from './procedureLabels.ts';
import type { ProcedureEmphasis, ProcedureSet } from './procedureSet.ts';
import type { Region } from './region.ts';
import type { PlacedSymbol } from './symbols.ts';
import type { AeroApi, AeroView, Procedure, ProcedureKind } from './types.ts';
import type { Camera } from '../types.ts';

/** Pixels from a line at which it is still meant. */
const REACH = 7;
/** So many have room for their names from farther away than those of a whole country. */
const FEW = 40;

export interface EmphasizedProcedure {
  emphasis: ProcedureEmphasis;
  set: ProcedureSet;
  procedure: number;
}

type AirportEntry = ReturnType<AeroApi['procedureAirports']>[number];

/** The procedures of all sets that are shown. `Aero` loads them and says which ones stand out. */
export class Procedures {
  /** In the order of the state. */
  shown: ProcedureSet[] = [];
  emphases: EmphasizedProcedure[] = [];
  private choice: ProcedureChoice | null = null;

  show(sets: ProcedureSet[], view: AeroView): void {
    const choice = choiceOf(view);
    if (!equal(choice, this.choice)) this.choice = choice;
    this.shown = sets;
    for (const set of sets) set.choose(this.choice!);
  }

  get count(): number {
    return this.shown.reduce((sum, set) => sum + set.shownCount, 0);
  }

  /** Whether there is such a line on the map. */
  draws(kind: LineKind): boolean {
    const { selected } = this;
    return [...new Set([...this.shown, ...(selected ? [selected.set] : [])])].some((set) =>
      set.draws(kind, set === selected?.set ? selected.procedure : null),
    );
  }

  // ---------------------------------------------------------------- questions of the page

  of(airport: string | null): Procedure[] {
    return this.shown
      .flatMap(({ table }) =>
        table.airports.flatMap((other, i) => (other === airport ? [table.procedure(i)] : [])),
      )
      .sort(byName);
  }

  airports(nameOf: (code: string) => string | null): AirportEntry[] {
    const kinds = this.choice?.kinds;
    const found = new Map<string | null, AirportEntry & { byRunway: Map<string, number> }>();
    for (const { table } of this.shown) {
      for (let i = 0; i < table.length; i++) {
        const code = table.airports[i]!;
        let entry = found.get(code);
        if (!entry) {
          const name = code === null ? null : nameOf(code);
          found.set(
            code,
            (entry = { code, name, procedures: 0, drawn: 0, runways: [], byRunway: new Map() }),
          );
        }
        const isCounted = !kinds || kinds.includes(table.kinds[i]!) ? 1 : 0;
        entry.procedures += isCounted;
        entry.drawn += isCounted & table.hasPath[i]!;
        for (const runway of table.runways[i]!)
          entry.byRunway.set(runway, (entry.byRunway.get(runway) ?? 0) + isCounted);
      }
    }
    return [...found.values()]
      .sort((a, b) => Number(a.code === null) - Number(b.code === null) || compareNames(a.code!, b.code!))
      .map(({ byRunway, ...entry }) => ({
        ...entry,
        runways: Array.from(byRunway, ([name, procedures]) => ({ name, procedures })).sort(byName),
      }));
  }

  counts(): Map<ProcedureKind, number> {
    const counts = new Map<ProcedureKind, number>();
    for (const { table } of this.shown) {
      const passes = chosenProcedures(table, { ...this.choice!, kinds: null });
      table.kinds.forEach((kind, i) => passes[i] && counts.set(kind, (counts.get(kind) ?? 0) + 1));
    }
    return counts;
  }

  find(text: string, limit: number): { procedures: Procedure[]; more: number } {
    const found = this.shown
      .flatMap((set) =>
        set.find(text).map((match) => ({ ...match, set, name: set.table.names[match.procedure]! })),
      )
      .sort((a, b) => a.quality - b.quality || byName(a, b));
    return {
      procedures: found.slice(0, limit).map(({ set, procedure }) => set.table.procedure(procedure)),
      more: Math.max(0, found.length - limit),
    };
  }

  at(x: number, y: number, camera: Camera, { size, altitudeScale }: AeroScene): Procedure[] {
    const sets = new Set([...this.shown, ...this.emphases.map(({ set }) => set)]);
    if (sets.size === 0) return [];
    const finger = new Finger(camera, size, altitudeScale, x, y);
    return [...sets]
      .flatMap((set) => {
        const chosen = this.emphases.filter((one) => one.set === set && one.emphasis === 'selected');
        const near = set.near(
          finger,
          REACH,
          chosen.map(({ procedure }) => procedure),
          this.shown.includes(set),
        );
        return near.map(({ procedure, distance }) => ({
          distance,
          procedure: set.table.procedure(procedure),
        }));
      })
      .sort((a, b) => Math.round(a.distance) - Math.round(b.distance) || byName(a.procedure, b.procedure))
      .map(({ procedure }) => procedure);
  }

  // ---------------------------------------------------------------- map

  private get selected(): EmphasizedProcedure | undefined {
    return this.emphases.find(({ emphasis }) => emphasis === 'selected');
  }

  /** One without a line cannot stand out, so the others stay as they are. */
  private get othersStepBack(): boolean {
    const { selected } = this;
    return selected !== undefined && selected.set.drawnLegsOf(selected.procedure).length > 0;
  }

  selectedLabels(room: { style: ResolvedStyle; region: Region; board: LabelBoard }): {
    symbols: PlacedSymbol[];
    pieces: Piece[];
  } {
    const { selected } = this;
    return selected ? selectedLabels(selected.set, selected.procedure, room) : { symbols: [], pieces: [] };
  }

  /** While one is selected, the others step back, and so do their names. */
  names(room: { style: ResolvedStyle; region: Region; board: LabelBoard }): Piece[] {
    if (this.othersStepBack) return [];
    const isFew = this.choice?.airports !== null || this.count <= FEW;
    return this.shown.flatMap((set) => procedureNames(set, room, isFew));
  }

  layers(scene: AeroScene): Layer[] {
    const isDimmed = this.othersStepBack;
    return [
      ...this.shown.flatMap((set) => set.layers(scene, isDimmed)),
      ...this.emphases.flatMap(({ set, procedure, emphasis }) => set.emphasized(procedure, emphasis, scene)),
    ];
  }
}

const choiceOf = ({ procedureKinds, procedureAirports, procedureRunways }: AeroView): ProcedureChoice => ({
  ...{ kinds: procedureKinds ?? DEFAULT_PROCEDURE_KINDS },
  ...{ airports: procedureAirports, runways: procedureRunways },
});

const { compare: compareNames } = new Intl.Collator('en', { numeric: true });
const byName = (a: { name: string }, b: { name: string }): number => compareNames(a.name, b.name);
