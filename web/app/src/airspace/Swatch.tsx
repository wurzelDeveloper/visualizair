import type { AirspaceGroup } from '@visualizair/sdk';
import { useViewer } from '../hooks';

/** A small area with the colour of its group: airspaces are outlines on the map, and tracks are lines. */
export function Swatch({ group }: { group: AirspaceGroup }) {
  const { style, mode } = useViewer();
  const color = style?.[mode].airspaces.groups[group];
  return <span className="swatch area" style={{ color }} aria-hidden="true" />;
}
