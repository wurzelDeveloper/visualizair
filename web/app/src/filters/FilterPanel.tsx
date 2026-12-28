import { useMemo } from 'react';
import type { OpenDataset } from '@visualizair/sdk';
import { PluginProblems } from '../analyses/PluginProblems';
import { columnLabel, columnUnit } from '../format';
import { useMoments, useStateKey, useViewer } from '../hooks';
import { KeptFold } from '../ui/Fold';
import { Icon } from '../ui/Icon';
import { AltitudeBand } from './AltitudeBand';
import { AttributeFilter } from './AttributeFilter';
import { filterColumns } from './columnIndex';
import { Facet } from './Facet';
import { setCondition, setFilter } from './filterState';
import { RangeFields } from './RangeFields';
import { useAttributes } from './useAttributes';
import { WeekdayTime } from './WeekdayTime';
import './filters.css';

export function FilterPanel({ current, onDraw }: { current: OpenDataset; onDraw: () => void }) {
  const { categories, ranges } = useMemo(
    () => filterColumns(current.flights, current.detail.extraFlightColumns),
    [current.flights, current.detail],
  );
  const attributes = useAttributes();
  const isLimited = useMoments() !== null;
  return (
    <div className="filter-panel scroll">
      <KeptFold name="altitude" title="Altitude band">
        <AltitudeBand current={current} />
      </KeptFold>
      <WeekdayTime current={current} />
      <KeptFold name="area" title="Area">
        <AreaFilter current={current} onDraw={onDraw} />
      </KeptFold>
      {/* A broken plugin takes its filters with it. */}
      <PluginProblems />
      {/* Closed they are one line each, and above the columns of the recording they are found without scrolling. */}
      {attributes.list.map((info) => (
        <AttributeFilter key={info.name} current={current} info={info} />
      ))}
      {isLimited && categories.length > 0 && (
        <p className="hint of-all-times">
          The numbers below count flights at any time, not only at the chosen times.
        </p>
      )}
      {categories.map((column) => (
        <Facet key={column} current={current} column={column} />
      ))}
      {ranges.length > 0 && (
        <KeptFold name="numbers" title="Numbers">
          <div className="number-ranges">
            {ranges.map((column) => (
              <NumberRange key={column} current={current} column={column} />
            ))}
          </div>
        </KeptFold>
      )}
    </div>
  );
}

function AreaFilter({ current, onDraw }: { current: OpenDataset; onDraw: () => void }) {
  const viewer = useViewer();
  const { area } = useStateKey('filter');
  return (
    <div className="area-filter">
      <button type="button" onClick={onDraw}>
        <Icon name="polygon" />
        {area && 'polygon' in area ? 'Draw again' : 'Draw on the map'}
      </button>
      {area && (
        <button type="button" className="quiet" onClick={() => setFilter(viewer, { area: null })}>
          Remove area
        </button>
      )}
      <p className="hint">
        {area && current.searching
          ? 'Looking for the flights…'
          : area && current.areaProblem !== null
            ? `The flights in the area are not known, so this filter hides nothing. ${current.areaProblem}`
            : area && 'airspace' in area
              ? `Flights stay that are inside ${area.airspace.name}, between its limits, within time window and altitude band.`
              : 'Flights stay that cross it within time window and altitude band.'}
      </p>
    </div>
  );
}

function NumberRange({ current, column }: { current: OpenDataset; column: string }) {
  const viewer = useViewer();
  return (
    <RangeFields
      {...columnUnit(column)}
      label={columnLabel(column)}
      kind={current.flights.kind(column)}
      condition={useStateKey('filter').columns[column]}
      day={current.detail.start}
      onChange={(condition) => setCondition(viewer, column, condition)}
    />
  );
}
