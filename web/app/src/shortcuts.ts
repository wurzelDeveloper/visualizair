import { useEffect, useRef } from 'react';

/** Elements that use the space bar, arrows or letters themselves. */
const OWN_KEYS =
  'button, input, select, textarea, a[href], [contenteditable], [role="slider"], [role="grid"], [role="group"][tabindex]';
const TEXT = 'input:not([type="checkbox"], [type="range"], [type="color"]), textarea, select';

export type Shortcuts = Record<string, () => void>;

/** Single keys for the whole page. `keys` maps `KeyboardEvent.key`, letters in lower case, to actions. */
export function useShortcuts(keys: Shortcuts): void {
  const latest = useRef(keys);
  useEffect(() => {
    latest.current = keys;
  });
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey) return;
      // Many keyboards of a Mac have the brackets behind Option.
      if (event.altKey && !['[', ']'].includes(event.key)) return;
      const target = event.target as Element;
      if (target.closest?.(TEXT) || (event.key === ' ' && target.closest?.(OWN_KEYS))) return;
      // An open menu or dialog comes first; Escape closes it.
      if (document.querySelector(':popover-open, dialog[open]')) return;
      const action = latest.current[event.key.length === 1 ? event.key.toLowerCase() : event.key];
      if (!action) return;
      event.preventDefault();
      action();
    };
    // A button that was clicked would keep the focus, and the space bar would press it again instead of playing.
    // `detail` is 0 for a button pressed with the keyboard: there the focus has to stay.
    const release = (event: MouseEvent) => {
      const button = (event.target as Element).closest?.('button');
      if (event.detail > 0 && button && button === document.activeElement) button.blur();
    };
    document.addEventListener('keydown', listener);
    document.addEventListener('click', release);
    return () => {
      document.removeEventListener('keydown', listener);
      document.removeEventListener('click', release);
    };
  }, []);
}
