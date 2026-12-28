/** The bits of the alpha byte in `flightColors`. */
export const OWN_COLOR = 128;
export const ABSOLUTE = 64;
export const SHARES = 63;

/**
 * The alpha byte of a flight. `opacity` 0 hides it. Otherwise it is multiplied with the opacity of the layer, unless
 * `absolute`: then it is the opacity of the line, whatever the layer has. `ownColor` says that the flight has the RGB
 * of the table and not the colours of the ramp.
 *
 * The byte holds the root of the opacity, because steps between faint lines show more than those between strong ones.
 */
export function flightAlpha(opacity: number, ownColor: boolean, absolute = false): number {
  if (!(opacity > 0)) return 0;
  const share = Math.max(1, Math.round(SHARES * Math.sqrt(Math.min(opacity, 1))));
  return share + (absolute ? ABSOLUTE : 0) + (ownColor ? OWN_COLOR : 0);
}

/** The byte of the same flight with a colour of its own instead of the ramp. */
export function ownColorAlpha(alpha: number): number {
  return alpha === 0 ? 0 : alpha | OWN_COLOR;
}

/** The byte of the same flight with a part of its opacity. */
export function fainterAlpha(alpha: number, opacity: number): number {
  if (alpha === 0) return 0;
  return (alpha & ~SHARES) | Math.max(1, Math.round((alpha & SHARES) * Math.sqrt(opacity)));
}
