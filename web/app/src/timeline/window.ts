import type { OpenDataset, ViewerState } from '@visualizair/sdk';
import { DAY, parseTime, startOfDay } from '../time';

type Window = [from: number, to: number];

/**
 * The time window that the user has set. During playback that is the one from before, because `timeWindow` is then
 * the trail behind the aircraft.
 */
export const chosenWindow = ({ playback, timeWindow }: Readonly<ViewerState>): Window =>
  playback.window ?? timeWindow;

/** The state keys that `chosenWindow` reads. */
export const WINDOW_KEYS: (keyof ViewerState)[] = ['timeWindow', 'playback'];

/** Whether the source delivered nothing at this time. Gaps shorter than `shortest` do not count. */
export const isInGap = ({ detail }: OpenDataset, time: number, shortest = 0): boolean =>
  detail.gaps.some(([from, to]) => time >= from && time < to && to - from >= shortest);

/**
 * The window after somebody typed a new start (side 0) or end (side 1). A start behind the end, or an end before the
 * start, moves the window and keeps its length: whoever wants to go to a later day types the start first. Null if
 * nothing of the recording would be left.
 */
export function withSide(window: Window, side: 0 | 1, time: number, period: Window): Window | null {
  const [start, end] = period;
  const length = window[1] - window[0];
  let [from, to] = window;
  if (side === 0) {
    from = Math.max(time, start);
    if (from >= to) to = from + length;
  } else {
    to = Math.min(time, end);
    if (to <= from) from = to - length;
  }
  from = Math.max(from, start);
  to = Math.min(to, end);
  return from < to ? [from, to] : null;
}

/** What somebody typed as start (side 0) or end (side 1). A time without a date means the day on which the window starts. */
export function typedTime(text: string, side: 0 | 1, [from, to]: Window): number | null {
  const time = parseTime(text, from, side === 1);
  const isTimeOnly = /^\s*[\d:]+\s*(utc|z)?\s*$/i.test(text);
  // A window from 22:00 to 06:00 ends on the next day, also with another end.
  const wasOvernight = startOfDay(from) !== startOfDay(to);
  return side === 1 && isTimeOnly && wasOvernight && time !== null && time <= from ? time + DAY : time;
}

/** The nearest window of the same length, in steps of that length, in which one of these flights begins or ends. */
export function nextWindow(
  window: Window,
  period: Window,
  starts: ArrayLike<number>,
  ends: ArrayLike<number>,
  visible: Uint8Array,
): Window | null {
  let after = Infinity;
  let before = -Infinity;
  for (let i = 0; i < visible.length; i++) {
    if (visible[i] === 0) continue;
    if (starts[i]! >= window[1]) after = Math.min(after, starts[i]!);
    if (ends[i]! <= window[0]) before = Math.max(before, ends[i]!);
  }
  const target = after < Infinity ? after : before;
  if (!Number.isFinite(target)) return null;
  const length = Math.max(1, window[1] - window[0]);
  const steps = Math.floor((target - window[0]) / length);
  const from = window[0] + (target === after ? steps : Math.min(steps, -1)) * length;
  return [Math.max(from, period[0]), Math.min(from + length, period[1])];
}
