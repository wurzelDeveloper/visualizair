import { useRef, type KeyboardEvent, type PointerEvent } from 'react';

interface RangeSliderProps {
  /** What is limited, for example "Altitude". */
  label: string;
  max: number;
  step: number;
  /** null: no limit on this side. */
  value: [number | null, number | null];
  text: (value: number) => string;
  onChange: (value: [number | null, number | null]) => void;
}

/** Two ends on one line from 0 to `max`. An end at the edge means "no limit". */
export function RangeSlider({ label, max, step, value, text, onChange }: RangeSliderProps) {
  const track = useRef<HTMLDivElement>(null);
  const dragged = useRef<0 | 1 | null>(null);
  const low = Math.min(value[0] ?? 0, max);
  const high = Math.min(value[1] ?? max, max);

  const move = (side: 0 | 1, wanted: number) => {
    const rounded = Math.round(wanted / step) * step;
    const next: [number | null, number | null] = [...value];
    if (side === 0) {
      const limited = Math.min(rounded, high - step);
      next[0] = limited <= 0 ? null : limited;
    } else {
      const limited = Math.max(rounded, low + step);
      next[1] = limited >= max ? null : limited;
    }
    if (next[0] !== value[0] || next[1] !== value[1]) onChange(next);
  };
  const at = (event: PointerEvent) => {
    const { left, width } = track.current!.getBoundingClientRect();
    return (Math.min(Math.max(event.clientX - left, 0), width) / width) * max;
  };
  const key = (side: 0 | 1) => (event: KeyboardEvent) => {
    const now = side === 0 ? low : high;
    const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10 }[
      event.key
    ];
    if (by) move(side, now + by * step);
    else if (event.key === 'Home') move(side, 0);
    else if (event.key === 'End') move(side, max);
    else return;
    event.preventDefault();
  };
  const share = (position: number) => `${(position / max) * 100}%`;
  return (
    <div
      className="range-slider"
      ref={track}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        const position = at(event);
        const side = Math.abs(position - low) < Math.abs(position - high) || position < low ? 0 : 1;
        dragged.current = side;
        event.currentTarget.setPointerCapture(event.pointerId);
        track.current!.querySelectorAll<HTMLElement>('[role="slider"]')[side]!.focus({ preventScroll: true });
        event.preventDefault();
        move(side, position);
      }}
      onPointerMove={(event) => {
        if (dragged.current !== null) move(dragged.current, at(event));
      }}
      onPointerUp={() => (dragged.current = null)}
      onPointerCancel={() => (dragged.current = null)}
    >
      <div className="range-fill" style={{ left: share(low), right: `${100 - (high / max) * 100}%` }} />
      {([0, 1] as const).map((side) => (
        <div
          key={side}
          role="slider"
          tabIndex={0}
          aria-label={side === 0 ? `${label}, lower limit` : `${label}, upper limit`}
          aria-valuemin={0}
          aria-valuemax={max}
          aria-valuenow={side === 0 ? low : high}
          aria-valuetext={value[side] === null ? 'no limit' : text(side === 0 ? low : high)}
          style={{ left: share(side === 0 ? low : high) }}
          onKeyDown={key(side)}
        />
      ))}
    </div>
  );
}
