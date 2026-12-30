import { useMemo } from 'react';
import type { OpenDataset, Range } from '@visualizair/sdk';
import { count, FT } from '../format';
import { useStateKey, useViewer } from '../hooks';
import { NumberField } from '../ui/NumberField';
import { RangeSlider } from '../ui/RangeSlider';
import { altitudeLevels, STEP_FT, topOf } from './altitudeLevels';
import { passingWithoutBand } from './filterState';

const toFeet = (metres: number | null) => (metres === null ? null : Math.round(metres / FT));
const toMetres = (feet: number | null) => (feet === null ? null : feet * FT);

/** The altitude band in feet, with the number of flights that pass each altitude. */
export function AltitudeBand({ current }: { current: OpenDataset }) {
  const viewer = useViewer();
  const altitude = useStateKey('altitude');
  const filter = useStateKey('filter');
  const { flights } = current;
  const top = useMemo(() => topOf(flights), [flights]);
  const all = useMemo(() => altitudeLevels(flights, null, top / STEP_FT), [flights, top]);
  const filtered = useMemo(
    () => altitudeLevels(flights, passingWithoutBand(current, filter, altitude, viewer), top / STEP_FT),
    [current, flights, filter, altitude, viewer, top],
  );
  const [low, high] = [toFeet(altitude[0]), toFeet(altitude[1])];
  const most = Math.max(1, ...all);

  return (
    <div className="altitude-band">
      <svg
        className="levels"
        viewBox={`0 0 ${all.length} 1`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`Flights that pass each altitude from 0 to ${count(top)} ft`}
      >
        <path className="all" d={bars(all, most)} />
        <path className="filtered" d={bars(filtered, most)} />
        {low !== null && <rect className="outside" x={0} y={0} width={low / STEP_FT} height={1} />}
        {high !== null && high < top && (
          <rect className="outside" x={high / STEP_FT} y={0} width={(top - high) / STEP_FT} height={1} />
        )}
      </svg>
      <BandFields top={top} />
      {(low !== null || high !== null) && (
        <p className="hint">
          Flights that never reach the band are left out. Of the others, the map shows the part inside.
        </p>
      )}
    </div>
  );
}

/** Slider and fields for the two limits. `top`: where the slider ends, in feet. */
export function BandFields({ top }: { top: number }) {
  const viewer = useViewer();
  const altitude = useStateKey('altitude');
  const [low, high] = [toFeet(altitude[0]), toFeet(altitude[1])];
  const set = (next: Range) => viewer.store.set({ altitude: [toMetres(next[0]), toMetres(next[1])] });
  return (
    <>
      <RangeSlider
        label="Altitude"
        max={top}
        step={STEP_FT / 2}
        value={[low, high]}
        text={(value) => `${count(value)} ft`}
        onChange={set}
      />
      <div className="range-fields">
        <NumberField
          label="Lowest altitude in feet"
          value={low}
          placeholder="0"
          onChange={(value) => set(sorted([value, high]))}
        />
        <span>to</span>
        <NumberField
          label="Highest altitude in feet"
          value={high}
          placeholder={count(top)}
          onChange={(value) => set(sorted([low, value]))}
        />
        <span className="unit">ft</span>
      </div>
    </>
  );
}

export function sorted(range: Range): Range {
  const [low, high] = range;
  return low !== null && high !== null && low > high ? [high, low] : range;
}

/** One path for all bars, a hairline apart. */
function bars(levels: Uint32Array, most: number): string {
  let path = '';
  levels.forEach((value, i) => {
    if (value > 0) path += `M${i + 0.06} 1V${1 - Math.max(0.03, value / most)}h.88V1z`;
  });
  return path;
}
