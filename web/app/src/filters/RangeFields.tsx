import type { ColumnCondition } from '@visualizair/sdk';
import { moment, type Kind } from '../format';
import { parseTime } from '../time';
import { NumberField } from '../ui/NumberField';
import { sorted } from './AltitudeBand';

interface RangeFieldsProps {
  label: string;
  unit: string;
  /** Shown = stored × factor. */
  factor?: number;
  kind: Kind;
  condition: ColumnCondition | undefined;
  /** For a time without a date: the day that is meant. */
  day: number;
  onChange: (condition: ColumnCondition | null) => void;
}

/** The limits of a column of numbers or moments, to type in. */
export function RangeFields({ label, unit, factor = 1, kind, condition, day, onChange }: RangeFieldsProps) {
  const read = (side: 'min' | 'max') => {
    const value = condition && !('in' in condition || 'match' in condition) ? condition[side] : undefined;
    if (value === undefined) return null;
    return kind ? value : Math.round(value * factor * 100) / 100;
  };
  const [min, max] = [read('min'), read('max')];
  const set = (next: [number | null, number | null]) => {
    const [low, high] = sorted(next);
    const range: ColumnCondition = {
      ...(low !== null && { min: low / factor }),
      ...(high !== null && { max: high / factor }),
    };
    onChange(low === null && high === null ? null : range);
  };
  const inUnit = kind ? ', UTC' : unit ? ` in ${unit}` : '';
  const asMoment = (asEnd: boolean) =>
    kind && {
      show: (value: number) => moment(value, kind),
      // A date as the end of a range of dates is that date itself, but of a range of times it is its last moment.
      read: (text: string) => parseTime(text, day, asEnd && kind === 'time'),
    };
  return (
    <div role="group" aria-label={label} className={kind ? 'moments' : undefined}>
      <span className="name">{label}</span>
      <NumberField
        label={`${label}, at least${inUnit}`}
        value={min}
        placeholder="any"
        {...asMoment(false)}
        onChange={(value) => set([value, max])}
      />
      <span>to</span>
      <NumberField
        label={`${label}, at most${inUnit}`}
        value={max}
        placeholder="any"
        {...asMoment(true)}
        onChange={(value) => set([min, value])}
      />
      <span className="unit">{unit}</span>
    </div>
  );
}
