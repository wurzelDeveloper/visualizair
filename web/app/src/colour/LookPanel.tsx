import { useEffect, useId, useMemo, useState } from 'react';
import type { OpenDataset, StyleOverrides, TrackColor, TrackOpacity } from '@visualizair/sdk';
import { labelsName, labelsPart, trackLook } from '@visualizair/sdk';
import { availableColumns } from '../flights/columns';
import { columnLabel } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { useLabels } from '../labels/useLabels';
import { canColour } from '../labels/words';
import { Slider } from '../ui/controls';

const VARIABLES = {
  altitude: 'Altitude',
  speed: 'Ground speed',
  vertical_rate: 'Vertical rate',
  time: 'Time',
};
/** Columns that would give almost every flight its own colour, or say the same as another one. */
const USELESS = [
  'flight_id',
  'track_key',
  'icao24',
  'callsign',
  'callsigns',
  'registration',
  'source_flight',
];
const FAINTEST = 0.01;

/** Colour, width and opacity of the tracks. A change is kept in the view and leaves the style file alone. */
export function LookPanel({ current }: { current: OpenDataset }) {
  const viewer = useViewer();
  const overrides = useStateKey('style');
  const id = useId();
  const { flights } = current;
  const columns = useMemo(
    // A column with the name of a variable cannot be meant: `by` is the variable then.
    () => availableColumns(flights).filter((key) => !USELESS.includes(key) && !(key in VARIABLES)),
    [flights],
  );
  const { sets, set } = useLabels();
  const { style } = viewer;
  if (!style) return null;
  const look = trackLook(style[viewer.mode], overrides);
  const by = typeof look.color === 'string' ? '' : look.color.by;

  // Those of the set that this page works with, and the one that a saved view brought.
  const labels = sets.flatMap((other) =>
    other.columns
      .filter(canColour)
      .map(({ id: column, title, hidden }) => ({
        name: labelsName({ set: other.name, column }),
        title: other === set ? title : `${title} (${other.title})`,
        isOffered: other === set && !hidden,
      }))
      .filter(({ name, isOffered }) => isOffered || name === by),
  );
  const isKnown =
    by === '' || by in VARIABLES || columns.includes(by) || labels.some(({ name }) => name === by);

  const change = (patch: StyleOverrides) => viewer.store.set({ style: { ...overrides, ...patch } });
  const chooseColor = (choice: string) => {
    const fromFile = style[viewer.mode].tracks.color;
    // The style file may bring colours for the values of its own column. Going back to it means using them.
    if (typeof fromFile !== 'string' && fromFile.by === choice) {
      const { color: _color, ...rest } = overrides;
      return viewer.store.set({ style: rest });
    }
    const color: TrackColor = choice === '' ? cssColor(viewer.mode) : { by: choice };
    change({ color });
  };
  return (
    <>
      <h3>Tracks</h3>
      <div className="field">
        <label htmlFor={id}>Colour by</label>
        <select id={id} value={by} onChange={(event) => chooseColor(event.target.value)}>
          <option value="">One colour</option>
          <optgroup label="Along the track">
            {Object.entries(VARIABLES).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </optgroup>
          <optgroup label="Per flight">
            {columns.map((key) => (
              <option key={key} value={key}>
                {columnLabel(key)}
              </option>
            ))}
            {!isKnown && <option value={by}>{labelsPart(by) ? 'Labels that are not here' : by}</option>}
          </optgroup>
          {labels.length > 0 && (
            <optgroup label="Labels">
              {labels.map(({ name, title }) => (
                <option key={name} value={name}>
                  {title}
                </option>
              ))}
            </optgroup>
          )}
        </select>
        {typeof look.color === 'string' && (
          <input
            type="color"
            aria-label="Colour of the tracks"
            value={look.color}
            onChange={(event) => change({ color: event.target.value })}
          />
        )}
      </div>
      <Slider
        label="Width"
        min={0.5}
        max={6}
        step={0.25}
        value={look.width}
        text={`${look.width} px`}
        onChange={(width) => change({ width })}
      />
      <Opacity value={look.opacity} onChange={(opacity) => change({ opacity })} />
      <p className="look-reset">
        <button
          type="button"
          className="quiet"
          disabled={Object.keys(overrides).length === 0}
          onClick={() => viewer.store.set({ style: {} })}
        >
          Back to the style file
        </button>
      </p>
    </>
  );
}

/** Automatic or fixed. The slider shows the automatic value too, and moving it switches that off. */
function Opacity({ value, onChange }: { value: TrackOpacity; onChange: (value: TrackOpacity) => void }) {
  const viewer = useViewer();
  const isAuto = value === 'auto';
  const [shown, setShown] = useState(viewer.opacity);
  useEffect(() => {
    if (!isAuto) return;
    const read = () => setShown(viewer.opacity);
    read();
    // It follows the number of flights softly, for which there is no event.
    const timer = setInterval(read, 200);
    return () => clearInterval(timer);
  }, [viewer, isAuto]);
  const opacity = isAuto ? shown : value;
  return (
    <>
      <Slider
        label="Opacity"
        min={0}
        max={100}
        step={1}
        // Tracks lie in many layers, so the difference between 2 and 4 % matters more than between 60 and 80 %.
        value={Math.round((Math.log(Math.max(opacity, FAINTEST) / FAINTEST) / Math.log(1 / FAINTEST)) * 100)}
        text={`${percent(opacity)} %`}
        onChange={(share) => onChange(Number((FAINTEST ** (1 - share / 100)).toFixed(3)))}
      />
      <label className="check" title="Stronger the fewer flights are on the map">
        <input
          type="checkbox"
          checked={isAuto}
          onChange={(event) => onChange(event.target.checked ? 'auto' : Number(shown.toFixed(3)))}
        />
        Opacity follows the number of flights
      </label>
    </>
  );
}

const percent = (opacity: number) =>
  opacity < 0.1 ? Number((opacity * 100).toFixed(1)) : Math.round(opacity * 100);

/** A first colour that is visible on the map: the accent of the page. */
function cssColor(mode: 'dark' | 'light'): string {
  const accent = getComputedStyle(document.documentElement).getPropertyValue('--vz-accent').trim();
  return /^#[0-9a-f]{6}$/i.test(accent) ? accent : mode === 'dark' ? '#4aa3ff' : '#1f6fd0';
}
