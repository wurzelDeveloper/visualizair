import { fainterAlpha, ownColorAlpha } from '@visualizair/tracks';

/**
 * Changes the colours that `flightColors` has calculated, by flight index. `colors` holds 0xrrggbb, or -1 where the flight
 * keeps its colour. Flights that filter or style hide stay hidden. `others` makes the flights without a colour fainter.
 */
export function tintFlights(
  bytes: Uint8Array,
  colors: Int32Array,
  { hidden = null, others = 1 }: { hidden?: Uint8Array | null; others?: number } = {},
): void {
  for (let i = 0; i < colors.length; i++) {
    const alpha = bytes[4 * i + 3]!;
    if (alpha === 0) continue;
    if (hidden?.[i]) {
      bytes[4 * i + 3] = 0;
      continue;
    }
    const color = colors[i]!;
    if (color < 0) {
      if (others < 1) bytes[4 * i + 3] = fainterAlpha(alpha, others);
      continue;
    }
    bytes[4 * i] = color >> 16;
    bytes[4 * i + 1] = color >> 8;
    bytes[4 * i + 2] = color;
    bytes[4 * i + 3] = ownColorAlpha(alpha);
  }
}
