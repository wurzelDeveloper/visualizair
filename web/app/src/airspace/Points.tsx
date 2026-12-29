import type { PointPlace } from '@visualizair/sdk';
import { pointText } from './procedures';

const SHAPES: Record<PointPlace['kind'], string> = {
  vfr: 'M8 2.5l5.6 9.8H2.4z',
  ifr: 'M8 1.5l1.7 4.8L14.5 8l-4.8 1.7L8 14.5l-1.7-4.8L1.5 8l4.8-1.7z',
  other: 'M8 5.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 0 0 0-5z',
};

/** The symbol of a point as on the map: filled if every flight has to report there, with a dot if nobody says. */
export function PointSwatch({ kind, compulsory }: Pick<PointPlace, 'kind' | 'compulsory'>) {
  return (
    <svg className="point-swatch" viewBox="0 0 16 16" aria-hidden="true">
      <path d={SHAPES[kind]} fill={compulsory || kind === 'other' ? 'currentColor' : 'none'} />
      {kind === 'vfr' && compulsory === null && <circle cx="8" cy="9" r="1" fill="currentColor" />}
    </svg>
  );
}

/** What is published of the points at a place. */
export function PointList({ points }: { points: readonly PointPlace[] }) {
  return (
    <ul className="points-here" aria-label="Points here">
      {points.map((point) => (
        <li key={`${point.set} ${point.uid}`}>
          <PointSwatch {...point} />
          <span className="names">
            <strong>{point.name}</strong>
            <span className="hint">{pointText(point)}</span>
            {point.remarks && <span>{point.remarks}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
