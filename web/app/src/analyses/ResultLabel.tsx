import { useState } from 'react';
import type { ResultHover } from '@visualizair/sdk';
import { useViewerEvent } from '../hooks';
import { MapLabel } from '../status/HoverLabel';

/** The row of a result under the pointer. */
export function ResultLabel({ map }: { map: HTMLElement }) {
  const [hover, setHover] = useState<ResultHover | null>(null);
  useViewerEvent('resultHover', setHover);
  if (!hover) return null;
  return (
    <MapLabel at={hover} map={map}>
      <div className="result-label">
        <strong>{hover.title}</strong>
        <dl>
          {hover.rows.map(({ label, text }) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        {hover.clickable && <span className="hint">Click to see its flights</span>}
      </div>
    </MapLabel>
  );
}
