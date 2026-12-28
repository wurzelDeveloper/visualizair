import { useState, type ReactNode } from 'react';
import type { OpenDataset, ViewerEvents } from '@visualizair/sdk';
import { feet } from '../format';
import { useViewer, useViewerEvent } from '../hooks';
import { clock, dayName } from '../time';

/** Name of the flight under the pointer, beside it. */
export function HoverLabel({ current, map }: { current: OpenDataset; map: HTMLElement }) {
  const [hover, setHover] = useState<ViewerEvents['hover']>(null);
  useViewerEvent('hover', setHover);
  if (!hover || hover.index >= current.flights.length) return null;
  const { flights } = current;
  const value = (column: string) => flights.value(column, hover.index);
  const start = value('start') as number;
  const highest = value('altitude_max_m');
  const second = [
    `${dayName(start)}, ${clock(start, false)} to ${clock(value('end') as number, false)} UTC`,
    typeof highest === 'number' && `up to ${feet(highest)} ft`,
  ];
  return (
    <MapLabel at={hover} map={map}>
      <div>
        <strong>{String(value('callsign') ?? value('registration') ?? value('icao24') ?? 'Unnamed')}</strong>
        {value('typecode') !== null && <span>{String(value('typecode'))}</span>}
        <span className="hint">{second.filter(Boolean).join(', ')}</span>
      </div>
    </MapLabel>
  );
}

/** Stands beside the pointer. */
export function MapLabel(props: { at: { x: number; y: number }; map: HTMLElement; children: ReactNode }) {
  const { at, map, children } = props;
  const viewer = useViewer();
  // On the side of the pointer with more room, so that it stays inside the map and beside the details.
  const across = at.x > (map.clientWidth - (viewer.insets?.right ?? 0)) / 2 ? 'left' : 'right';
  const along = at.y > map.clientHeight / 2 ? 'above' : 'below';
  return (
    <div
      className={`hover-label ${across} ${along}`}
      style={{ transform: `translate(${at.x}px, ${at.y}px)` }}
    >
      {children}
    </div>
  );
}
