import type { ProcedureKind } from '@visualizair/sdk';
import { useViewer } from '../hooks';

/** A piece of line with the colour of its kind. */
export function ProcedureSwatch({ kind }: { kind: ProcedureKind }) {
  const { style, mode } = useViewer();
  const color = style?.[mode].procedures.kinds[kind];
  return <span className="swatch way" data-kind={kind} style={{ color }} aria-hidden="true" />;
}
