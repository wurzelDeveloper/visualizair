import { flightAlpha } from '@visualizair/tracks';
import type { FlightPaint, FlightTable, ResolvedStyle, StyleOverrides, TrackColor } from '../types.ts';
import { isMissing } from './categories.ts';
import { packedColor } from './color.ts';
import { columnPaint, scaleIndex } from './columnPaint.ts';
import { alongTrack, type NumberColumn } from './columns.ts';
import { trackLook } from './look.ts';
import { matchRule } from './rules.ts';

/** Width of the texture that holds one colour per flight. */
const TEXTURE_WIDTH = 1024;
/** Instead of a colour: the track takes its colours from the ramp. */
const RAMP = -1;

/**
 * Colour and opacity of every flight, as RGBA for the texture of the track layer; `flightAlpha` explains the alpha,
 * and 0 hides the flight. The opacity of all tracks is not in it but a property of the layer, so that it can change
 * without a new texture. Only what a rule says is final.
 *
 * `visible` comes from the filter. While something is selected, all other flights are dimmed.
 */
export function flightColors(
  style: ResolvedStyle,
  overrides: StyleOverrides,
  flights: FlightTable,
  visible: Uint8Array,
  /** Flight indices. */
  selection: number[],
  /** Takes the place of the colour of the style. Its rules apply all the same. */
  paint: FlightPaint | null = null,
): Uint8Array {
  const n = flights.length;
  const look = trackLook(style, overrides);
  const colors = paint ? paint.colors.slice() : baseColors(style, look.color, flights);
  /** From a rule; NaN without one. */
  const opacities = new Float64Array(n).fill(NaN);
  const hidden = new Uint8Array(n);

  for (const rule of style.tracks.rules) {
    const matches = matchRule(rule, flights);
    if (!matches) continue;
    const color = rule.color === undefined ? null : packedColor(rule.color);
    for (let i = 0; i < n; i++) {
      if (!matches[i]) continue;
      if (color !== null) colors[i] = color;
      if (rule.opacity !== undefined) opacities[i] = rule.opacity;
      if (rule.show === false) hidden[i] = 1; // for good: no later rule shows the flight again
    }
  }

  const dimmed = selection.length > 0 ? style.tracks.dimmed.opacity : 1;
  const selected = new Set(selection);
  const bytes = new Uint8Array(4 * TEXTURE_WIDTH * Math.max(1, Math.ceil(n / TEXTURE_WIDTH)));
  for (let i = 0; i < n; i++) {
    if (!visible[i] || hidden[i]) continue;
    const share = dimmed === 1 || selected.has(i) ? 1 : dimmed;
    const own = opacities[i]!;
    const hasRule = own === own;
    if (look.opacity === 0 && !hasRule) continue; // nothing to see, so nothing to count and to point at either
    const color = colors[i]!;
    bytes[4 * i + 3] = flightAlpha(hasRule ? own * share : share, color !== RAMP, hasRule);
    if (color === RAMP) continue;
    bytes[4 * i] = color >> 16;
    bytes[4 * i + 1] = color >> 8;
    bytes[4 * i + 2] = color;
  }
  return bytes;
}

function baseColors(style: ResolvedStyle, color: TrackColor, flights: FlightTable): Int32Array {
  const colors = new Int32Array(flights.length);
  if (typeof color === 'string') return colors.fill(packedColor(color));
  if (alongTrack(color)) return colors.fill(RAMP);

  const paint = columnPaint(style, color, flights);
  if (paint.kind === 'absent') return colors.fill(packedColor(paint.color));
  const column = flights.column(color.by)!;
  if (paint.kind === 'values') {
    const byValue = new Map<string | undefined, number>(
      [...paint.colors].map(([text, hex]) => [text, packedColor(hex)]),
    );
    const other = packedColor(paint.other);
    for (let i = 0; i < colors.length; i++) {
      const value = column[i];
      const text = isMissing(value) ? undefined : String(value);
      colors[i] = byValue.get(text) ?? other;
    }
    return colors;
  }
  const ramp = paint.scale.colors.map(packedColor);
  const missing = packedColor(paint.scale.missing);
  const log = paint.scale.type === 'log';
  const numbers = column as NumberColumn;
  for (let i = 0; i < colors.length; i++) {
    const value = numbers[i]!;
    colors[i] = isMissing(value) ? missing : ramp[scaleIndex(value * paint.toSi, paint.domain, log)]!;
  }
  return colors;
}
