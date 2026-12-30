import { useEffect, useId, useRef, useState, type ReactNode } from 'react';

interface PopoverProps {
  /** Content of the button that opens it. */
  button: ReactNode;
  label: string;
  title?: string;
  className?: string;
  buttonClass?: string;
  /** Which side of the button it lines up with. */
  align?: 'start' | 'end';
  /** 'roomier': where more of the window is left, for a long panel whose button can be anywhere. */
  side?: 'below' | 'above' | 'roomier';
  /** Selector of an element around the button that the panel must not cover; without it, that is only the button. */
  beside?: string;
  children: (close: () => void) => ReactNode;
}

/** A panel that opens from a button. The browser closes it on Escape and on a click elsewhere. */
export function Popover(props: PopoverProps) {
  const {
    button,
    label,
    title,
    className = '',
    buttonClass = '',
    align = 'start',
    side = 'below',
    beside,
    children,
  } = props;
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  const surroundings = () => (beside ? trigger.current!.closest(beside)! : trigger.current!);
  const place = () => {
    const at = trigger.current!.getBoundingClientRect();
    const around = surroundings().getBoundingClientRect();
    const { style } = panel.current!;
    const gap = 6;
    const edge = 8;
    const right = innerWidth - at.right;
    const isBelow = side === 'roomier' ? innerHeight - around.bottom >= around.top : side === 'below';
    style.left = align === 'start' ? `${at.left}px` : 'auto';
    style.right = align === 'end' ? `${right}px` : 'auto';
    // Back into the window if it would stick out. Only here does 100 % mean the width of the panel, which is not
    // known before it opens.
    style.translate =
      align === 'start'
        ? `min(0px, 100vw - 100% - ${at.left + edge}px)`
        : `max(0px, 100% - 100vw + ${right + edge}px)`;
    style.top = isBelow ? `${around.bottom + gap}px` : 'auto';
    style.bottom = isBelow ? 'auto' : `${innerHeight - around.top + gap}px`;
    style.maxHeight = `${(isBelow ? innerHeight - around.bottom : around.top) - gap - edge}px`;
  };

  // What is chosen in the panel can change the size of what it stands beside.
  useEffect(() => {
    if (!open || !beside) return;
    const observer = new ResizeObserver(place);
    observer.observe(surroundings());
    return () => observer.disconnect();
    // `place` depends on nothing else that changes.
  }, [open, beside]);

  return (
    <>
      <button
        ref={trigger}
        type="button"
        className={buttonClass}
        aria-label={label}
        aria-expanded={open}
        title={title ?? label}
        popoverTarget={id}
      >
        {button}
      </button>
      <div
        ref={panel}
        id={id}
        popover="auto"
        role="dialog"
        aria-label={label}
        className={`popover ${className}`}
        onBeforeToggle={(event) => {
          // Before it opens, so that it never appears in the wrong place first.
          if (event.newState === 'open') place();
        }}
        onToggle={(event) => setOpen(event.newState === 'open')}
      >
        {open && children(() => panel.current?.hidePopover())}
      </div>
    </>
  );
}
