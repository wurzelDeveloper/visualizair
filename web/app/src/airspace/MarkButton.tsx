import { useEffect, useRef, type ComponentProps } from 'react';

interface MarkButtonProps extends ComponentProps<'button'> {
  /** Marks something on the map, or takes the mark back. */
  onMark: (on: boolean) => void;
}

/** The name of something on the map, which stands out there while the pointer or the focus is on the name. */
export function MarkButton({ onMark, ...button }: MarkButtonProps) {
  const marks = useRef(false);
  const latest = useRef(onMark);
  latest.current = onMark;
  const mark = (on: boolean) => {
    marks.current = on;
    onMark(on);
  };
  // A name can vanish below the pointer, for example while somebody types on. The browser tells nobody of that.
  useEffect(
    () => () => {
      if (marks.current) latest.current(false);
    },
    [],
  );
  return (
    <button
      type="button"
      {...button}
      onPointerEnter={() => mark(true)}
      onPointerLeave={() => mark(false)}
      onFocus={() => mark(true)}
      onBlur={() => mark(false)}
    />
  );
}
