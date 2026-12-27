import { FIRST, MISSING_ALTITUDE, MISSING_RATE, type TrackChunk } from './chunk.ts';

/** What a marker shows besides its place. */
export interface MarkerOptions {
  /** Seconds since 1970. */
  cursor: number;
  altitude: [min: number | null, max: number | null];
  /** The value that gives the marker its colour. */
  colorBy: 'altitude' | 'speed' | 'vertical_rate' | 'time' | null;
  /** Times as such a value are counted from here. */
  timeOrigin: number;
  /** False for flights that are hidden. */
  isVisible: (flight: number) => boolean;
}

/** Metres around a limit. Without it, rounding hides an aircraft that flies exactly at the limit. */
export const ALTITUDE_SLACK = 0.01;

/** Seconds around a moment, more than the rounding of the times in a chunk of a day. */
export const TIME_SLACK = 0.02;

/** longitude, latitude, altitude, heading, value for the colour, flight index; 4 bytes each. */
export const MARKER_BYTES = 24;
/** The same as in the shader. */
export const NO_VALUE = -1e30;

/** An aircraft that taxies jumps to and fro by some metres, so its heading needs a longer way than one step. */
const HEADING_DISTANCE = 25;
const METRES_PER_DEGREE = 111195;

/** First point of every stretch without a hole, plus the length of the chunk at the end. Built when first needed. */
const stretches = new WeakMap<TrackChunk, Uint32Array>();

function stretchesOf(chunk: TrackChunk): Uint32Array {
  let starts = stretches.get(chunk);
  if (!starts) {
    const found: number[] = [];
    for (let i = 0; i < chunk.length; i++) if (chunk.meta[i]! & FIRST) found.push(i);
    found.push(chunk.length);
    starts = Uint32Array.from(found);
    stretches.set(chunk, starts);
  }
  return starts;
}

/**
 * The aircraft in the air at one moment. This is a few hundred out of millions of points, so finding them here with a
 * binary search per flight is much cheaper than letting the graphics card look at every point again.
 */
export class Markers {
  count = 0;
  private values = new Float32Array(0);
  private flights = new Uint32Array(0);

  /** The filled part of the buffer. */
  get data(): Float32Array {
    return this.values.subarray(0, (this.count * MARKER_BYTES) / 4);
  }

  update(chunks: Iterable<TrackChunk>, options: MarkerOptions): void {
    this.count = 0;
    for (const chunk of chunks) {
      const time = options.cursor - chunk.epoch;
      if (time < chunk.timeMin - TIME_SLACK || time > chunk.timeMax + TIME_SLACK) continue;
      const starts = stretchesOf(chunk);
      for (let k = 0; k + 1 < starts.length; k++) {
        const first = starts[k]!;
        const last = starts[k + 1]! - 1;
        if (chunk.time[first]! > time + TIME_SLACK || chunk.time[last]! < time - TIME_SLACK) continue;
        if (!options.isVisible(chunk.meta[first]! >> 2)) continue;
        this.add(chunk, first, last, time, options);
      }
    }
  }

  private add(chunk: TrackChunk, first: number, last: number, time: number, options: MarkerOptions): void {
    let before = first;
    let after = last;
    while (after - before > 1) {
      const middle = (before + after) >> 1;
      if (chunk.time[middle]! <= time) before = middle;
      else after = middle;
    }
    const duration = chunk.time[after]! - chunk.time[before]!;
    const part = duration > 0 ? Math.min(Math.max((time - chunk.time[before]!) / duration, 0), 1) : 0;
    const between = (a: number, b: number) => a + (b - a) * part;

    const altitude = known(chunk.altitude, before, after, MISSING_ALTITUDE, between);
    const [low, high] = options.altitude;
    if ((low !== null || high !== null) && altitude === null) return;
    if (altitude !== null) {
      if (low !== null && altitude < low - ALTITUDE_SLACK) return;
      if (high !== null && altitude > high + ALTITUDE_SLACK) return;
    }

    const longitude = chunk.position[2 * before]!;
    const east = shortWay(chunk.position[2 * after]! - longitude);
    const latitude = between(chunk.position[2 * before + 1]!, chunk.position[2 * after + 1]!);

    let value: number | null = null;
    if (options.colorBy === 'altitude') value = altitude;
    else if (options.colorBy === 'time') value = options.cursor - options.timeOrigin;
    else if (options.colorBy) {
      const speed = options.colorBy === 'speed';
      const offset = speed ? 0 : 1;
      value = known(chunk.rates, 2 * before + offset, 2 * after + offset, MISSING_RATE, between);
      if (value !== null) value *= speed ? 0.1 : 0.01;
    }

    this.reserve(this.count + 1);
    const at = (this.count * MARKER_BYTES) / 4;
    this.values[at] = longitude + east * part;
    this.values[at + 1] = latitude;
    this.values[at + 2] = altitude ?? 0;
    this.values[at + 3] = heading(chunk, first, before, after);
    this.values[at + 4] = value ?? NO_VALUE;
    this.flights[at + 5] = chunk.meta[first]! >> 2;
    this.count++;
  }

  private reserve(count: number): void {
    if (count * MARKER_BYTES <= this.values.byteLength) return;
    const bigger = new Float32Array(Math.max(256, 2 * count) * (MARKER_BYTES / 4));
    bigger.set(this.values);
    this.values = bigger;
    this.flights = new Uint32Array(bigger.buffer);
  }
}

function known(
  values: Float32Array | Int16Array,
  before: number,
  after: number,
  missing: number,
  between: (a: number, b: number) => number,
): number | null {
  const a = values[before]!;
  const b = values[after]!;
  if (a === missing || b === missing) return null;
  return between(a, b);
}

/** Direction of flight in radians, clockwise from north. */
function heading(chunk: TrackChunk, first: number, before: number, after: number): number {
  const { position } = chunk;
  const narrow = Math.cos((position[2 * after + 1]! * Math.PI) / 180);
  let direction = 0;
  for (let i = before; i >= first; i--) {
    const east = shortWay(position[2 * after]! - position[2 * i]!) * narrow;
    const north = position[2 * after + 1]! - position[2 * i + 1]!;
    if (east !== 0 || north !== 0) direction = Math.atan2(east, north);
    if (Math.hypot(east, north) * METRES_PER_DEGREE > HEADING_DISTANCE) break;
  }
  return direction;
}

/** A difference of longitudes, not across the whole map. */
function shortWay(degrees: number): number {
  return Math.abs(degrees) > 180 ? degrees - Math.sign(degrees) * 360 : degrees;
}
