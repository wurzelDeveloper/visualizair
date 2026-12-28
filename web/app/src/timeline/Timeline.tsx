import { useContext, useEffect, useRef, useState } from 'react';
import { LookContext, useCurrent, usePlayback, useViewer } from '../hooks';
import { clock, DAY, dateTime, dayName, duration, HOUR, MINUTE, startOfDay, weekday } from '../time';
import { IconButton, Segments } from '../ui/controls';
import { TimelineView, type TimelineElements } from './TimelineView';
import { chosenWindow, typedTime, WINDOW_KEYS, withSide } from './window';
import './timeline.css';

const SPEEDS = [10, 30, 60, 120, 300, 600];
const TRAILS = [2, 5, 10, 20, 30, 60, 120].map((minutes) => minutes * 60);

export function Timeline() {
  const viewer = useViewer();
  const current = useCurrent();
  const look = useContext(LookContext);
  const [view, setView] = useState<TimelineView | null>(null);
  const [zoomed, setZoomed] = useState(false);
  const plot = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const part = (name: string) => plot.current!.querySelector<HTMLElement>(`[data-part="${name}"]`)!;
    const elements: TimelineElements = {
      plot: plot.current!,
      canvas: canvas.current!,
      before: part('before'),
      after: part('after'),
      body: part('body'),
      start: part('start'),
      end: part('end'),
      trail: part('trail'),
      cursor: part('cursor'),
      readout: part('readout'),
      scale: [part('scale-top'), part('scale-half')],
    };
    const created = new TimelineView(viewer, elements, setZoomed);
    setView(created);
    return () => created.destroy();
  }, [viewer]);

  useEffect(() => view?.setData(current), [view, current]);
  useEffect(() => view?.redraw(), [view, look]);

  return (
    <section className="timeline" aria-label="Timeline">
      <div className="timeline-bar">
        <PlaybackControls />
        <WindowControls onJump={() => view?.reveal()} />
        <span className="spacer" />
        {zoomed && (
          <button type="button" className="quiet" onClick={() => view?.showAll()}>
            Show whole period
          </button>
        )}
      </div>
      <div className="timeline-plot" ref={plot}>
        <canvas
          ref={canvas}
          role="img"
          aria-label="Aircraft in the air over time. The strong part passes the filters, hatching marks hours without data, and times that are left out are pale."
        />
        <div data-part="before" />
        <div data-part="after" />
        <div data-part="body" />
        <div data-part="trail" hidden />
        <div data-part="start" role="slider" tabIndex={0} aria-label="Start of the time window" />
        <div data-part="end" role="slider" tabIndex={0} aria-label="End of the time window" />
        <div data-part="cursor" hidden />
        <div data-part="scale-top" aria-hidden="true" />
        <div data-part="scale-half" aria-hidden="true" />
        <div data-part="readout" hidden />
      </div>
    </section>
  );
}

function PlaybackControls() {
  const { playback } = useViewer();
  const { playing, active, speed, trail } = usePlayback();
  return (
    <div className="group">
      <IconButton
        icon={playing ? 'pause' : 'play'}
        label={playing ? 'Pause' : 'Play'}
        shortcut="Space"
        className="primary"
        onClick={() => (playing ? playback.pause() : playback.play())}
      />
      <IconButton
        icon="stop"
        label="End playback and go back to the time window"
        disabled={!active}
        onClick={() => playback.stop()}
      />
      <select
        aria-label="Speed"
        title="Recorded time per real time"
        value={speed}
        onChange={(event) => (playback.speed = Number(event.target.value))}
      >
        {withValue(SPEEDS, speed).map((value) => (
          <option key={value} value={value}>
            ×{value}
          </option>
        ))}
      </select>
      <select
        aria-label="Length of the trail behind each aircraft"
        title="Length of the trail behind each aircraft"
        value={trail}
        onChange={(event) => (playback.trail = Number(event.target.value))}
      >
        {withValue(TRAILS, trail).map((value) => (
          <option key={value} value={value}>
            {duration(value)} trail
          </option>
        ))}
      </select>
    </div>
  );
}

const withValue = (options: number[], value: number) =>
  options.includes(value) ? options : [...options, value].sort((a, b) => a - b);

type Preset = 'all' | 'day' | 'hour';

function WindowControls({ onJump }: { onJump: () => void }) {
  const viewer = useViewer();
  const current = useCurrent();
  const { active } = usePlayback();
  const preset = usePreset();
  const length = useRef<HTMLSpanElement>(null);
  const start = current?.detail.start ?? 0;
  const end = current?.detail.end ?? 0;

  useEffect(() => {
    const show = (cursor = viewer.store.get().cursor) => {
      length.current!.textContent =
        cursor === null
          ? lengthText(...viewer.store.get().timeWindow)
          : `${end - start > DAY ? `${dayName(cursor)} ` : ''}${clock(cursor)}`;
    };
    show();
    const stops = [
      viewer.store.subscribe(['timeWindow', 'cursor'], () => show()),
      viewer.playback.onTick(show),
    ];
    return () => stops.forEach((stop) => stop());
  }, [viewer, start, end]);

  const setWindow = (from: number, to: number) => {
    viewer.store.set({ timeWindow: [Math.max(start, from), Math.min(end, to)] });
    onJump();
  };
  const choose = (next: Preset) => {
    const timeWindow = chosenWindow(viewer.store.get());
    if (next === 'all') return setWindow(start, end);
    const unit = next === 'day' ? DAY : HOUR;
    // The hour or day in which the window begins; for the whole period the first complete one, where the seconds
    // before the first position do not count.
    const whole = timeWindow[0] <= start && timeWindow[1] >= end;
    let from = Math.floor(timeWindow[0] / unit) * unit;
    if (whole && start - from > MINUTE && from + 2 * unit <= end) from += unit;
    setWindow(from, from + unit);
  };
  return (
    <>
      <div className="group window-times">
        <TimeField label="Start of the time window" side={0} onDone={onJump} />
        <span aria-hidden="true">to</span>
        <TimeField label="End of the time window" side={1} onDone={onJump} />
        <span className="unit">UTC</span>
      </div>
      <div className="group">
        <IconButton icon="left" label="Earlier" shortcut="[" onClick={() => step(viewer, -1, onJump)} />
        <Segments<Preset>
          label="Length of the time window"
          value={active ? null : preset}
          options={[
            { value: 'all', label: 'All', title: 'The whole recording' },
            { value: 'day', label: 'Day', title: 'One day, 0 to 24 h UTC' },
            { value: 'hour', label: 'Hour', title: 'One hour' },
          ]}
          onChange={choose}
        />
        <IconButton icon="right" label="Later" shortcut="]" onClick={() => step(viewer, 1, onJump)} />
      </div>
      <span className={active ? 'moment' : 'length'} ref={length} />
    </>
  );
}

/** "Sat, 6 h" or "Fri to Sun, 2 d 4 h" */
function lengthText(from: number, to: number): string {
  // An end at midnight belongs to the day before.
  const last = Math.max(from, to - 1);
  const isOneDay = startOfDay(from) === startOfDay(last);
  return `${isOneDay ? weekday(from) : `${weekday(from)} to ${weekday(last)}`}, ${duration(to - from)}`;
}

/** Moves the time window by its own length, or the playback by the length of the trail. A window of a full day or hour stays aligned at the ends. */
export function step(viewer: ReturnType<typeof useViewer>, direction: 1 | -1, done?: () => void): void {
  const { current, store } = viewer;
  const { timeWindow, cursor } = store.get();
  if (!current) return;
  const { start, end } = current.detail;
  if (cursor !== null) {
    store.set({ cursor: Math.min(end, Math.max(start, cursor + direction * viewer.playback.trail)) });
    return;
  }
  let [from, to] = timeWindow;
  let size = to - from;
  // The first and the last day of a recording are often incomplete. Step from their full length.
  for (const unit of [DAY, HOUR]) {
    const first = Math.floor(from / unit) * unit;
    if (size < unit && to <= first + unit && (from === start || to === end) && size > unit / 2) {
      from = first;
      size = unit;
    }
  }
  from += direction * size;
  to = from + size;
  if (to <= start || from >= end) return;
  store.set({ timeWindow: [Math.max(start, from), Math.min(end, to)] });
  done?.();
}

/** Which button describes the time window, as far as one does. */
function usePreset(): Preset | null {
  const viewer = useViewer();
  const [preset, setPreset] = useState<Preset | null>('all');
  const current = useCurrent();
  useEffect(() => {
    const read = () => {
      if (!current) return;
      const { start, end } = current.detail;
      const [from, to] = chosenWindow(viewer.store.get());
      const isUnit = (unit: number) =>
        Math.floor(from / unit) * unit === (from === start ? Math.floor(start / unit) * unit : from) &&
        to === Math.min(end, Math.floor(from / unit) * unit + unit);
      setPreset(from <= start && to >= end ? 'all' : isUnit(DAY) ? 'day' : isUnit(HOUR) ? 'hour' : null);
    };
    read();
    return viewer.store.subscribe(WINDOW_KEYS, read);
  }, [viewer, current]);
  return preset;
}

interface TimeFieldProps {
  label: string;
  side: 0 | 1;
  onDone: () => void;
}

/**
 * A moment as text. It follows the time window until someone types in it. In playback it shows the window from before,
 * and a new one ends the playback.
 */
function TimeField({ label, side, onDone }: TimeFieldProps) {
  const viewer = useViewer();
  const input = useRef<HTMLInputElement>(null);
  const typing = useRef(false);
  const [mistake, setMistake] = useState<string | null>(null);

  useEffect(() => {
    const show = () => {
      const text = dateTime(chosenWindow(viewer.store.get())[side]);
      if (!typing.current && input.current!.value !== text) input.current!.value = text;
    };
    show();
    return viewer.store.subscribe(WINDOW_KEYS, show);
  }, [viewer, side]);

  const finish = (apply: boolean) => {
    const changed = typing.current;
    const { store, current } = viewer;
    if (apply && changed && current) {
      const { start, end } = current.detail;
      const before = chosenWindow(store.get());
      const time = typedTime(input.current!.value, side, before);
      if (time === null) return setMistake('Not a time. Try 2026-09-18 06:00 or 06:00.');
      const next = withSide(before, side, time, [start, end]);
      if (!next || time > end + DAY || time < startOfDay(start))
        return setMistake(`The recording lasts from ${dateTime(start)} to ${dateTime(end)}.`);
      store.set({ timeWindow: next });
      onDone();
    }
    typing.current = false;
    setMistake(null);
    input.current!.value = dateTime(chosenWindow(store.get())[side]);
  };

  return (
    <span className="time-field">
      <input
        ref={input}
        type="text"
        aria-label={`${label}, UTC`}
        aria-invalid={mistake !== null}
        spellCheck={false}
        autoComplete="off"
        onInput={() => {
          typing.current = true;
          viewer.playback.pause();
          setMistake(null);
        }}
        onBlur={() => finish(mistake === null)}
        onKeyDown={(event) => {
          if (event.key === 'Enter') finish(true);
          if (event.key === 'Escape') finish(false);
        }}
      />
      {mistake && (
        <span className="mistake" role="alert">
          {mistake}
        </span>
      )}
    </span>
  );
}
