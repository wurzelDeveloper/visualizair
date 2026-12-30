import { useEffect, useMemo, useRef, useState } from 'react';
import type { FlightDetail, OpenDataset } from '@visualizair/sdk';
import {
  columnLabel,
  count,
  feet,
  flightName,
  formatValue,
  LOW_FT,
  reasonSentence,
  type Value,
} from '../format';
import { useInset, useSelect, useStateKey, useViewer } from '../hooks';
import { CardLabels } from '../labels/CardLabels';
import { clock, dayName, duration, startOfDay } from '../time';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { FlightChart } from './FlightChart';
import { lowEnds, toCsv, trackSeries, type TrackSeries } from './track';
import './details.css';

interface DetailsProps {
  current: OpenDataset;
  onNotice: (text: string) => void;
  /** Opens the panel with the label sets. */
  onLabels: () => void;
}

/** Everything about the flight selected last. */
export function Details({ current, onNotice, onLabels }: DetailsProps) {
  const viewer = useViewer();
  const selection = useStateKey('selection');
  const [shown, setShown] = useState(selection.at(-1));
  // A new selection shows its last flight; the arrows go through the others.
  useEffect(() => setShown(selection.at(-1)), [selection]);
  const id = shown !== undefined && selection.includes(shown) ? shown : selection.at(-1);
  const { flights } = current;
  const index = id === undefined ? -1 : flights.indexOf(id);
  const loaded = useDetail(id);
  const { detail } = loaded;
  const lineGap = lineGapOf(current);
  const series = useMemo(() => (detail ? trackSeries(detail, lineGap) : null), [detail, lineGap]);
  const low = useMemo(() => (series ? lowEnds(series, LOW_FT) : null), [series]);
  const start = index < 0 ? 0 : (flights.value('start', index) as number);
  const end = index < 0 ? 0 : (flights.value('end', index) as number);
  const isOutside = useSelect(
    'timeWindow',
    ({ timeWindow, cursor }) => cursor === null && (start > timeWindow[1] || end < timeWindow[0]),
  );

  const panel = useRef<HTMLElement>(null);
  // "Go to" should bring the flight beside this panel and not under it.
  useInset('right', panel);

  if (id === undefined || index < 0) return null;
  const value = (column: string): Value => flights.value(column, index);
  const position = selection.indexOf(id);
  const turn = (by: number) => setShown(selection[(position + by + selection.length) % selection.length]);
  const name = flightName(flights, id);

  const showItsTime = () => {
    const period = current.detail;
    viewer.store.set({
      timeWindow: [Math.max(period.start, start), Math.min(period.end, end)],
      cursor: null,
    });
  };
  const copy = async (detail: FlightDetail) => {
    try {
      await navigator.clipboard.writeText(toCsv(detail));
      onNotice(`Copied ${count(detail.length)} points as CSV.`);
    } catch {
      onNotice('The browser did not allow copying. Click into the page and try again.');
    }
  };

  return (
    <aside className="details" ref={panel} aria-label="Selected flight">
      {selection.length > 1 && (
        <div className="selection-steps">
          <span>
            {count(position + 1)} of {count(selection.length)} selected
          </span>
          <IconButton icon="left" label="Previous selected flight" onClick={() => turn(-1)} />
          <IconButton icon="right" label="Next selected flight" onClick={() => turn(1)} />
        </div>
      )}
      <div className="strip">
        <div className="strip-name">
          <h2>{name}</h2>
          <IconButton
            icon="close"
            label="Clear the selection"
            shortcut="Escape"
            onClick={() => viewer.store.set({ selection: [] })}
          />
        </div>
        <dl className="strip-row">
          <Cell label="Type" value={value('typecode')} />
          <Cell label="Registration" value={value('registration')} />
          <Cell label="Address" value={value('icao24')} />
        </dl>
        {(value('origin') !== null || value('destination') !== null) && (
          <dl className="strip-row">
            <Cell label="Origin" value={value('origin')} />
            <Cell label="Destination" value={value('destination')} />
          </dl>
        )}
        <dl className="strip-row times">
          <Moment
            label="Start"
            time={start}
            reason={reasonSentence('start', value('start_reason'), low?.start)}
          />
          <Moment
            label="End"
            time={end}
            nextDay={startOfDay(end) !== startOfDay(start)}
            reason={reasonSentence('end', value('end_reason'), low?.end)}
          />
        </dl>
      </div>

      <div className="scroll">
        <div className="actions">
          <button type="button" onClick={() => viewer.flyToFlight(id)}>
            <Icon name="target" />
            Go to
          </button>
          <button type="button" title="Set the time window to this flight" onClick={showItsTime}>
            <Icon name="clock" />
            Its time
          </button>
          <button
            type="button"
            disabled={!loaded.detail}
            title="Copy all points with all columns"
            onClick={() => loaded.detail && void copy(loaded.detail)}
          >
            <Icon name="copy" />
            Copy CSV
          </button>
        </div>
        {isOutside && (
          <p className="outside-window">
            Not on the map now: this flight is outside the time window. “Its time” shows it.
          </p>
        )}

        <TrackPart {...loaded} series={series} />

        <dl className="facts">
          <Fact label="Duration">{duration(end - start)}</Fact>
          <Fact label="Distance">{unit(value('distance_km'), (km) => `${count(km)} km`)}</Fact>
          <Fact label="Altitudes">
            {altitudes(value('altitude_min_m'), value('altitude_max_m')) ?? 'not known'}
          </Fact>
          <Fact label="Box">{box(['west', 'south', 'east', 'north'].map((side) => value(side)))}</Fact>
          <Fact label="Kind">{formatValue('kind', value('kind'))}</Fact>
          <Fact label="Points">{unit(value('n_points_raw'), count)}</Fact>
          {Number(value('callsigns')) > 1 && <Fact label="Callsigns used">{String(value('callsigns'))}</Fact>}
          {current.detail.extraFlightColumns.map((column) => (
            <Fact key={column} label={columnLabel(column)}>
              {formatValue(column, value(column), true, flights.kind(column)) || 'no value'}
            </Fact>
          ))}
        </dl>
      </div>
      <CardLabels current={current} flight={id} selection={selection} onPanel={onLabels} />
    </aside>
  );
}

/** The option of the import: a longer hole in the reception is not drawn as a line. */
function lineGapOf({ detail }: OpenDataset): number | undefined {
  const options = detail.manifest.options as { line_gap_s?: unknown } | undefined;
  return typeof options?.line_gap_s === 'number' ? options.line_gap_s : undefined;
}

function TrackPart({ detail, series, error, retry }: Loaded & { series: TrackSeries | null }) {
  if (error)
    return (
      <p className="chart-problem" role="alert">
        {error}{' '}
        <button type="button" className="quiet" onClick={retry}>
          Try again
        </button>
      </p>
    );
  if (!detail || !series)
    return <div className="chart-waiting" role="status" aria-label="Loading the points" />;
  if (detail.length === 0) return <p className="chart-problem">This flight has no points.</p>;
  return <FlightChart detail={detail} series={series} />;
}

interface Loaded {
  detail: FlightDetail | null;
  error: string | null;
  retry: () => void;
}

function useDetail(id: number | undefined): Loaded {
  const viewer = useViewer();
  const [loaded, setLoaded] = useState<{ id?: number; detail: FlightDetail | null; error: string | null }>({
    detail: null,
    error: null,
  });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (id === undefined) return;
    let wanted = true;
    viewer.detail(id).then(
      (detail) => wanted && setLoaded({ id, detail, error: null }),
      (error: unknown) =>
        wanted &&
        setLoaded({ id, detail: null, error: error instanceof Error ? error.message : String(error) }),
    );
    return () => {
      wanted = false;
    };
  }, [viewer, id, attempt]);
  // What belongs to the flight before must not appear under the name of the new one.
  const fits = loaded.id === id;
  return {
    detail: fits ? loaded.detail : null,
    error: fits ? loaded.error : null,
    retry: () => {
      setLoaded({ detail: null, error: null });
      setAttempt(attempt + 1);
    },
  };
}

function Cell({ label, value }: { label: string; value: Value }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className={value === null ? 'absent' : undefined}>{value === null ? 'unknown' : String(value)}</dd>
    </div>
  );
}

function Moment(props: { label: string; time: number; reason: string; nextDay?: boolean }) {
  const { label, time, reason, nextDay = true } = props;
  return (
    <div>
      <dt>
        {label}
        {nextDay && `, ${dayName(time, true)}`}
      </dt>
      <dd>
        {clock(time)} <span className="unit">UTC</span>
      </dd>
      <dd className="reason">{reason}</dd>
    </div>
  );
}

function Fact({ label, children }: { label: string; children: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

const unit = (value: Value, text: (value: number) => string) =>
  typeof value === 'number' ? text(value) : 'not known';

function altitudes(low: Value, high: Value): string | null {
  if (typeof low !== 'number' || typeof high !== 'number') return null;
  return `${feet(low)} to ${feet(high)} ft`;
}

function box(sides: Value[]): string {
  const [west, south, east, north] = sides;
  if ([west, south, east, north].some((side) => typeof side !== 'number')) return 'not known';
  const degrees = (value: Value, plus: string, minus: string) =>
    `${Math.abs(value as number).toFixed(2)}° ${(value as number) < 0 ? minus : plus}`;
  return (
    `${degrees(south!, 'N', 'S')} to ${degrees(north!, 'N', 'S')}, ` +
    `${degrees(west!, 'E', 'W')} to ${degrees(east!, 'E', 'W')}`
  );
}
