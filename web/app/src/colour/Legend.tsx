import { useMemo, useState } from 'react';
import { labelsPart, type LegendEntry, type LegendModel, type OpenDataset } from '@visualizair/sdk';
import { useAnalyses } from '../analyses/hooks';
import { trackColours } from '../analyses/legends';
import { categoryLabel, columnLabel, count } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { LookPanel } from './LookPanel';
import './colour.css';

const SHORT = 8;

/** What the colours on the map mean. Its button opens the controls for them. */
export function Legend({ model, current }: { model: LegendModel; current: OpenDataset }) {
  const viewer = useViewer();
  const overrides = useStateKey('style');
  const showTracks = useStateKey('showTracks');
  const colouredBy = trackColours(useAnalyses());
  const changed = Object.keys(overrides).length > 0;
  // Columns of the engine get the same words as in the filters.
  const isLabel = model.by !== null && labelsPart(model.by) !== null;
  const column = !isLabel && model.by !== null && !model.unit && !model.ramp ? model.by : null;
  const eye = (
    <IconButton
      icon={showTracks ? 'eye' : 'eyeOff'}
      label={showTracks ? 'Hide all tracks' : 'Show the tracks'}
      shortcut="T"
      className="eye"
      aria-pressed={showTracks}
      onClick={() => viewer.store.set({ showTracks: !showTracks })}
    />
  );
  if (!showTracks)
    return (
      <section className="legend" aria-label="Legend">
        <header>
          {eye}
          <h2 className="hint">Tracks are hidden</h2>
        </header>
      </section>
    );
  return (
    <section className="legend" aria-label="Legend">
      <header>
        {eye}
        <h2>
          {colouredBy !== null
            ? `Coloured by ${colouredBy}`
            : column
              ? columnLabel(column)
              : model.by && current.flights.column(model.by)
                ? columnLabel(model.by)
                : model.title}
          {colouredBy === null && model.unit && <span className="unit"> {model.unit}</span>}
        </h2>
        <Popover
          label="Change colours and lines"
          button={
            <>
              Change
              {changed && <span className="changed" title="Differs from the style file" />}
            </>
          }
          buttonClass="quiet"
          align="end"
          side="above"
          beside=".legend"
          className="look-panel"
        >
          {() => <LookPanel current={current} />}
        </Popover>
      </header>
      {colouredBy === null && (
        <>
          {model.ramp && <Ramp ramp={model.ramp} />}
          <Entries entries={model.entries} label={(text) => (column ? categoryLabel(column, text) : text)} />
          {model.missing && (
            <ul className="entries">
              <Entry entry={model.missing} />
            </ul>
          )}
        </>
      )}
      {colouredBy === null && model.rules.length > 0 && (
        <>
          <h3>Rules of the style file</h3>
          <Entries entries={model.rules} label={(text) => text} />
        </>
      )}
    </section>
  );
}

export function Ramp({ ramp }: { ramp: NonNullable<LegendModel['ramp']> }) {
  const image = useMemo(() => {
    const stops = Array.from(
      { length: 33 },
      (_, i) => ramp.colors[Math.round((i / 32) * (ramp.colors.length - 1))],
    );
    return `linear-gradient(to right, ${stops.join(', ')})`;
  }, [ramp]);
  return (
    <div className="ramp">
      <div className="ramp-bar" style={{ backgroundImage: image }} />
      <ol>
        {ramp.ticks.map((tick) => (
          <li
            key={tick.at}
            style={{ left: `${tick.at * 100}%` }}
            data-edge={
              tick.label.length < 7 ? undefined : tick.at < 0.1 ? 'first' : tick.at > 0.9 ? 'last' : undefined
            }
          >
            {tick.label}
          </li>
        ))}
      </ol>
    </div>
  );
}

export function Entries({ entries, label }: { entries: LegendEntry[]; label: (text: string) => string }) {
  const [open, setOpen] = useState(false);
  if (entries.length === 0) return null;
  const many = entries.length > SHORT + 1;
  return (
    <>
      <ul className="entries">
        {(many && !open ? entries.slice(0, SHORT) : entries).map((entry, i) => (
          <Entry key={i} entry={{ ...entry, label: label(entry.label) }} />
        ))}
      </ul>
      {many && (
        <button type="button" className="quiet more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Show fewer' : `${entries.length - SHORT} more`}
        </button>
      )}
    </>
  );
}

export function Entry({ entry }: { entry: LegendEntry }) {
  return (
    <li>
      {entry.color ? (
        <span className="swatch" style={{ background: entry.color }} />
      ) : (
        <span className="swatch none">{entry.hidden && <Icon name="close" />}</span>
      )}
      <span className="name" title={entry.label}>
        {entry.label}
      </span>
      {entry.hidden && <span className="hint">hidden</span>}
      {entry.count !== null && !entry.hidden && <span className="count">{count(entry.count)}</span>}
    </li>
  );
}
