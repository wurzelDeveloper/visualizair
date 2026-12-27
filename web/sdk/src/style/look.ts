import type { ResolvedStyle, StyleOverrides, TrackColor, TrackOpacity } from '../types.ts';
import { findColor } from './color.ts';

/**
 * Colour, width and opacity of all tracks: the plain values of the style file, replaced by what was set in the page.
 * Overrides may come from an old session or another person, so a value that makes no sense is left out.
 */
export function trackLook(
  style: ResolvedStyle,
  overrides: StyleOverrides,
): { color: TrackColor; width: number; opacity: TrackOpacity } {
  const { color, width, opacity } = style.tracks;
  return {
    color: checkedColor(style, overrides.color) ?? color,
    width: isWithin(overrides.width, 100) ? overrides.width : width,
    opacity: overrides.opacity === 'auto' || isWithin(overrides.opacity, 1) ? overrides.opacity : opacity,
  };
}

/**
 * The opacity "auto": the more flights are drawn, the fainter each one, so that few can be seen and many can be read.
 * Same formula in Python (style/flights.py).
 */
export function autoOpacity(flights: number): number {
  return Math.min(0.8, Math.max(0.15, 0.8 * (30 / Math.max(flights, 1)) ** 0.26));
}

function isWithin(value: unknown, max: number): value is number {
  return typeof value === 'number' && value >= 0 && value <= max;
}

function checkedColor(style: ResolvedStyle, color: TrackColor | undefined): TrackColor | null {
  if (typeof color === 'string') return findColor(style, color);
  if (!color || typeof color.by !== 'string') return null;
  const { scale } = color;
  if (scale === undefined || (typeof scale === 'string' && Object.hasOwn(style.scales, scale))) return color;
  const { scale: _unknown, ...rest } = color;
  return rest;
}
