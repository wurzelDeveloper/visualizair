/**
 * The page behind run.mjs. The address decides what is drawn, see `options`; `window.run()` measures and
 * `window.show()` draws one picture.
 */
import { MapLibreOverlay } from '@deck.gl/maplibre';
import * as maplibregl from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import {
  flightAlpha,
  TrackLayer,
  type TrackChunk,
  type TrackLayerProps,
  type TrackRamp,
} from '../src/index.ts';

maplibregl.setWorkerUrl(workerUrl);

const query = new URLSearchParams(location.search);
const number = (name: string, otherwise: number) => Number(query.get(name) ?? otherwise);
const options = {
  longitude: number('lon', 10.5),
  latitude: number('lat', 51.2),
  zoom: number('zoom', 5.9),
  pitch: number('pitch', 0),
  bearing: number('bearing', 0),
  altitudeScale: number('scale', 0),
  opacity: number('opacity', 20 / 255),
  width: number('width', 1.5),
  by: query.get('by') as TrackRamp['by'] | null,
  /** Seconds since the first epoch. */
  start: number('start', -1e9),
  end: number('end', 1e9),
  cursor: query.has('cursor') ? number('cursor', 0) : null,
  duration: number('duration', 3000),
};

const lineLayer = (id: string, color: string, width = 1) => ({
  id,
  type: 'line' as const,
  source: id,
  paint: { 'line-color': color, 'line-width': width },
});
const fillLayer = (id: string, color: string, source = id) => ({
  id,
  type: 'fill' as const,
  source,
  paint: { 'fill-color': color },
});
const style: maplibregl.StyleSpecification = {
  version: 8,
  sources: Object.fromEntries(
    ['countries', 'urban', 'lakes', 'rivers', 'admin1', 'roads', 'borders', 'places'].map((name) => [
      name,
      { type: 'geojson', data: `/basemap/${name}.geojson.gz` },
    ]),
  ),
  layers: [
    { id: 'sea', type: 'background', paint: { 'background-color': '#0a1826' } },
    fillLayer('land', '#161b22', 'countries'),
    fillLayer('urban', '#242b35'),
    fillLayer('lakes', '#0a1826'),
    lineLayer('rivers', '#143049'),
    lineLayer('admin1', '#2b333d', 0.7),
    lineLayer('roads', '#333c48'),
    lineLayer('borders', '#6e7b89'),
    {
      id: 'places',
      type: 'circle',
      source: 'places',
      paint: { 'circle-radius': 2.5, 'circle-color': '#9aa7b4' },
    },
  ],
};

const nextFrame = () => new Promise<number>((resolve) => requestAnimationFrame(resolve));

async function loadChunks(): Promise<{ flights: number; chunks: TrackChunk[] }> {
  const index = await (await fetch('/data/index.json')).json();
  const chunks = index.chunks.map(async (info: TrackChunk) => {
    const buffer = await (await fetch(`/data/${info.key}.bin`)).arrayBuffer();
    const n = info.length;
    return {
      ...info,
      position: new Float32Array(buffer, 0, 2 * n),
      altitude: new Float32Array(buffer, 8 * n, n),
      time: new Float32Array(buffer, 12 * n, n),
      rates: new Int16Array(buffer, 16 * n, 2 * n),
      meta: new Uint32Array(buffer, 20 * n, n),
    };
  });
  return { flights: index.flights, chunks: await Promise.all(chunks) };
}

/** Blue over green to yellow, good enough to look at. */
function rampColors(): Uint8Array {
  const stops = [
    [70, 60, 190],
    [40, 140, 210],
    [60, 200, 130],
    [250, 220, 60],
  ];
  const colors = new Uint8Array(1024).fill(255);
  for (let i = 0; i < 256; i++) {
    const place = (i / 255) * (stops.length - 1);
    const k = Math.min(Math.floor(place), stops.length - 2);
    for (let c = 0; c < 3; c++)
      colors[4 * i + c] = stops[k]![c]! * (1 - place + k) + stops[k + 1]![c]! * (place - k);
  }
  return colors;
}

const { flights, chunks } = await loadChunks();
const epoch = chunks[0]!.epoch;
const domains = {
  altitude: [0, 12500],
  speed: [0, 280],
  vertical_rate: [-12, 12],
  time: [epoch, epoch + 86400],
};
const ramp: TrackRamp | null = options.by && {
  by: options.by,
  colors: rampColors(),
  domain: domains[options.by] as [number, number],
  log: false,
  missing: [150, 150, 150],
};
const flightColors = new Uint8Array(4096 * Math.ceil(flights / 1024));
for (let i = 0; i < flights; i++) flightColors.set([90, 200, 255, flightAlpha(1, !ramp)], 4 * i);
const everySecond = flightColors.slice();
for (let i = 0; i < flights; i += 2) everySecond[4 * i + 3] = 0;

const map = new maplibregl.Map({
  container: 'map',
  style,
  center: [options.longitude, options.latitude],
  zoom: options.zoom,
  pitch: options.pitch,
  bearing: options.bearing,
  maxPitch: 85,
  attributionControl: false,
  fadeDuration: 0,
  canvasContextAttributes: { antialias: false, preserveDrawingBuffer: query.has('keep') },
});
await map.once('load');
const errors: string[] = [];
const overlay = new MapLibreOverlay({
  interleaved: true,
  layers: [],
  onError: (error) => errors.push(String(error)),
});
map.addControl(overlay);

const layer = (changes: Partial<TrackLayerProps> = {}) =>
  new TrackLayer({
    id: 'tracks',
    chunks,
    flightColors,
    ramp,
    timeWindow: [epoch + options.start, epoch + options.end],
    cursor: options.cursor === null ? null : epoch + options.cursor,
    altitudeScale: options.altitudeScale,
    width: options.width,
    opacity: options.opacity,
    pickable: true,
    ...(query.has('depth') && { parameters: { depthCompare: 'less-equal', depthWriteEnabled: true } }),
    beforeId: 'places',
    ...changes,
  } as TrackLayerProps);
/** With "selected=5,9" in the address, these flights again on top, as the viewer shows a selection. */
const selected = query.get('selected')?.split(',').map(Number);
const selection = selected && {
  ...{ id: 'selected', ramp: null, opacity: 1, width: 3, casingWidth: 1.5 },
  flightColors: flightColors.map((value, i) =>
    selected.includes(i >> 2) ? [255, 200, 60, flightAlpha(1, true)][i & 3]! : i % 4 === 3 ? 0 : value,
  ),
};
const draw = (changes?: Partial<TrackLayerProps>) =>
  overlay.setProps({ layers: [layer(changes), ...(selection ? [layer({ ...changes, ...selection })] : [])] });
draw();
await map.once('idle');

const gl = map.getCanvas().getContext('webgl2')!;

/** Median and mean frame rate while `step` runs before every frame. */
async function measure(duration: number, step: (frame: number) => void) {
  const pixel = new Uint8Array(4);
  const times: number[] = [];
  // Reading a pixel waits until the graphics card has finished the frame.
  const wait = () => gl.readPixels(9, 9, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
  map.on('render', wait);
  let javascript = 0;
  const start = performance.now();
  for (let frame = 0; performance.now() - start < duration; frame++) {
    const before = performance.now();
    step(frame);
    javascript += performance.now() - before;
    map.triggerRepaint();
    times.push(await nextFrame());
  }
  map.off('render', wait);
  const gaps = times
    .slice(3)
    .map((time, i) => time - times[i + 2]!)
    .sort((a, b) => a - b);
  return {
    fps: +(1000 / gaps[gaps.length >> 1]!).toFixed(1),
    mean: +((1000 * times.length) / (times.at(-1)! - times[0]!)).toFixed(1),
  };
}

const scenes: Record<string, () => Promise<unknown>> = {
  full: () => measure(options.duration, () => {}),
  pan: () =>
    measure(options.duration, (i) =>
      map.jumpTo({
        center: [options.longitude + Math.sin(i / 20), options.latitude],
        zoom: options.zoom + 0.5 * Math.sin(i / 31),
      }),
    ),
  play: () =>
    measure(options.duration, (i) => {
      const start = epoch + 30000 + ((i * 60) % 40000);
      draw({ timeWindow: [start, start + 1800] });
    }),
  markers: () =>
    measure(options.duration, (i) => {
      const start = epoch + 30000 + ((i * 60) % 40000);
      draw({ timeWindow: [start, start + 1800], cursor: start + 1800 });
    }),
  filter: () => measure(options.duration, (i) => draw({ flightColors: i % 2 ? flightColors : everySecond })),
  async pick() {
    draw();
    map.jumpTo({ center: [8.57, 50.03], zoom: 9 });
    await nextFrame();
    await nextFrame();
    let hits = 0;
    const start = performance.now();
    for (let k = 0; k < 30; k++)
      if (overlay.pickObject({ x: 400 + k * 30, y: 300 + k * 13, radius: 4 })) hits++;
    return { hits, ms: +((performance.now() - start) / 30).toFixed(1) };
  },
};

Object.assign(window, {
  async run(names: string[]) {
    const results: Record<string, unknown> = {};
    for (const name of names) {
      draw();
      map.jumpTo({ center: [options.longitude, options.latitude], zoom: options.zoom });
      for (let i = 0; i < 5; i++) {
        map.triggerRepaint();
        await nextFrame();
      }
      results[name] = await scenes[name]!();
    }
    const info = gl.getExtension('WEBGL_debug_renderer_info');
    return {
      ...results,
      gpu: info && gl.getParameter(info.UNMASKED_RENDERER_WEBGL),
      errors,
      glError: gl.getError(),
    };
  },
  /** Draws a few frames and returns the mistakes, for a picture. */
  async show() {
    for (let i = 0; i < 5; i++) {
      map.triggerRepaint();
      await nextFrame();
    }
    return errors.join('\n');
  },
  ready: true,
});
