/** Pieces of time that belong to flights. */
export interface Stretches {
  /** Flight index. */
  flight: ArrayLike<number>;
  start: ArrayLike<number>;
  end: ArrayLike<number>;
}

/**
 * Average number of flights in the air per interval. An average instead of a maximum keeps the curve comparable
 * between a day in intervals of five minutes and a year in intervals of a day.
 */
export function density(
  { flight, start, end }: Stretches,
  /** 1 = counts, by flight index; null counts all. */
  visible: Uint8Array | null,
  from: number,
  interval: number,
  intervals: number,
): Float32Array {
  // Each stretch adds a step up and a step down; the running sum below turns the steps into levels.
  const steps = new Float64Array(intervals + 2);
  const scale = 1 / interval;
  for (let i = 0; i < flight.length; i++) {
    if (visible !== null && visible[flight[i]!] === 0) continue;
    const a = Math.max(0, (start[i]! - from) * scale);
    const b = Math.min(intervals, (end[i]! - from) * scale);
    if (!(b > a)) continue;
    const first = Math.floor(a);
    const last = Math.floor(b);
    // A step inside an interval fills only the part of it that follows.
    steps[first]! += first + 1 - a;
    steps[first + 1]! += a - first;
    steps[last]! -= last + 1 - b;
    steps[last + 1]! -= b - last;
  }
  const levels = new Float32Array(intervals);
  let level = 0;
  for (let i = 0; i < intervals; i++) {
    level += steps[i]!;
    // The sum of many fractions does not come back to exactly 0.
    levels[i] = level > 1e-6 ? level : 0;
  }
  return levels;
}
