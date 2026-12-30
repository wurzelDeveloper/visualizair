import type { LabelColumnInfo, LabelContent, LabelKind, LabelSetInfo } from '@visualizair/sdk';
import { number, plural } from '../format';

export const KINDS: Record<LabelKind, string> = {
  choice: 'One of several values',
  choices: 'Several values at once',
  yesno: 'Yes or no',
  number: 'A number',
  text: 'A text',
};

/** Colours are only for values that somebody can compare at a glance. */
export const canColour = ({ kind }: Pick<LabelColumnInfo, 'kind'>): boolean =>
  kind === 'choice' || kind === 'yesno' || kind === 'number';

/** What a label says, with the titles of the values and never with their ids. */
export function contentText(
  { values, ordered, unit }: Pick<LabelColumnInfo, 'values' | 'ordered' | 'unit'>,
  content: LabelContent,
): string {
  if (content === null) return 'No label';
  if (typeof content === 'boolean') return content ? 'Yes' : 'No';
  if (typeof content === 'number') return `${number(content)}${unit ? ` ${unit}` : ''}`;
  const title = (id: string) => values.find((value) => value.id === id)?.title ?? id;
  return Array.isArray(content) ? content.map(title).join(ordered ? ' → ' : ', ') : title(content);
}

/** Two contents that say the same. Without an order, that of the ids says nothing. */
export function saysSame(ordered: boolean, a: LabelContent, b: LabelContent): boolean {
  const key = (content: LabelContent) =>
    JSON.stringify(Array.isArray(content) && !ordered ? [...content].sort() : content);
  return key(a) === key(b);
}

/** Why nobody can add anything to this set, or null. */
export const closedText = ({ anonymous, writable }: LabelSetInfo): string | null =>
  anonymous
    ? 'This set comes from an export without names, so nothing can be added to it.'
    : writable
      ? null
      : 'The folder of this set cannot be written, so nothing can be added to it.';

/** As the files want it. Null if it cannot become a short name. */
export function shortName(text: string): string | null {
  const name = text.trim().toLowerCase();
  return /^[a-z0-9-]{1,20}$/.test(name) ? name : null;
}

export const labelsText = (labels: number) => plural(labels, 'label');
