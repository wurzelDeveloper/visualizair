import type { FlightTable, StyleProblem } from '../types.ts';

/**
 * The problems worth showing for the open dataset. Python notes every column that the engine does not know, because it
 * may be a spelling mistake. If the dataset has the column, all is well.
 */
export function relevantProblems(problems: StyleProblem[], flights: FlightTable | null): StyleProblem[] {
  return problems.filter(({ column }) => !column || !flights?.columns.includes(column));
}
