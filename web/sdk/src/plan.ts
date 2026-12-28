import { isInPeriods } from './recurring.ts';
import type { ChunkInfo, Level } from './types.ts';

/**
 * The loading plan: which chunk belongs on the graphics card at which level.
 *
 * It is simple on purpose: everything coarse (30 s), and one finer level in one connected stretch around the time
 * window. Points outside the window are not drawn, so detail there only prepares the next move of the window.
 *
 * 1. The window gets the finest level at which all of it fits. A mix of levels within the window would look like a
 *    difference in the traffic.
 * 2. The rest of the period stays loaded at 30 s, so that moving the window always shows something at once. If that
 *    would take more than half of the budget, the chunks far from the window are left out.
 * 3. What is left of the budget goes to the neighbours of the window, at the level of the window, and then to detail
 *    that is there already.
 */
export interface PlanInput {
  /** In order of time. */
  chunks: readonly ChunkInfo[];
  window: readonly [number, number];
  /** The spans that count, as start, end, start, end, ...; without them all. */
  periods?: Float64Array | null;
  /** The moment of interest in the window: the cursor, or else the start. */
  focus: number;
  budget: number;
  /** What the previous plan wanted. It is kept rather than exchanged for something about as good. */
  previous: Plan | null;
  /** What is on the map now. */
  loaded: ReadonlyMap<string, Level>;
}

export interface Plan {
  /** Level by chunk key, the most important chunk first. A chunk that is not in here is not loaded. */
  levels: ReadonlyMap<string, Level>;
  /** The level that the window aims at. */
  detail: Level;
  /** So many of the first entries in `levels` overlap the window. */
  inWindow: number;
  /** True if the window lacks a part, or detail, because of the budget. */
  limited: boolean;
}

/** How much nearer to the window a new chunk must be to replace one that is there. */
const KEEP = 1.25;
/** Playback runs forwards, so a chunk behind the window is worth as much as one this many times as far ahead. */
const BEHIND = 2;

export function planLoading({ chunks, window, periods, focus, budget, previous, loaded }: PlanInput): Plan {
  const inside: ChunkInfo[] = [];
  const outside: ChunkInfo[] = [];
  for (const chunk of chunks) {
    if (chunk.points.raw === 0) continue;
    const from = Math.max(chunk.start, window[0]);
    const to = Math.min(chunk.end, window[1]);
    (from <= to && isInPeriods(periods, from, to) ? inside : outside).push(chunk);
  }
  inside.sort((a, b) => Math.abs(a.start - focus) - Math.abs(b.start - focus));

  /** The chunks outside the window by distance, with an advantage for those that `isKept` names. */
  const nearest = (isKept: (chunk: ChunkInfo) => boolean): ChunkInfo[] => {
    const rank = new Map<ChunkInfo, number>();
    for (const chunk of outside) {
      const ahead = chunk.start - window[1];
      // Zero for a chunk within the window whose time is left out.
      const distance = ahead > 0 ? ahead : BEHIND * Math.max(0, window[0] - chunk.end);
      rank.set(chunk, isKept(chunk) ? distance : distance * KEEP);
    }
    return outside.toSorted((a, b) => rank.get(a)! - rank.get(b)!);
  };

  const others = cost(outside, '30s');
  const windowCoarse = cost(inside, '30s');
  const forWindow = Math.max(budget - Math.min(others, budget / 2), Math.min(windowCoarse, budget));
  let detail: Level = '30s';
  for (const level of ['raw', '5s'] as const) {
    // One more chunk that begins to overlap must not exchange everything, so a level that was chosen stays while at
    // least half of the window has it. Without this, playback would switch back and forth.
    const needed = previous?.detail === level ? cost(inside, level) / 2 : cost(inside, level);
    if (needed <= forWindow) {
      detail = level;
      break;
    }
  }

  const levels = new Map<string, Level>();
  let used = 0;
  const load = (chunk: ChunkInfo, level: Level, limit: number): boolean => {
    const before = levels.get(chunk.key);
    const extra = chunk.points[level] - (before ? chunk.points[before] : 0);
    if (before && extra <= 0) return true;
    // One chunk is always shown, even if it alone is above the budget: a map without any track helps nobody.
    if (used + extra > limit && levels.size > 0) return false;
    levels.set(chunk.key, level);
    used += extra;
    return true;
  };
  const has = (chunk: ChunkInfo, level: Level): boolean => {
    const there = levels.get(chunk.key);
    return there !== undefined && chunk.points[there] >= chunk.points[level];
  };

  // `every` ends at the first chunk that does not fit, so each level covers one stretch without holes.
  const windowLoaded = inside.every((chunk) => load(chunk, '30s', budget));
  inside.every((chunk) => has(chunk, '30s') && load(chunk, detail, forWindow));
  const inWindow = levels.size;
  if (windowLoaded) {
    const byDistance = nearest((chunk) => previous?.levels.has(chunk.key) ?? false);
    byDistance.every((chunk) => load(chunk, '30s', budget));
    if (inside.every((chunk) => has(chunk, detail))) {
      const wasFine = (chunk: ChunkInfo): boolean => previous?.levels.get(chunk.key) === detail;
      nearest(wasFine).every((chunk) => has(chunk, '30s') && load(chunk, detail, budget));
    }
    for (const chunk of byDistance) {
      const level = loaded.get(chunk.key);
      if (level && has(chunk, '30s')) load(chunk, level, budget);
    }
  }
  return { levels, detail, inWindow, limited: !inside.every((chunk) => has(chunk, 'raw')) };
}

function cost(chunks: readonly ChunkInfo[], level: Level): number {
  return chunks.reduce((sum, chunk) => sum + chunk.points[level], 0);
}
