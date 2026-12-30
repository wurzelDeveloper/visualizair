import type {
  LabelAgreement,
  LabelColumnInfo,
  LabelContent,
  LabelEntry,
  LabelWrite,
  ReadLabels,
} from '@visualizair/sdk';
import { saysSame } from './words';

/** Everything that the card shows for one column of the selected flight. */
export interface OfColumn {
  /** What I have said, also if it is still on its way to the disk. Null: nothing, or taken back. */
  mine: LabelContent;
  /** It was given for a longer or shorter flight. */
  isPart: boolean;
  /** Whether my own label is on the disk. What others said is hidden until then. */
  isGiven: boolean;
  /** My last word on it since the page was opened, and the same for a decision. */
  write: LabelWrite | null;
  deciding: LabelWrite | null;
  /** What the others say now, one entry for each label that counts, without rules and decisions. */
  others: LabelEntry[];
  rule: LabelEntry | null;
  decision: LabelEntry | null;
  /** From the server: null if nobody has said anything. */
  agreement: LabelAgreement | null;
  people: number;
  /** Of an unclear one: none of the labels that count is about this very flight. */
  isAllParts: boolean;
  /** For a decision: the different contents that were given, and the ids of the labels that it settles. */
  contents: LabelContent[];
  over: string[];
}

interface Asked {
  column: Pick<LabelColumnInfo, 'id' | 'ordered'>;
  me: string;
  /** What `LabelWrite` says too. In another version of the recording, the number is another flight. */
  of: Pick<LabelWrite, 'dataset' | 'version' | 'set' | 'setId'>;
  flight: number;
}

/** Whether a label was given in this recording, as it is now, and in this set. */
export const isAbout = (write: LabelWrite, of: Asked['of']): boolean =>
  (['dataset', 'version', 'set', 'setId'] as const).every((key) => write[key] === of[key]);

export function ofColumn(read: ReadLabels | null, writes: readonly LabelWrite[], asked: Asked): OfColumn {
  const { column, me, of, flight } = asked;
  const labels = read?.labels.filter((entry) => entry.column === column.id) ?? [];
  const said = labels.filter(({ how }) => how !== 'rule' && how !== 'decision');
  const own = said.filter(({ by }) => by === me);
  // The newest first: a label for this very flight counts before one for a longer or shorter one.
  const last = own.find(({ fit }) => fit === 'exact') ?? own.find(({ counts }) => counts);
  const ours = writes.filter(
    (write) =>
      isAbout(write, of) && write.column === column.id && write.by === me && write.flights.includes(flight),
  );
  const write = ours.findLast(({ over }) => over === undefined) ?? null;
  // Until the answer that has it is there, what was just given is shown.
  const isNewer = write !== null && write.moment > (read?.moment ?? -1);
  const mine = isNewer ? write.value : (last?.value ?? null);
  const counting = said.filter(({ counts }) => counts);
  const contents = counting.reduce<LabelContent[]>(
    (found, { value }) =>
      value === null || found.some((other) => saysSame(column.ordered, other, value))
        ? found
        : [...found, value],
    [],
  );
  const row = read?.rows.find((entry) => entry.column === column.id);
  return {
    ...{ mine, write, deciding: ours.findLast(({ over }) => over !== undefined) ?? null },
    isPart: !isNewer && last?.fit === 'part',
    isGiven: (last?.value ?? null) !== null && !(isNewer && write.value === null),
    others: counting.filter(({ by }) => by !== me),
    rule: labels.find(({ how, counts }) => how === 'rule' && counts) ?? null,
    decision: labels.find(({ how, counts }) => how === 'decision' && counts) ?? null,
    ...{ agreement: row?.agreement ?? null, people: row?.people ?? 0 },
    isAllParts: counting.every(({ fit }) => fit === 'part'),
    ...{ contents, over: counting.map(({ id }) => id) },
  };
}
