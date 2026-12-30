/** The aeronautical data on an empty black map, with a server that the test fills. */
import { MapLibreOverlay } from '@deck.gl/maplibre';
import * as maplibregl from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { watchMemory } from '../../../../tracks/test/page/memory.ts';
import type { Api } from '../../../src/api.ts';
import { Aero } from '../../../src/aero/aero.ts';
import type { AeroView } from '../../../src/aero/types.ts';
import { initialState } from '../../../src/state.ts';
import { createStore } from '../../../src/store.ts';
import type { Camera, ResolvedStyle, StyleAnswer, ViewerState } from '../../../src/types.ts';
import styles from '../../../../../packages/visualizair/tests/style_default.json';
import {
  airspaceBytes,
  procedureBytes,
  type ProcedureRow,
  setInfo,
  square,
  tableBytes,
  type VolumeRow,
} from '../sets.ts';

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

/** Without the dark edges, which cannot be seen on black. */
const { dark } = styles as unknown as StyleAnswer;
const style: ResolvedStyle = {
  ...dark,
  airspaces: { ...dark.airspaces, line_width: 3, fill_opacity: 0.5 },
  procedures: { ...dark.procedures, line_width: 3, opacity: 1 },
};

const sets: Record<string, { airspaces: VolumeRow[]; procedures: ProcedureRow[] }> = {};
const store = createStore<ViewerState>(initialState());
let altitudeScale = 0;
let date = 0;
const aero = new Aero({
  api: {
    aero: async () => ({
      online: true,
      sources: [],
      sets: Object.entries(sets).map(([id, { airspaces, procedures }]) => {
        const info = setInfo(id);
        const counts = { ...info.counts, airspaces: airspaces.length, procedures: procedures.length };
        return { ...info, counts };
      }),
      damaged: [],
    }),
    aeroTable: async (set: string, table: string) => {
      const { airspaces, procedures } = sets[set]!;
      if (table === 'airspaces') return airspaceBytes(airspaces);
      const { procedures: list, legs, lines } = procedureBytes(procedures);
      return table === 'procedures' ? list : table === 'procedure_legs' ? legs : lines;
    },
    aeroPlaces: async (kind: string) => tableBytes(kind === 'airports' ? [AIRPORT] : RUNWAY),
  } as unknown as Api,
  store,
  style: () => style,
  ...{ flyTo: () => undefined, redraw: draw, onChange: () => undefined, reveal: () => undefined },
  arrived: () => undefined,
  onError: (error) => errors.push(String(error)),
});
store.subscribe(['aero', 'altitude', 'filter'], (_, changed) => aero.stateChanged(changed));

const AIRPORT = {
  ...{ airport: 'XXAA', iata: null, kind: 'large', name: 'Test', municipality: null },
  ...{ longitude: 10, latitude: 50 },
};
const HALF_RUNWAY = 0.02;
const RUNWAY = [
  { runway: '09', opposite: '27', from: 10 - HALF_RUNWAY, to: 10 + HALF_RUNWAY, heading: 90 },
  { runway: '27', opposite: '09', from: 10 + HALF_RUNWAY, to: 10 - HALF_RUNWAY, heading: 270 },
].map(({ from, to, ...rest }) => ({
  ...{ ...rest, airport: 'XXAA', latitude: 50, end_latitude: 50, width_m: 60 },
  ...{ longitude: from, end_longitude: to },
}));

function draw(): void {
  const { offsetWidth, offsetHeight } = map.getContainer();
  const { zoom } = store.get().camera;
  const scene = {
    style,
    zoom,
    size: [offsetWidth, offsetHeight] as const,
    altitudeScale,
    beforeId: undefined,
  };
  const { fills, lines, labels } = aero.layers(scene);
  overlay.setProps({ layers: [...fills, ...lines, ...labels] });
}

interface Deck {
  getViewports(): { project(position: number[]): number[] }[];
}
const deck = () => (overlay as unknown as { _deck: Deck })._deck;
const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));

interface Scene {
  camera?: Partial<Camera>;
  view?: Partial<AeroView>;
  state?: Partial<ViewerState>;
  altitudeScale?: number;
}

/** Applies a change, waits for what it loads, and draws some frames. */
async function show({
  camera,
  view,
  state,
  altitudeScale: scale = altitudeScale,
}: Scene = {}): Promise<void> {
  altitudeScale = scale;
  const before = store.get();
  store.set({ ...state, camera: { ...before.camera, ...camera }, aero: { ...before.aero, ...view } });
  const { longitude, latitude, ...rest } = store.get().camera;
  map.jumpTo({ center: [longitude, latitude], ...rest });
  await aero.reload();
  do await new Promise((resolve) => setTimeout(resolve, 50));
  while (aero.loading);
  draw();
  while (deck().getViewports().length === 0) await nextFrame();
  for (let i = 0; i < 8; i++) {
    map.triggerRepaint();
    await nextFrame();
  }
}

/** Fills the server with one set of a new date and shows it, without names. */
async function fill(set: (typeof sets)[string], scene: Scene): Promise<void> {
  const id = `test/XX/${++date}`;
  for (const old of Object.keys(sets)) delete sets[old];
  sets[id] = set;
  await show({ ...scene, view: { sets: [id], labels: false, ...scene.view } });
}
const airspaces = (rows: VolumeRow[], scene: Scene = {}): Promise<void> =>
  fill({ airspaces: rows, procedures: [] }, scene);
const procedures = (rows: ProcedureRow[], scene: Scene = {}): Promise<void> =>
  fill({ airspaces: [], procedures: rows }, scene);

/** Place of a position in pixels from the top left corner. */
function place(longitude: number, latitude: number, metres = 0): [number, number] {
  const [x, y] = deck()
    .getViewports()[0]!
    .project([longitude, latitude, metres * altitudeScale]);
  return [x!, y!];
}

function pixels() {
  const { width, height } = gl.canvas;
  const data = new Uint8Array(4 * width * height);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, data);
  /** Red, green and blue. */
  const color = (x: number, y: number): number[] => {
    const at = 4 * ((height - 1 - Math.floor(y)) * width + Math.floor(x));
    return [data[at]!, data[at + 1]!, data[at + 2]!];
  };
  /** 0 is black. */
  const light = (x: number, y: number): number => Math.max(...color(x, y));
  return { width, height, light, color };
}

function lightAt(longitude: number, latitude: number, metres = 0): number {
  return pixels().light(...place(longitude, latitude, metres));
}

/** Middle of a line that crosses a row of pixels, weighted by brightness. */
function lineInRow(y: number, from: number, to: number): number {
  const { light } = pixels();
  let [sum, weight] = [0, 0];
  for (let x = Math.floor(from); x < to; x++) {
    sum += light(x, y) * (x + 0.5);
    weight += light(x, y);
  }
  return sum / weight;
}

const count = (): number => {
  const { width, height, light } = pixels();
  let lit = 0;
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) if (light(x, y) > 0) lit++;
  return lit;
};

const api = {
  ...{
    aero,
    store,
    map,
    overlay,
    gl,
    errors,
    memory,
    sets,
    square,
    show,
    airspaces,
    procedures,
    place,
    draw,
    nextFrame,
  },
  ...{ pixels, lightAt, lineInRow, count, HALF_RUNWAY },
};
export type AeroPage = typeof api;
Object.assign(window, { stage: api });
