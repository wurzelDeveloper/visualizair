import { TrackLayer, type TrackLayerProps, type TrackRamp } from '@visualizair/tracks';
import { chunkOfDetail, rowsOfFlight } from './flightChunk.ts';
import { packedColor, trackLook } from './style/index.ts';
import type {
  ChunkInfo,
  FlightDetail,
  Range,
  ResolvedStyle,
  Rgb,
  StyleOverrides,
  TrackChunk,
} from './types.ts';

/** Everything that decides what the tracks look like at one moment. */
export interface Scene {
  chunks: TrackChunk[];
  flightColors: Uint8Array;
  ramp: TrackRamp | null;
  style: ResolvedStyle;
  overrides: StyleOverrides;
  /** Of all tracks except the selected ones. */
  opacity: number;
  timeWindow: [number, number];
  periods: Float64Array | null;
  cursor: number | null;
  altitude: Range;
  altitudeScale: number;
  /** Flight indices. */
  selected: readonly number[];
  highlighted: number | null;
  moment: { flight: number; time: number } | null;
  labelLayer: string | undefined;
  /** False leaves only the selected flights and the one under the pointer. */
  showTracks: boolean;
}

/**
 * Turns the scene into layers, that of all tracks first. The selected flights and the one under the pointer get layers of their own on top; their
 * points come from the loaded chunks at once, and at the finest level as soon as that has arrived.
 */
export class FlightLayers {
  private readonly infos: readonly ChunkInfo[];
  private readonly details = new Map<number, TrackChunk | null>();
  /** A layer keeps the buffers of a chunk only while it gets the same object, so these are not made anew each time. */
  private rows = new Map<number, { source: TrackChunk; chunk: TrackChunk | null }>();

  constructor(infos: readonly ChunkInfo[]) {
    this.infos = infos;
  }

  setDetail(flight: number, detail: FlightDetail): void {
    this.details.set(flight, chunkOfDetail(detail, flight));
  }

  build(scene: Scene): TrackLayer[] {
    const { style, timeWindow, periods, cursor, altitude, altitudeScale } = scene;
    const { selected, marker } = style.tracks;
    const look = trackLook(style, scene.overrides);
    const used = new Map<number, { source: TrackChunk; chunk: TrackChunk | null }>();
    const chunksOf = (flights: readonly number[]): TrackChunk[] =>
      flights.flatMap((flight) => this.chunkOf(flight, scene.chunks, used) ?? []);

    const common: Partial<TrackLayerProps> = {
      // The overlay reads this from every layer, but it is in no type of deck.gl.
      ...({ beforeId: scene.labelLayer } as object),
      timeWindow,
      periods,
      cursor,
      altitude,
      altitudeScale,
      markerSize: marker.size,
      markerOpacity: marker.opacity,
      markerOutline: rgb(marker.outline),
    };
    const single = {
      ...common,
      color: rgb(selected.color),
      width: selected.width,
      opacity: selected.opacity,
      casingWidth: selected.casing_width,
      casingColor: rgb(selected.casing),
    };
    const layers = [
      new TrackLayer({
        ...common,
        id: 'tracks',
        chunks: scene.chunks,
        flightColors: scene.flightColors,
        ramp: scene.ramp,
        width: look.width,
        opacity: scene.opacity,
        // The layer stays, because its buffers would take long to load again.
        visible: scene.showTracks,
        pickable: true,
      }),
    ];
    if (scene.selected.length > 0) {
      layers.push(
        new TrackLayer({ ...single, id: 'selected', chunks: chunksOf(scene.selected), pickable: true }),
      );
    }
    if (scene.highlighted !== null && !scene.selected.includes(scene.highlighted)) {
      layers.push(new TrackLayer({ ...single, id: 'highlighted', chunks: chunksOf([scene.highlighted]) }));
    }
    if (scene.moment) {
      const { flight, time } = scene.moment;
      layers.push(
        new TrackLayer({
          ...single,
          id: 'moment',
          chunks: chunksOf([flight]),
          // Only the marker, also at a time outside the window.
          timeWindow: [time, time],
          periods: null,
          cursor: time,
          altitude: [null, null],
          markerSize: marker.size * 1.3,
          markerOpacity: 1,
        }),
      );
    }
    this.rows = used;
    return layers;
  }

  private chunkOf(
    flight: number,
    chunks: TrackChunk[],
    used: Map<number, { source: TrackChunk; chunk: TrackChunk | null }>,
  ): TrackChunk | null {
    const detail = this.details.get(flight);
    if (detail !== undefined) return detail;
    const key = this.infos.find((info) => flight >= info.firstFlight && flight < info.endFlight)?.key;
    const source = chunks.find((chunk) => chunk.key === key);
    if (!source) return null;
    let entry = used.get(flight) ?? this.rows.get(flight);
    if (entry?.source !== source) entry = { source, chunk: rowsOfFlight(source, flight) };
    used.set(flight, entry);
    return entry.chunk;
  }
}

function rgb(hex: string): Rgb {
  const color = packedColor(hex);
  return [color >> 16, (color >> 8) & 255, color & 255];
}
