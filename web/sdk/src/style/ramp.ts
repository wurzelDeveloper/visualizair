import type {
  FlightTable,
  ResolvedScale,
  ResolvedStyle,
  Rgb,
  StyleOverrides,
  TrackColor,
  TrackVariable,
} from '../types.ts';
import { packedColor } from './color.ts';
import { alongTrack } from './columns.ts';
import { type Domain, trackDomain } from './domain.ts';
import { trackLook } from './look.ts';

export interface TrackRamp {
  by: TrackVariable;
  /** 256 colours, RGBA. */
  colors: Uint8Array;
  /** In SI units; for time in seconds since 1970. */
  domain: Domain;
  log: boolean;
  missing: Rgb;
}

/** The colour scale along the tracks, or null if every flight has one colour. */
export function trackRamp(
  style: ResolvedStyle,
  overrides: StyleOverrides,
  /** Needed for a scale that follows the range of the data. */
  flights: FlightTable | null,
): TrackRamp | null {
  const { color } = trackLook(style, overrides);
  const by = alongTrack(color);
  if (!by) return null;
  const scale = trackScale(style, by, color);
  return {
    by,
    colors: rampBytes(scale),
    domain: trackDomain(by, scale, flights),
    log: scale.type === 'log',
    missing: rgb(scale.missing),
  };
}

/** Python makes sure that the four variables have a scale of their name. */
export function trackScale(style: ResolvedStyle, by: TrackVariable, color: TrackColor): ResolvedScale {
  return style.scales[(typeof color === 'object' && color.scale) || by]!;
}

function rampBytes(scale: ResolvedScale): Uint8Array {
  const bytes = new Uint8Array(4 * 256);
  scale.colors.forEach((hex, i) => bytes.set([...rgb(hex), 255], 4 * i));
  return bytes;
}

function rgb(hex: string): Rgb {
  const color = packedColor(hex);
  return [color >> 16, (color >> 8) & 255, color & 255];
}
