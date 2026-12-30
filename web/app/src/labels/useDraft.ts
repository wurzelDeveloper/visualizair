import { useEffect, useRef, useState, type FocusEvent } from 'react';
import { useAskBefore } from './useLabels';

interface DraftOptions<T> {
  /** Gives it away. False if it cannot be read, and then it stays. */
  give: (draft: T) => boolean;
  /** Only a button gives it, and never the end of the field. */
  isByButton: boolean;
  /** It could not be given, and its field goes away. */
  onLost?: (draft: T) => void;
}

export type Draft<T> = ReturnType<typeof useDraft<T>>;

/**
 * What somebody has begun to say. Nobody but them can know when it is complete: they say so, leave the field, or go on to
 * another flight. Until then nothing is saved, and what others said stays hidden.
 */
export function useDraft<T>({ give, isByButton, onLost }: DraftOptions<T>) {
  const [draft, setDraft] = useState<T | null>(null);
  const finish = (): void => {
    if (draft !== null && give(draft)) setDraft(null);
  };
  const latest = useRef(() => undefined as void);
  useEffect(() => {
    latest.current = () => {
      if (draft !== null && !isByButton && !give(draft)) onLost?.(draft);
    };
  });
  useEffect(() => () => latest.current(), []);
  useAskBefore(draft !== null && !isByButton);
  return {
    ...{ draft, setDraft, finish },
    /** For the element around the whole field. */
    onBlur: (event: FocusEvent<HTMLElement>): void => {
      if (isByButton || event.currentTarget.contains(event.relatedTarget)) return;
      // Somebody looks something up in another window. The field still has the focus of this one.
      if (document.activeElement === event.target) return;
      finish();
    },
  };
}
