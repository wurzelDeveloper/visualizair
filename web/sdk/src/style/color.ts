import type { ResolvedStyle } from '../types.ts';

/** Palette names that stand for the values of a column when the style names no colours, most frequent value first. */
const CATEGORIES = ['blue', 'orange', 'green', 'yellow', 'purple'];
const FALLBACK = 0x888888;

/** "#rrggbb" as one number, 0xrrggbb. */
export function packedColor(hex: string): number {
  return Number.parseInt(hex.slice(1), 16);
}

/**
 * A colour as written by the page or a session: "#rrggbb" or a palette name.
 * The style file itself needs no lookup, Python has replaced the names. Null: neither.
 */
export function findColor(style: ResolvedStyle, text: string): string | null {
  if (/^#[0-9a-f]{6}$/i.test(text)) return text.toLowerCase();
  return Object.hasOwn(style.palette, text) ? (style.palette[text] ?? null) : null;
}

export function paletteColor(style: ResolvedStyle, name: string): string {
  return findColor(style, name) ?? '#' + FALLBACK.toString(16);
}

export function categoryColors(style: ResolvedStyle): string[] {
  return CATEGORIES.map((name) => paletteColor(style, name));
}
