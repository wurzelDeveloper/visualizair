import type { AirspaceRef, AirspaceVolume } from '@visualizair/sdk';

/**
 * The lowest and the highest limit of all parts, as published. A limit without a number is the outermost one if it means
 * unlimited, and otherwise only counts if no part has a number.
 */
export function limitsOf(volumes: AirspaceVolume[]): { lower: string; upper: string } {
  const pick = (side: 'lower' | 'upper') => {
    const limits = volumes.map((volume) => volume[side]);
    const unlimited = limits.find(({ basis }) => basis === 'unlimited');
    if (unlimited) return unlimited.text;
    const known = limits.filter(({ metres }) => metres !== null);
    const sign = side === 'lower' ? 1 : -1;
    known.sort((a, b) => sign * (a.metres! - b.metres!));
    return (known[0] ?? limits[0])?.text ?? 'not published';
  };
  return { lower: pick('lower'), upper: pick('upper') };
}

/** What limits are missing, and what that means for "Only flights through it"; null if all are published. */
export function openLimits(volumes: AirspaceVolume[], hasFlights = true): string | null {
  const isOpen = (side: 'lower' | 'upper') => volumes.some((volume) => volume[side].basis === 'missing');
  if (isOpen('lower') && isOpen('upper'))
    return `It has no limits in height${hasFlights ? ': flights at every height count' : ''}.`;
  if (isOpen('upper'))
    return `Its upper limit is not published${hasFlights ? ': flights at every height above count, too' : ''}.`;
  if (isOpen('lower'))
    return `Its lower limit is not published${hasFlights ? ': flights at every height below count, too' : ''}.`;
  return null;
}

export const sameRef = (a: AirspaceRef | null, b: AirspaceRef | null): boolean =>
  a !== null && b !== null && a.set === b.set && a.uid === b.uid;
