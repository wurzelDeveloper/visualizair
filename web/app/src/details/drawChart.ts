import { count } from '../format';
import { axisTop, timeTicks } from '../timeline/ticks';
import { lines, type TrackSeries } from './track';

/** Room for the numbers left of the plots and the times below them. */
export const GUTTER = 46;
export const RIGHT = 6;
const AXIS = 18;
const TITLE = 20;
const BETWEEN = 10;
/** Radius of a value without neighbours. */
const DOT = 2;

export interface ChartColors {
  text: string;
  muted: string;
  grid: string;
  line: string;
  altitude: string;
  speed: string;
  odd: string;
}

const isKnown = (values: Float32Array) => values.some((value) => value === value);

export const chartHeight = (series: TrackSeries) =>
  !isKnown(series.speed) ? (isKnown(series.altitude) ? 178 : 90) : 268;

/** Altitude and speed one above the other. They share the time axis, but never a scale. */
export function drawChart(
  context: CanvasRenderingContext2D,
  width: number,
  height: number,
  series: TrackSeries,
  colors: ChartColors,
  fontFamily: string,
): void {
  context.clearRect(0, 0, width, height);
  context.font = `11px ${fontFamily}`;
  context.textBaseline = 'middle';
  const from = series.times[0] ?? 0;
  const to = Math.max(from + 1, series.times.at(-1) ?? 1);
  const x = (time: number) => GUTTER + ((time - from) / (to - from)) * (width - GUTTER - RIGHT);
  const hasSpeed = isKnown(series.speed);
  const bottom = height - AXIS;
  const altitudeBottom = hasSpeed ? Math.round((bottom - BETWEEN) * 0.58) : bottom;

  for (const tick of timeTicks(from, to, (width - GUTTER) / 56)) {
    const at = Math.round(x(tick.time));
    context.fillStyle = colors.grid;
    context.fillRect(at, TITLE, 1, bottom - TITLE);
    const half = context.measureText(tick.label).width / 2;
    if (at + half > width || at - half < 0) continue;
    context.fillStyle = colors.muted;
    context.textAlign = 'center';
    context.fillText(tick.label, at, bottom + AXIS / 2 + 1);
  }

  const y = plot('Altitude, ft', series.altitude, 0, altitudeBottom, colors.altitude);
  if (hasSpeed) plot('Ground speed, kt', series.speed, altitudeBottom + BETWEEN, bottom, colors.speed);

  context.strokeStyle = colors.odd;
  context.lineWidth = 1.5;
  context.beginPath();
  for (const { time, altitude } of series.odd) {
    const at = x(time);
    // A wrong altitude is often far outside; its mark stays at the edge of the plot.
    const height = Math.min(altitudeBottom - 3, Math.max(TITLE + 3, altitude === altitude ? y(altitude) : 0));
    context.moveTo(at - 3, height - 3);
    context.lineTo(at + 3, height + 3);
    context.moveTo(at + 3, height - 3);
    context.lineTo(at - 3, height + 3);
  }
  context.stroke();

  function plot(title: string, values: Float32Array, top: number, end: number, color: string) {
    if (!isKnown(values)) {
      context.fillStyle = colors.text;
      context.textAlign = 'left';
      context.fillText(title, GUTTER, top + 8);
      const { width } = context.measureText(`${title}  `);
      context.fillStyle = colors.muted;
      // Beside the title, where neither grid nor cursor cross it.
      context.fillText('not reported by this aircraft', GUTTER + width, top + 8);
      return () => end;
    }
    let most = 0;
    let least = 0;
    for (const value of values) {
      if (value > most) most = value;
      if (value < least) least = value;
    }
    const ceiling = axisTop(Math.max(most, 100));
    // Slightly below zero is common at airports near sea level.
    const floor = least < 0 ? Math.max(least, -ceiling) : 0;
    const plotTop = top + TITLE;
    const y = (value: number) => end - ((value - floor) / (ceiling - floor)) * (end - plotTop);
    context.fillStyle = colors.text;
    context.textAlign = 'left';
    context.fillText(title, GUTTER, top + 8);
    context.textAlign = 'right';
    for (const value of [0, ceiling / 2, ceiling]) {
      const at = Math.round(y(value));
      context.fillStyle = value === 0 ? colors.line : colors.grid;
      context.fillRect(GUTTER, at, width - GUTTER - RIGHT, 1);
      context.fillStyle = colors.muted;
      context.fillText(count(value), GUTTER - 6, at);
    }
    context.strokeStyle = color;
    context.lineWidth = 1.75;
    context.lineJoin = 'round';
    context.lineCap = 'round';
    context.beginPath();
    const dots: number[] = [];
    for (const line of lines(series, values)) {
      if (line.length === 1) dots.push(line[0]!);
      else {
        const [first, ...others] = line.map((i): [number, number] => [x(series.times[i]!), y(values[i]!)]);
        context.moveTo(...first!);
        for (const point of others) context.lineTo(...point);
      }
    }
    context.stroke();
    context.fillStyle = color;
    context.beginPath();
    for (const i of dots) {
      const [at, height] = [x(series.times[i]!), y(values[i]!)];
      context.moveTo(at + DOT, height);
      context.arc(at, height, DOT, 0, 2 * Math.PI);
    }
    context.fill();
    return y;
  }
}
