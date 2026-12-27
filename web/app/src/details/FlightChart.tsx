import { useContext, useEffect, useRef, type KeyboardEvent, type PointerEvent } from 'react';
import type { FlightDetail } from '@visualizair/sdk';
import { count } from '../format';
import { LookContext, usePlayback, useSize, useViewer } from '../hooks';
import { clock } from '../time';
import { chartHeight, drawChart, GUTTER, RIGHT } from './drawChart';
import { nearest, type TrackSeries } from './track';

export function FlightChart({ detail, series }: { detail: FlightDetail; series: TrackSeries }) {
  const viewer = useViewer();
  const look = useContext(LookContext);
  const { active: playing } = usePlayback();
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const line = useRef<HTMLDivElement>(null);
  const readout = useRef<HTMLParagraphElement>(null);
  const position = useRef(-1);
  const [width] = useSize(box);
  const height = chartHeight(series);
  const { times } = series;
  const start = times[0] ?? 0;
  const end = times.at(-1) ?? 0;

  useEffect(() => {
    const context = canvas.current!.getContext('2d');
    if (!context || width === 0) return;
    const scale = devicePixelRatio;
    canvas.current!.width = Math.round(width * scale);
    canvas.current!.height = Math.round(height * scale);
    context.setTransform(scale, 0, 0, scale, 0, 0);
    const style = getComputedStyle(box.current!);
    const color = (name: string) => style.getPropertyValue(name).trim();
    const colors = {
      text: color('--text'),
      muted: color('--text-muted'),
      grid: color('--grid'),
      line: color('--line-strong'),
      altitude: color('--accent'),
      speed: color('--accent'),
      odd: color('--warning'),
    };
    drawChart(context, width, height, series, colors, style.fontFamily);
  }, [width, height, series, look]);

  /** Shows one point, or none with -1. Directly on the page: this also runs for every frame of the playback. */
  const show = (index: number, time = times[index]) => {
    position.current = index;
    line.current!.hidden = index < 0;
    const { textContent } = readout.current!;
    let text = 'Move along the chart to read single points.';
    if (index >= 0 && time !== undefined) {
      const room = box.current!.clientWidth - GUTTER - RIGHT;
      const x = GUTTER + ((time - start) / Math.max(1, end - start)) * room;
      line.current!.style.transform = `translateX(${x}px)`;
      const unit = (value: number, name: string) =>
        value === value ? `${count(value)} ${name}` : `– ${name}`;
      const rate = series.verticalRate[index]!;
      text = [
        `${clock(times[index]!)} UTC`,
        unit(series.altitude[index]!, 'ft'),
        unit(series.speed[index]!, 'kt'),
        rate > 0 ? `+${unit(rate, 'ft/min')}` : unit(rate, 'ft/min'),
      ].join('   ');
    }
    if (textContent !== text) readout.current!.textContent = text;
  };

  const point = (index: number) => {
    show(index);
    if (index >= 0) viewer.highlightMoment(detail.id, times[index]!);
    else viewer.highlightMoment(null);
  };
  useEffect(() => {
    show(-1);
    return () => viewer.highlightMoment(null);
    // `show` reads everything else when it is called.
  }, [detail, viewer]);

  useEffect(() => {
    if (!playing) return;
    const follow = (cursor: number) =>
      show(cursor < start || cursor > end ? -1 : nearest(times, cursor), cursor);
    const { cursor } = viewer.store.get();
    if (cursor !== null) follow(cursor);
    const stop = viewer.playback.onTick(follow);
    return () => {
      stop();
      show(-1);
    };
  }, [playing, viewer, series, width]);

  const pointer = (event: PointerEvent) => {
    // Not `width`: right after opening, the pointer can be here before the size of the box has been reported.
    const place = box.current!.getBoundingClientRect();
    const share = (event.clientX - place.left - GUTTER) / (place.width - GUTTER - RIGHT);
    point(nearest(times, start + Math.min(1, Math.max(0, share)) * (end - start)));
  };
  const key = (event: KeyboardEvent) => {
    const step = Math.max(1, Math.round(times.length / (event.shiftKey ? 10 : 100)));
    const from = position.current < 0 ? 0 : position.current;
    const next = {
      ArrowRight: position.current < 0 ? 0 : from + step,
      ArrowLeft: from - step,
      Home: 0,
      End: times.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    point(Math.min(times.length - 1, Math.max(0, next)));
  };
  return (
    <div className="flight-chart">
      <p className="chart-readout" ref={readout} aria-live="polite" />
      <div
        ref={box}
        className="chart-box"
        style={{ height }}
        role="group"
        tabIndex={0}
        aria-label="Altitude and ground speed over time. The arrow keys move along the flight."
        onPointerMove={pointer}
        onPointerLeave={() => point(-1)}
        onBlur={() => point(-1)}
        onKeyDown={key}
      >
        <canvas ref={canvas} style={{ width: '100%', height }} />
        <div className="chart-line" ref={line} hidden />
      </div>
      {series.odd.length > 0 && (
        <p className="chart-note">
          <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true">
            <path d="M2 2l6 6M8 2l-6 6" stroke="currentColor" strokeWidth="1.5" fill="none" />
          </svg>
          {count(series.odd.length)} implausible {series.odd.length === 1 ? 'point' : 'points'}, not used for
          the lines
        </p>
      )}
    </div>
  );
}
