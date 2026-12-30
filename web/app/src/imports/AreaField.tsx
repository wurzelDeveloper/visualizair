import { useId } from 'react';
import { NumberField } from '../ui/NumberField';
import type { AreaLimits } from './request';

const SIDES = ['West', 'South', 'East', 'North'];

interface AreaFieldProps {
  label: string;
  area: AreaLimits;
  onChange: (area: AreaLimits) => void;
}

/** A box in degrees, as a line of a form. */
export function AreaField({ label, area, onChange }: AreaFieldProps) {
  const id = useId();
  return (
    <div className="line area" role="group" aria-labelledby={id}>
      <span id={id}>{label}</span>
      {/* Enter ends the typing here. It must not start anything before the number is taken over. */}
      <div onKeyDown={(event) => event.key === 'Enter' && event.preventDefault()}>
        {SIDES.map((side, i) => (
          <NumberField
            key={side}
            label={`${side} in degrees`}
            placeholder={side}
            value={area[i] ?? null}
            onChange={(value) => onChange(area.with(i, value))}
          />
        ))}
      </div>
    </div>
  );
}
