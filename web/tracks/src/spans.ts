import { TIME_SLACK } from './markers.ts';

/**
 * What is left of a time window after cutting it to the spans of a recurring time (start, end, start, end, ... in order;
 * null: all), as far as it touches the time from `first` to `last`. The end of a span does not belong to it, so each piece
 * ends a little earlier: more than the rounding of the times in a chunk, and less than anybody sees.
 */
export function spansIn(
  [from, to]: readonly [number, number],
  spans: Float64Array | null,
  first: number,
  last: number,
): [start: number, end: number][] {
  if (!spans) return from <= last && to >= first ? [[from, to]] : [];
  const pieces: [number, number][] = [];
  const latest = Math.min(to, last);
  for (let i = 2 * spanAfter(spans, Math.max(from, first)); i < spans.length && spans[i]! <= latest; i += 2) {
    pieces.push([Math.max(from, spans[i]!), Math.min(to, spans[i + 1]! - 2 * TIME_SLACK)]);
  }
  return pieces;
}

/** Index of the first span that ends after a moment; the number of spans if there is none. */
export function spanAfter(spans: Float64Array, moment: number): number {
  let low = 0;
  let high = spans.length / 2;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (spans[2 * middle + 1]! <= moment) low = middle + 1;
    else high = middle;
  }
  return low;
}
