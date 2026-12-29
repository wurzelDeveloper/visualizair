import type { ResolvedStyle } from '../types.ts';

/** Palette names that stand for the values of a column when the style names no colours, most frequent value first. */
const CATEGORIES = ['blue', 'orange', 'green', 'yellow', 'purple'];
const FALLBACK = 0x888888;

/** "#rrggbb" as one number, 0xrrggbb. */
export function packedColor(hex: string): number {
  return Number.parseInt(hex.slice(1), 16);
}

/** OKLab: the lightness from 0 to 1, and two numbers for hue and saturation. A line to grey keeps the hue that people see. */
type Lab = readonly [light: number, a: number, b: number];

/** The same hue and lightness, with only a part of the saturation, as "#rrggbb". */
export function lessSaturated(hex: string, share: number): string {
  const [light, a, b] = toLab(hex);
  return fromLab([light, share * a, share * b]);
}

/** How far a neighbour is at least away in lightness, of 1, which is seen also with colour blindness. */
const LIGHTER = 0.1;
/** And how much the hue is turned, in degrees, and how much of the saturation is left. */
const TURNED = -10;
const LESS = 0.9;
/** The same where there is no room for so much lightness: another hue instead. */
const LITTLE_LIGHTER = 0.06;
const TURNED_MORE = 30;
/** A colour with less than this has no hue that one could turn. */
const COLORFUL = 0.1;
/** The least contrast to the ground, which is usual for lines, and to the first colour. */
const CLEAR = 3;
const APART = 1.3;

/**
 * A colour beside another one, for what belongs to it but is not the same: nearer to that of the ground, so that it steps back,
 * unless it could hardly be seen there.
 */
export function neighbour(hex: string, ground: string): string {
  const [light, a, b] = toLab(hex);
  const toGround = toLab(ground)[0] > light ? 1 : -1;
  const hue = Math.atan2(b, a);
  const beside = (step: number, turned: number): string => {
    const angle = hue + (turned * Math.PI) / 180;
    const lab = (saturation: number): Lab => [
      light + step,
      saturation * Math.cos(angle),
      saturation * Math.sin(angle),
    ];
    // A bright or a dark colour cannot be as saturated as one in between. Cut off, it could look like the first one again.
    let saturation = LESS * Math.hypot(a, b);
    while (saturation > 0.01 && toLinear(lab(saturation)).some((value) => value < -0.002 || value > 1.002))
      saturation *= 0.95;
    return fromLab(lab(saturation));
  };
  /** Beside black, a small step in lightness is not seen. null: there is nothing so light or so dark. */
  const lighterOrDarker = (direction: number): string | null => {
    for (let step = LIGHTER; light + direction * step >= 0 && light + direction * step <= 1; step += 0.02) {
      const color = beside(direction * step, TURNED);
      if (contrast(color, hex) >= APART) return color;
    }
    return null;
  };
  const nearer = lighterOrDarker(toGround) ?? beside(toGround * LIGHTER, TURNED);
  if (contrast(nearer, ground) >= CLEAR) return nearer;
  // Of both directions the one that changes most between blue and yellow, which is what people with red-green blindness see.
  const change = (turn: number): number => Math.abs(Math.sin(hue + (turn * Math.PI) / 180) - Math.sin(hue));
  const turn = change(TURNED_MORE) > change(-TURNED_MORE) ? TURNED_MORE : -TURNED_MORE;
  const turned = beside(toGround * LITTLE_LIGHTER, turn);
  if (Math.hypot(a, b) >= COLORFUL && contrast(turned, ground) >= CLEAR) return turned;
  // A line in black or white has no farther one.
  return lighterOrDarker(-toGround) ?? nearer;
}

/** From 1 for the same lightness to 21 for black and white, as defined by the WCAG. */
function contrast(one: string, other: string): number {
  const [first, second] = [one, other].map((hex) => {
    const [red, green, blue] = toLight(hex);
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue + 0.05;
  }) as [number, number];
  return Math.max(first, second) / Math.min(first, second);
}

/** Red, green and blue as amounts of light, from 0 to 1. */
function toLight(hex: string): [red: number, green: number, blue: number] {
  return [16, 8, 0].map((shift) => {
    const value = ((packedColor(hex) >> shift) & 255) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
}

function toLab(hex: string): Lab {
  const [red, green, blue] = toLight(hex);
  const long = Math.cbrt(0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue);
  const middle = Math.cbrt(0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue);
  const short = Math.cbrt(0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue);
  return [
    0.2104542553 * long + 0.793617785 * middle - 0.0040720468 * short,
    1.9779984951 * long - 2.428592205 * middle + 0.4505937099 * short,
    0.0259040371 * long + 0.7827717662 * middle - 0.808675766 * short,
  ];
}

/** Red, green and blue as amounts of light. What is not from 0 to 1 cannot be shown. */
function toLinear([light, a, b]: Lab): number[] {
  const l = (light + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (light - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (light - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
}

/** What the screen cannot show becomes the nearest that it can, channel by channel. */
function fromLab(lab: Lab): string {
  const bytes = toLinear(lab).map((value) => {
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
