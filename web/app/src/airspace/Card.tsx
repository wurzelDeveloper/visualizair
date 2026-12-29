import { useEffect, useRef, type ReactNode } from 'react';
import { cover, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';

/** Pixels, and those beside it on both sides together. */
const WIDTH = 304;
const BESIDE = 20;
/** On a map that is less wide, too little would be free beside the card. */
const WIDE_ENOUGH = 700;

/** While a card is open, what the camera goes to is shown beside it. It counts before the card has anything to say. */
export function useCardInset(map: HTMLElement, isOpen: boolean): void {
  const viewer = useViewer();
  useEffect(() => {
    const isWide = map.clientWidth - (viewer.insets?.right ?? 0) >= WIDE_ENOUGH;
    if (isOpen && isWide) return cover(viewer, 'left', WIDTH + BESIDE);
  }, [viewer, map, isOpen]);
}

export interface Place {
  longitude: number;
  latitude: number;
}

interface CardProps {
  /** For screen readers. */
  label: string;
  title: string;
  closeLabel: string;
  /** Where the map was clicked. */
  place: Place | null;
  onClose: () => void;
  children: ReactNode;
}

/** The frame of what the page says about something on the map. It lies on the map, in the upper left corner. */
export function Card({ label, title, closeLabel, place, onClose, children }: CardProps) {
  const cameFrom = useRef<Element | null>(null);
  // Whoever came with the keyboard is again where he was, or on the map.
  const close = () => {
    const back = cameFrom.current?.isConnected
      ? cameFrom.current
      : document.querySelector('.maplibregl-canvas');
    (back as HTMLElement | null)?.focus();
    onClose();
  };
  return (
    <aside
      className="airspace-card"
      style={{ width: WIDTH }}
      aria-label={label}
      onFocus={({ currentTarget, relatedTarget }) => {
        if (!currentTarget.contains(relatedTarget)) cameFrom.current = relatedTarget;
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        close();
      }}
    >
      <header>
        <h2>{title}</h2>
        {place && <span className="hint">{placeText(place)}</span>}
        <IconButton icon="close" label={closeLabel} onClick={close} />
      </header>
      {children}
    </aside>
  );
}

/** "53.630° N, 9.988° E" */
function placeText({ longitude, latitude }: Place): string {
  const part = (value: number, [positive, negative]: [string, string]) =>
    `${Math.abs(value).toFixed(3)}° ${value < 0 ? negative : positive}`;
  return `${part(latitude, ['N', 'S'])}, ${part(longitude, ['E', 'W'])}`;
}
