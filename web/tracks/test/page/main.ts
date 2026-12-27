/** An empty black map with a deck.gl overlay, and functions to draw on it and to read what is there. */
import { MapLibreOverlay } from '@deck.gl/maplibre';
import * as maplibregl from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { flightAlpha, TrackLayer, type TrackLayerProps } from '../../src/index.ts';
import { chunkOf, EPOCH } from '../flights.ts';
import { watchMemory } from './memory.ts';

const memory = watchMemory();
maplibregl.setWorkerUrl(workerUrl);
const map = new maplibregl.Map({
  container: 'map',
  style: {
    version: 8,
    sources: {},
    layers: [{ id: 'back', type: 'background', paint: { 'background-color': '#000' } }],
  },
  center: [10, 50],
  zoom: 8,
  maxPitch: 85,
  attributionControl: false,
  canvasContextAttributes: { antialias: false, preserveDrawingBuffer: true },
});
await map.once('load');
const errors: string[] = [];
const overlay = new MapLibreOverlay({
  interleaved: true,
  layers: [],
  onError: (error) => errors.push(error.message),
});
map.addControl(overlay);
const gl = map.getCanvas().getContext('webgl2')!;

type Color = [number, number, number];
export type View = { center?: [number, number]; zoom?: number; pitch?: number; bearing?: number };

/** One colour for the flights 0 to 1023, given as `[r, g, b, alpha]`; others by index. */
function flightColors(all: number[], others: Record<number, number[]> = {}): Uint8Array {
  const colors = new Uint8Array(4096);
  for (let flight = 0; flight < 1024; flight++) colors.set(others[flight] ?? all, 4 * flight);
  return colors;
}

const WHITE = flightColors([255, 255, 255, flightAlpha(1, true)]);

function setLayers(...layers: Partial<TrackLayerProps>[]): void {
  overlay.setProps({
    layers: layers.map(
      (props, i) =>
        new TrackLayer({
          id: `tracks-${i}`,
          flightColors: WHITE,
          pickable: true,
          ...props,
        } as TrackLayerProps),
    ),
  });
}

const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));
const deck = () => (overlay as unknown as { _deck: Deck })._deck;
interface Deck {
  isInitialized: boolean;
  getViewports(): { project(position: number[]): number[] }[];
}

/** Draws some frames, so that map and overlay agree on the view. */
async function show(props: Partial<TrackLayerProps> | Partial<TrackLayerProps>[], view: View = {}) {
  map.jumpTo(view);
  setLayers(...[props].flat());
  while (!deck().isInitialized) await nextFrame();
  for (let i = 0; i < 6; i++) {
    map.triggerRepaint();
    await nextFrame();
  }
}

/** Place of a position in pixels from the top left corner. `altitude` in metres as drawn. */
function place(lon: number, lat: number, altitude = 0): [number, number] {
  const [x, y] = deck().getViewports()[0]!.project([lon, lat, altitude]);
  return [x!, y!];
}

/** Colour of the pixel at a position, `dx` pixels to the right and `dy` down of it. */
function colorAt(lon: number, lat: number, dx = 0, dy = 0): Color {
  const [x, y] = place(lon, lat);
  return pixels().color(Math.floor(x + dx), Math.floor(y + dy));
}

function pixels() {
  const { width, height } = gl.canvas;
  const data = new Uint8Array(4 * width * height);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, data);
  const color = (x: number, y: number): Color => {
    const at = 4 * ((height - 1 - y) * width + x);
    return [data[at]!, data[at + 1]!, data[at + 2]!];
  };
  return { width, height, color };
}

/** Number of pixels that are not black, their box and their centre, weighted by brightness. */
function drawn() {
  const { width, height, color } = pixels();
  let count = 0;
  let [sum, x, y] = [0, 0, 0];
  const box = { left: width, right: -1, top: height, bottom: -1 };
  for (let row = 0; row < height; row++) {
    for (let column = 0; column < width; column++) {
      const light = Math.max(...color(column, row));
      if (light === 0) continue;
      count++;
      sum += light;
      x += light * (column + 0.5);
      y += light * (row + 0.5);
      box.left = Math.min(box.left, column);
      box.right = Math.max(box.right, column);
      box.top = Math.min(box.top, row);
      box.bottom = Math.max(box.bottom, row);
    }
  }
  return { count, box, x: x / sum, y: y / sum };
}

const api = {
  ...{ chunkOf, EPOCH, flightAlpha, flightColors, setLayers, show, place, colorAt, drawn, pixels, nextFrame },
  ...{ map, overlay, gl, errors, memory },
};
export type TestPage = typeof api;
Object.assign(window, { stage: api });
