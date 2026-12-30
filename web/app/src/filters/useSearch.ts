import { useEffect, useState } from 'react';
import type { Match } from './ValueLine';

/** What is typed to find values. A filter that matches a text is that text, wherever it comes from, and follows it. */
export function useSearch(
  match: Match | undefined,
): [text: string, word: string, type: (text: string) => void] {
  const word = match?.word ?? null;
  const [text, setText] = useState(word ?? '');
  useEffect(() => {
    // Such as from a saved view. Blanks around what is being typed stay.
    if (word !== null && word !== text.trim()) setText(word);
  }, [word]);
  const type = (next: string) => {
    setText(next);
    if (match && word !== null) match.set(next.trim() || null);
  };
  // A view that was written by hand can have blanks around its text, and there they count.
  return [text, word !== null && word.trim() === text.trim() ? word : text.trim(), type];
}
