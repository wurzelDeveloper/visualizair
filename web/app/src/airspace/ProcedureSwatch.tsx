import type { ProcedureKind } from '@visualizair/sdk';
import { useViewer } from '../hooks';

/** A piece of line with the colour of its kind. */
export function ProcedureSwatch({ kind }: { kind: ProcedureKind }) {
  const { style, mode } = useViewer();
  const color = style?.[mode].procedures.kinds[kind];
  return <span className="swatch way" data-kind={kind} style={{ color }} aria-hidden="true" />;
}

/** Once around a holding pattern. It is for all kinds of procedures, so it has the colour of the text. */
export function HoldSwatch() {
  return (
    <svg className="swatch turn" viewBox="0 0 14 14" aria-hidden="true">
      <rect x="0.9" y="3.4" width="12.2" height="7.2" rx="3.6" />
    </svg>
  );
}

/** A turn as on the map: the estimated arc, and the published corner that it cuts off. */
export function TurnSwatch() {
  return (
    <svg className="swatch turn" viewBox="0 0 14 14" aria-hidden="true">
      <path d="M0.5 12.5h2a10 10 0 0 0 10-10V1" />
      <path className="corner" d="M6.2 12.5h6.3V6" />
    </svg>
  );
}
