import type { ResolvedStyle } from '../types.ts';

/** Palette names that stand for the values of a column when the style names no colours, most frequent value first. */
const CATEGORIES = ['blue', 'orange', 'green', 'yellow', 'purple'];
const FALLBACK = 0x888888;

/** "#rrggbb" as one number, 0xrrggbb. */
export function packedColor(hex: string): number {
  return Number.parseInt(hex.slice(1), 16);
}

/** The same hue and lightness, with only a part of the saturation, as "#rrggbb". */
export function lessSaturated(hex: string, share: number): string {
  // OKLab, in which a line from a colour to its grey keeps the hue that people see.
  const [red, green, blue] = [16, 8, 0].map((shift) => {
    const value = ((packedColor(hex) >> shift) & 255) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  const long = Math.cbrt(0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue);
  const middle = Math.cbrt(0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue);
  const short = Math.cbrt(0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue);
  const light = 0.2104542553 * long + 0.793617785 * middle - 0.0040720468 * short;
  const a = share * (1.9779984951 * long - 2.428592205 * middle + 0.4505937099 * short);
  const b = share * (0.0259040371 * long + 0.7827717662 * middle - 0.808675766 * short);
  const l = (light + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (light - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (light - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const linear = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  const bytes = linear.map((value) => {
    const inside = Math.min(1, Math.max(0, value));
    return Math.round(255 * (inside <= 0.0031308 ? 12.92 * inside : 1.055 * inside ** (1 / 2.4) - 0.055));
  });
  return `#${bytes.map((byte) => byte.toString(16).padStart(2, '0')).join('')}`;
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
