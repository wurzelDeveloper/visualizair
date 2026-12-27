export type Level = '30s' | '5s' | 'raw';

/**
 * One chunk of points, as plain buffers of `length` entries that go to the graphics card without conversion.
 * 24 bytes per point. Rows are sorted by flight and time.
 */
export interface TrackChunk {
  key: string;
  level: Level;
  length: number;
  epoch: number;
  /** Smallest and largest `time`. */
  timeMin: number;
  timeMax: number;
  /** longitude, latitude in degrees; 2 per point. */
  position: Float32Array;
  /** Pressure altitude in metres; MISSING_ALTITUDE if unknown. */
  altitude: Float32Array;
  /** Seconds since `epoch`. */
  time: Float32Array;
  /** Ground speed in 0.1 m/s and vertical rate in 0.01 m/s; 2 per point; MISSING_RATE if unknown. */
  rates: Int16Array;
  /** Flight index << 2 | FIRST | LAST. */
  meta: Uint32Array;
}
export const MISSING_ALTITUDE = -99999;
export const MISSING_RATE = -32768;
/** No line leads to this point from the one before it. */
export const FIRST = 2;
/** No line leads from this point to the next one. */
export const LAST = 1;
