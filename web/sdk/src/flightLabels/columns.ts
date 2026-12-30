import type { AttributeColumn, ListedAttributes } from '../plugin/types.ts';
import type { LabelAgreement, LabelColumnInfo, LabelColumnRef, LabelHow, LabelsAnswer } from './types.ts';

export const OWNER = 'labels';
/** Of a flight that people have judged, but that has no value. */
export const EMPTY = 'People differ or unclear';

/** The name of the table for a label column, in filters, colours and saved views. */
export const labelsName = ({ set, column }: LabelColumnRef): string => `${OWNER}.${set}.${column}`;

/** What `labelsName` was made from. Null if it is the name of something else. */
export function labelsPart(name: string): LabelColumnRef | null {
  const [owner, set, column, ...rest] = name.split('.');
  return owner === OWNER && set && column && rest.length === 0 ? { set, column } : null;
}

export function findLabelColumn(answer: LabelsAnswer | null, name: string): LabelColumnInfo | null {
  const part = labelsPart(name);
  const set = part && answer?.sets.find((other) => other.name === part.set);
  return (set && set.columns.find(({ id }) => id === part.column)) || null;
}

export const AGREEMENTS: Record<LabelAgreement, string> = {
  // Or several, but not more than one of them about exactly this flight.
  one: 'Not checked by a second person',
  agreed: 'Checked by two or more',
  decided: 'Decided',
  rule: 'From a rule',
  differ: 'People differ',
  unclear: 'Unclear',
};

export const HOW: Record<LabelHow, string> = {
  hand: 'By hand',
  check: 'After seeing what others said',
  decision: 'Decision',
  import: 'Imported',
  rule: 'From a rule',
};

/** All columns, also hidden ones: a saved view may use them. A title that several sets have says which one it is. */
export function listedLabels({ sets }: LabelsAnswer): ListedAttributes[] {
  const columns = sets.flatMap((set) => set.columns.map((column) => ({ set, column })));
  const count = new Map<string, number>();
  for (const { column } of columns) count.set(column.title, (count.get(column.title) ?? 0) + 1);
  return columns.map(({ set, column }) => ({
    ...{ id: `${set.name}.${column.id}`, name: labelsName({ set: set.name, column: column.id }) },
    ...{ plugin: OWNER, description: column.description, labels: true },
    title: count.get(column.title)! > 1 ? `${column.title} (${set.title})` : column.title,
  }));
}

/** The columns of the table that the server gives for a label column. */
export function tableColumns({ title, kind, unit, values, ordered }: LabelColumnInfo): AttributeColumn[] {
  const plain = { unit: '', decimals: null, hidden: false, event: false };
  const fixed = (names: Record<string, string>) =>
    Object.entries(names).map(([id, text]) => ({ id, title: text, color: null, retired: false }));
  const ofValue = kind === 'number' ? 'number' : kind === 'yesno' ? 'boolean' : 'text';
  return [
    {
      ...{ ...plain, name: 'value', title, unit, kind: ofValue, empty: EMPTY },
      ...((kind === 'choice' || kind === 'choices') && { values }),
    },
    { ...plain, name: 'agreement', title: 'How sure', kind: 'text', values: fixed(AGREEMENTS) },
    { ...plain, name: 'people', title: 'People', kind: 'number' },
    { ...plain, name: 'blind', title: 'People who did not see what others said', kind: 'number' },
    { ...plain, name: 'carried', title: 'From a longer or shorter flight', kind: 'boolean' },
    { ...plain, name: 'how', title: 'Newest label', kind: 'text', values: fixed(HOW) },
    { ...plain, name: 'labelled_at', title: 'Labelled', kind: 'time' },
    { ...plain, name: 'place', title: 'Place in the order', kind: 'number', hidden: !ordered },
  ];
}
