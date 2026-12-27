import type { FlightTable } from '@visualizair/sdk';
import { FT } from '../format';

/** Height of one step of the histogram, in feet. */
export const STEP_FT = 1000;

/** Aircraft cruise at whole thousands of feet, and stored in metres those can end up a hair below or above. */
const wholeFeet = (metres: number) => Math.round(metres / FT);

/** How many flights pass through each step of altitude, from their lowest and highest point. */
export function altitudeLevels(flights: FlightTable, visible: Uint8Array | null, steps: number): Uint32Array {
  const changes = new Int32Array(steps + 1);
  const lowest = flights.column('altitude_min_m') as Float32Array | null;
  const highest = flights.column('altitude_max_m') as Float32Array | null;
  const levels = new Uint32Array(steps);
  if (!lowest || !highest) return levels;
  const step = (metres: number) => Math.min(steps - 1, Math.max(0, Math.floor(wholeFeet(metres) / STEP_FT)));
  for (let i = 0; i < flights.length; i++) {
    if (visible !== null && visible[i] === 0) continue;
    // Also false for NaN: a flight without any altitude passes through none.
    if (!(highest[i]! >= lowest[i]!)) continue;
    changes[step(lowest[i]!)]!++;
    changes[step(highest[i]!) + 1]!--;
  }
  let sum = 0;
  for (let i = 0; i < steps; i++) levels[i] = sum += changes[i]!;
  return levels;
}

/** Share of the flights that must fit under the upper end of the slider. */
const SHARE = 0.999;

/**
 * Upper end of the slider. A balloon at 100,000 ft does not get to squeeze all others into the lower half: it is
 * counted in the last step, and is shown as long as there is no upper limit.
 */
export function topOf(flights: FlightTable): number {
  const highest = flights.column('altitude_max_m') as Float32Array | null;
  const known = Float32Array.from(highest ?? [])
    .filter((value) => value === value)
    .sort();
  const top = known[Math.ceil(known.length * SHARE) - 1] ?? 0;
  return Math.max(5, Math.ceil(wholeFeet(top) / STEP_FT)) * STEP_FT;
}
