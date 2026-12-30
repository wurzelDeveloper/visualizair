import { ownerOf, type OpenDataset } from '@visualizair/sdk';
import { PluginProblems } from '../analyses/PluginProblems';
import { useStateKey, useViewer } from '../hooks';
import { LabelFilters } from '../labels/LabelFilters';
import { KeptFold } from '../ui/Fold';
import { Icon } from '../ui/Icon';
import { AltitudeBand } from './AltitudeBand';
import { AttributeFilter } from './AttributeFilter';
import { ColumnFilters } from './ColumnFilters';
import { setFilter } from './filterState';
import { useAttributes } from './useAttributes';
import { WeekdayTime } from './WeekdayTime';
import './filters.css';

export function FilterPanel({ current, onDraw }: { current: OpenDataset; onDraw: () => void }) {
  const attributes = useAttributes();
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
      <LabelFilters current={current} />
      {/* Closed they are one line each, and above the columns of the recording they are found without scrolling. */}
      {attributes.list
        .filter(({ name }) => ownerOf(name) === 'plugin')
        .map((info) => (
          <AttributeFilter key={info.name} current={current} info={info} />
        ))}
      {/* For each recording anew: how many columns it has decides which lists are open at first. */}
      <ColumnFilters key={current.detail.id} current={current} />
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
