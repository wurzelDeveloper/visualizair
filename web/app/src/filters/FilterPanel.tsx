import { useMemo } from 'react';
import type { ColumnCondition, OpenDataset } from '@visualizair/sdk';
import { columnLabel, columnUnit, moment } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { Section } from '../ui/controls';
import { parseTime } from '../time';
import { Icon } from '../ui/Icon';
import { NumberField } from '../ui/NumberField';
import { AltitudeBand, sorted } from './AltitudeBand';
import { filterColumns } from './columnIndex';
import { Facet } from './Facet';
import { setCondition, setFilter } from './filterState';
import './filters.css';

export function FilterPanel({ current, onDraw }: { current: OpenDataset; onDraw: () => void }) {
  const { categories, ranges } = useMemo(
    () => filterColumns(current.flights, current.detail.extraFlightColumns),
    [current.flights, current.detail],
  );
  return (
    <div className="filter-panel scroll">
      <Section title="Altitude band">
        <AltitudeBand current={current} />
      </Section>
      <Section title="Area">
        <AreaFilter searching={current.searching} onDraw={onDraw} />
      </Section>
      {categories.map((column) => (
        <Facet key={column} current={current} column={column} />
      ))}
      {ranges.length > 0 && (
        <Section title="Numbers">
          <div className="number-ranges">
            {ranges.map((column) => (
              <NumberRange key={column} current={current} column={column} />
            ))}
          </div>
        </Section>
      )}
    </div>
  );
}

function AreaFilter({ searching, onDraw }: { searching: boolean; onDraw: () => void }) {
  const viewer = useViewer();
  const { area } = useStateKey('filter');
  return (
    <div className="area-filter">
      <button type="button" onClick={onDraw}>
        <Icon name="polygon" />
        {area ? 'Draw again' : 'Draw on the map'}
      </button>
      {area && (
        <button type="button" className="quiet" onClick={() => setFilter(viewer, { area: null })}>
          Remove area
        </button>
      )}
      <p className="hint">
        {area && searching
          ? 'Looking for the flights…'
          : 'Flights stay that cross it within time window and altitude band.'}
      </p>
    </div>
  );
}

function NumberRange({ current, column }: { current: OpenDataset; column: string }) {
  const viewer = useViewer();
  const condition = useStateKey('filter').columns[column];
  const { factor, unit } = columnUnit(column);
  const label = columnLabel(column);
  const kind = current.flights.kind(column);
  const read = (side: 'min' | 'max') => {
    const value = condition && !('in' in condition) ? condition[side] : undefined;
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
    setCondition(viewer, column, low === null && high === null ? null : range);
  };
  const inUnit = kind ? ', UTC' : unit ? ` in ${unit}` : '';
  const asMoment = (asEnd: boolean) =>
    kind && {
      show: (value: number) => moment(value, kind),
      // A date as the end of a range of dates is that date itself, but of a range of times it is its last moment.
      read: (text: string) => parseTime(text, current.detail.start, asEnd && kind === 'time'),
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
