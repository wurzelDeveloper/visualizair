import { useEffect, useRef } from 'react';

/** What can be said, or asked, first in the section. */
const FIRST = '.values button, .values input, .values textarea, select.values, .who input';

/** Puts the focus on the first control of a label column. False if it has none. */
export function focusFirst(place: Element | null | undefined): boolean {
  const first = place?.querySelector<HTMLElement>(FIRST);
  first?.focus();
  return first !== null && first !== undefined;
}

/**
 * For a button that goes away when it is used: whoever works with the keyboard would start again at the top of the page. The
 * function that is returned gets what is to be done with the next picture, when the button is gone.
 */
export function useFocusAfter(): (focus: () => void) => void {
  const next = useRef<(() => void) | null>(null);
  useEffect(() => {
    next.current?.();
    next.current = null;
  });
  return (focus) => void (next.current = focus);
}

/** Where the focus was before the labels got it. */
let before: HTMLElement | null = null;

/** Puts the focus on the first label of the selected flight, or from there back to where it was, for example in the list. */
export function goToLabels(): void {
  const section = document.querySelector<HTMLElement>('.card-labels');
  if (!section) return;
  const { activeElement } = document;
  if (section.contains(activeElement)) {
    const list = document.querySelector<HTMLElement>('.flight-table [role="grid"]');
    (before?.isConnected ? before : list)?.focus();
    before = null;
    return;
  }
  before = activeElement instanceof HTMLElement && activeElement !== document.body ? activeElement : null;
  if (!focusFirst(section)) section.querySelector<HTMLElement>('button, select')?.focus();
}
