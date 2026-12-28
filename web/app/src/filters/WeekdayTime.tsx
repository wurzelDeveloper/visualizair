import { useId, useState } from 'react';
import { type OpenDataset, type RecurringTime, zoneName } from '@visualizair/sdk';
import { useSetting, useStateKey, useViewer } from '../hooks';
import { HOUR } from '../time';
import { KeptFold } from '../ui/Fold';
import { NumberField } from '../ui/NumberField';
import {
  DAYS,
  daysText,
  hasOneDay,
  hoursText,
  readHours,
  recurringText,
  simplified,
  WEEKDAYS,
  WEEKEND,
} from './recurring';

const MORNING = { from: 6 * HOUR, to: 9 * HOUR };
const NIGHT = { from: 22 * HOUR, to: 6 * HOUR };

/** What is asked for most often. A part that is not named stays as it is. */
const QUICK: { label: string; set: Partial<RecurringTime> }[] = [
  { label: 'Weekdays', set: { days: WEEKDAYS } },
  { label: 'Weekend', set: { days: WEEKEND } },
  { label: 'Weekday mornings', set: { days: WEEKDAYS, ...MORNING } },
  { label: 'Nights', set: { days: null, ...NIGHT } },
];

/** Weekdays and hours that count, again and again. */
export function WeekdayTime({ current }: { current: OpenDataset }) {
  const viewer = useViewer();
  const recurring = useStateKey('recurring');
  // The zone is chosen once, and then holds for the next hours too.
  const [zone, setZone] = useSetting('zone', 'UTC');
  const value: RecurringTime = recurring ?? { days: null, from: null, to: null, zone };
  const set = (patch: Partial<RecurringTime>) =>
    viewer.store.set({ recurring: simplified({ ...value, ...patch }) });
  const oneDay = hasOneDay(current.detail);
  const toggle = (day: number) => {
    const days = value.days ?? [];
    set({ days: days.includes(day) ? days.filter((entry) => entry !== day) : [...days, day].sort() });
  };
  const overMidnight = value.from !== null && value.to !== null && value.from >= value.to;
  return (
    <KeptFold
      name="recurring"
      title={oneDay ? 'Time of day' : 'Weekday and time'}
      summary={recurring && recurringText(recurring)}
      action={
        recurring && (
          <button type="button" className="quiet" onClick={() => viewer.store.set({ recurring: null })}>
            Clear<span className="visually-hidden"> weekday and time</span>
          </button>
        )
      }
    >
      <div className="weekday-time">
        {(!oneDay || value.days !== null) && (
          <div className="segments days" role="group" aria-label="Weekdays">
            {DAYS.map((name, day) => (
              <button
                key={name}
                type="button"
                aria-pressed={value.days?.includes(day) ?? false}
                onClick={() => toggle(day)}
              >
                {name}
              </button>
            ))}
          </div>
        )}
        <div className="day-hours">
          <HourField label="From" value={value.from} placeholder="00:00" onChange={(from) => set({ from })} />
          <span aria-hidden="true">to</span>
          <HourField label="To" value={value.to} placeholder="24:00" onChange={(to) => set({ to })} />
          <Zone
            value={value.zone}
            onChange={(next) => {
              setZone(next);
              if (recurring) set({ zone: next });
            }}
          />
        </div>
        {!oneDay && (
          <div className="quick">
            {QUICK.map(({ label, set: patch }) => (
              <button
                key={label}
                type="button"
                className="quiet"
                title={quickText({ ...value, ...patch })}
                onClick={() => set(patch)}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {recurring && (
          <p className="hint">
            Only positions at these times are shown and counted.
            {overMidnight && value.days && ` ${overnightText(value.days)}`}
          </p>
        )}
      </div>
    </KeptFold>
  );
}

function quickText(value: RecurringTime): string {
  const next = simplified(value);
  return next ? recurringText(next) : '';
}

const overnightText = (days: number[]) =>
  days.length === 1
    ? `The night after ${daysText(days)} goes on until the next morning.`
    : 'The day is the one on which a night begins.';

function HourField(props: {
  label: string;
  value: number | null;
  placeholder: string;
  onChange: (value: number | null) => void;
}) {
  const { label, ...rest } = props;
  return <NumberField {...rest} label={`${label}, time of day`} show={hoursText} read={readHours} />;
}

/** UTC, the zone of this computer, or any other by its name. */
function Zone({ value, onChange }: { value: string; onChange: (zone: string) => void }) {
  const id = useId();
  const own = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState('');
  const [wrong, setWrong] = useState(false);
  const finish = () => {
    const zone = zoneName(text.trim());
    if (text.trim() !== '' && zone === null) return setWrong(true);
    setTyping(false);
    setWrong(false);
    if (zone) onChange(zone);
  };
  if (typing)
    return (
      <span className="zone">
        <input
          type="text"
          list={id}
          // It takes the place of the list from which it was chosen.
          autoFocus
          aria-label="Name of the time zone"
          aria-invalid={wrong}
          placeholder="Europe/Paris"
          title={wrong ? 'No such time zone. Names look like Europe/Paris.' : 'Names look like Europe/Paris'}
          spellCheck={false}
          autoComplete="off"
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            setWrong(false);
          }}
          onBlur={() => !wrong && finish()}
          onKeyDown={(event) => {
            if (event.key === 'Enter') finish();
            if (event.key === 'Escape') {
              setTyping(false);
              setWrong(false);
            }
          }}
        />
        <datalist id={id}>
          {Intl.supportedValuesOf('timeZone').map((zone) => (
            <option key={zone} value={zone} />
          ))}
        </datalist>
      </span>
    );
  return (
    <select
      className="zone"
      aria-label="Time zone"
      title={value}
      value={value}
      onChange={(event) => {
        if (event.target.value === '') {
          setText('');
          setTyping(true);
        } else onChange(event.target.value);
      }}
    >
      {[...new Set(['UTC', own, value])].map((zone) => (
        <option key={zone} value={zone}>
          {zone.replaceAll('_', ' ')}
        </option>
      ))}
      <option value="">Other…</option>
    </select>
  );
}
