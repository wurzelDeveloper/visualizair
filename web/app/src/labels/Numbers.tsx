import { useEffect, useState } from 'react';
import {
  labelsName,
  type FlightFilter,
  type LabelAgreement,
  type LabelColumnInfo,
  type LabelSetInfo,
  type LabelSummary,
  type OpenDataset,
} from '@visualizair/sdk';
import { setAttributes } from '../filters/filterState';
import { useAttributes } from '../filters/useAttributes';
import { count, plural } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { useLabelColors } from './useColors';

/** After others have written, or I have, the numbers of labels without a flight may wait. */
const CALM_MS = 2000;

/** What no table has: labels that meet no flight of this recording. Null if it is not known. */
export function useSummary(
  { id, version: ofRecording }: Pick<OpenDataset['detail'], 'id' | 'version'>,
  { name, version }: LabelSetInfo,
): LabelSummary | null {
  const { flightLabels } = useViewer();
  const [answer, setAnswer] = useState<{ key: string; summary: LabelSummary } | null>(null);
  const key = `${id} ${ofRecording} ${name}`;
  const isFirst = answer?.key !== key;
  useEffect(() => {
    const controller = new AbortController();
    const ask = () =>
      flightLabels.summary(name, controller.signal).then(
        (summary) => setAnswer({ key, summary }),
        // Nobody misses it: the other numbers are there.
        () => undefined,
      );
    const timer = setTimeout(() => void ask(), isFirst ? 0 : CALM_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [flightLabels, key, name, version]);
  return isFirst ? null : answer!.summary;
}

type Conditions = FlightFilter['attributes'][string];

interface ColumnNumbersProps {
  current: OpenDataset;
  set: LabelSetInfo;
  column: LabelColumnInfo;
  summary: LabelSummary['columns'][number] | null;
}

/** How far the work in one column is, for the whole recording. Each number can be used as a filter. */
export function ColumnNumbers({ current, set, column, summary }: ColumnNumbersProps) {
  const viewer = useViewer();
  const attributes = useAttributes();
  const filter = useStateKey('filter');
  const colors = useLabelColors(column);
  const name = labelsName({ set: set.name, column: column.id });
  const { status, error, table } = attributes.state(name);
  useEffect(() => {
    if (status === 'off') attributes.load(name).catch(() => undefined);
  }, [attributes, name, status]);
  if (error)
    return (
      <p className="mistake" role="alert">
        {error.message}{' '}
        <button
          type="button"
          className="quiet"
          onClick={() => void attributes.load(name).catch(() => undefined)}
        >
          Try again
        </button>
      </p>
    );
  if (!table) return <p className="hint">Counting…</p>;

  const all = current.flights.length;
  const { values } = table.coded('agreement');
  const counts = table.counts('agreement', {}, null);
  const of = (...wanted: LabelAgreement[]) =>
    wanted.reduce((sum, agreement) => sum + (counts[values.indexOf(agreement)] ?? 0), 0);
  const only = (...wanted: LabelAgreement[]): Conditions => ({ columns: { agreement: { in: wanted } } });
  const settled = table.flights - of('differ', 'unclear', 'rule');
  const lines: { title: string; flights: number; conditions: Conditions; always?: boolean }[] = [
    { title: 'labelled', flights: settled, conditions: only('one', 'agreed', 'decided'), always: true },
    { title: 'without a label', flights: all - table.flights, conditions: { none: true }, always: true },
    { title: 'checked', flights: of('agreed', 'decided'), conditions: only('agreed', 'decided') },
    { title: 'where people differ', flights: of('differ'), conditions: only('differ') },
    { title: 'unclear', flights: of('unclear'), conditions: only('unclear') },
    { title: 'only from a rule', flights: of('rule'), conditions: only('rule') },
  ];
  const active = JSON.stringify(filter.attributes[name]);
  return (
    <>
      <span
        className="work-done"
        role="img"
        aria-label={`${count(settled)} of ${count(all)} flights have a label`}
      >
        <span style={{ transform: `scaleX(${all > 0 ? settled / all : 0})` }} />
      </span>
      <ul className="numbers">
        {lines
          .filter(({ flights, always }) => always || flights > 0)
          .map(({ title, flights, conditions }) => {
            const isOn = active === JSON.stringify(conditions);
            return (
              <li key={title}>
                <button
                  type="button"
                  className="quiet"
                  aria-pressed={isOn}
                  title={isOn ? 'Show all flights again' : 'Show only these flights'}
                  onClick={() => setAttributes(viewer, name, isOn ? null : conditions)}
                >
                  {count(flights)} {title}
                </button>
              </li>
            );
          })}
      </ul>
      {(column.kind === 'choice' || column.kind === 'choices') && column.values.length > 0 && (
        <p className="value-names">
          {column.values
            .filter(({ retired }) => !retired)
            .map(({ id, title }) => (
              <span key={id}>
                <span className="swatch" style={{ background: colors.get(id) }} />
                {title}
              </span>
            ))}
        </p>
      )}
      {summary && <Homeless summary={summary} />}
    </>
  );
}

/** Labels that cannot be seen on this recording, so that nobody looks for them. */
function Homeless({
  summary: { noFlight, tooLittle, several },
}: {
  summary: LabelSummary['columns'][number];
}) {
  const parts = [
    noFlight > 0 && `${plural(noFlight, 'label')} for flights that are not in this recording`,
    tooLittle > 0 && `${plural(tooLittle, 'label')} for too little of a flight to count`,
    several > 0 && `${plural(several, 'label')} for several flights at once`,
  ].filter((part) => part !== false);
  return parts.length > 0 ? <p className="hint">Also {parts.join(', ')}.</p> : null;
}
