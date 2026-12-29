import type { ProcedureTable } from './procedureTable.ts';
import type { ProcedureKind } from './types.ts';

export interface ProcedureChoice {
  /** null: all, here and below. */
  kinds: readonly ProcedureKind[] | null;
  airports: readonly string[] | null;
  /** "EDDF/25C". Limits only the airports that occur in it. */
  runways: readonly string[] | null;
}

/** By airport the runways that are chosen. An airport that is not in it is not limited. */
function byAirport(runways: ProcedureChoice['runways']): Map<string, Set<string>> {
  const chosen = new Map<string, Set<string>>();
  for (const entry of runways ?? []) {
    const [airport = '', runway = ''] = entry.split('/', 2);
    chosen.set(airport, (chosen.get(airport) ?? new Set()).add(runway));
  }
  return chosen;
}

/** One flag per procedure. What names no airport or no runway cannot be left out because of it. */
export function chosenProcedures(
  table: ProcedureTable,
  { kinds, airports, runways }: ProcedureChoice,
): Uint8Array {
  const limits = byAirport(runways);
  return Uint8Array.from({ length: table.length }, (_, i) => {
    const airport = table.airports[i]!;
    if (kinds && !kinds.includes(table.kinds[i]!)) return 0;
    if (airport === null) return 1;
    if (airports && !airports.includes(airport)) return 0;
    return isFor(table.runways[i]!, limits.get(airport)) ? 1 : 0;
  });
}

/** The legs of one procedure, without the parts for runways that are not chosen. */
export function chosenLegs(
  table: ProcedureTable,
  procedure: number,
  runways: ProcedureChoice['runways'] = null,
): number[] {
  const limit = runways && byAirport(runways).get(table.airports[procedure] ?? '');
  const legs: number[] = [];
  for (let leg = table.firstLeg[procedure]!; leg < table.firstLeg[procedure + 1]!; leg++)
    if (isFor(table.partRunways[leg]!, limit ?? undefined)) legs.push(leg);
  return legs;
}

const isFor = (runways: readonly string[], chosen: Set<string> | undefined): boolean =>
  !chosen || runways.length === 0 || runways.some((runway) => chosen.has(runway));
