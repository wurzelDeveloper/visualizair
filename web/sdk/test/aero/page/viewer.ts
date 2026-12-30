/** The whole viewer on a black map, with a server that answers from here: one recording of one flight, and one set. */
import { watchMemory } from '../../../../tracks/test/page/memory.ts';
import { chunkOf, EPOCH } from '../../../../tracks/test/flights.ts';
import { Api } from '../../../src/api.ts';
import type { AeroSetInfo } from '../../../src/aero/types.ts';
import type { DatasetDetail, StyleAnswer, ViewerEvents } from '../../../src/types.ts';
import { Viewer } from '../../../src/viewer.ts';
import styles from '../../../../../packages/visualizair/tests/style_default.json';
import { flightsOf } from '../../table.ts';
import { airspaceBytes, procedureBytes, setInfo, square, type VolumeRow } from '../sets.ts';

const memory = watchMemory();
/** The set is around 10 E 50 N, the flight goes from 20 to 21 E at 50 N. */
const SET = 'test/XX/2026-01-01';
const AIRSPACES: VolumeRow[] = [
  { uid: 'low', name: 'LOW', upper_m: 1000, polygons: [[square(9.8, 49.8, 0.4)]] },
  { uid: 'high', name: 'HIGH', lower_m: 5000, upper_m: 9000, polygons: [[square(10.4, 49.8, 0.4)]] },
];
/** Off at first. */
const PROCEDURES = procedureBytes([
  {
    ...{ uid: 'sid', name: 'SID' },
    legs: [
      {
        path: [
          [10, 50.1],
          [10.8, 50.1],
        ],
      },
    ],
  },
]);
const COUNTS = { ...setInfo(SET).counts, procedures: 1 };
const DETAIL: DatasetDetail = {
  ...{ id: 'day', title: 'Day', version: 'v1', start: EPOCH, end: EPOCH + 3600, flights: 1 },
  ...{ box: [20, 49.9, 21, 50.1], sources: [], gaps: [], extraFlightColumns: [], manifest: {} },
  points: { '30s': 2, '5s': 2, raw: 2 },
  chunks: [
    {
      ...{ key: 'day/00', epoch: EPOCH, start: EPOCH, end: EPOCH + 3600, firstFlight: 0, endFlight: 1 },
      points: { '30s': 2, '5s': 2, raw: 2 },
    },
  ],
};
const later = (longitude: number, time: number) => ({ lon: longitude, lat: 50, time, altitude: 3000 });

const server = {
  sets: [setInfo(SET, { box: [9.8, 49.8, 10.8, 50.2], counts: COUNTS })] as AeroSetInfo[],
};

class Answers extends Api {
  send: Parameters<Api['events']>[0] = () => undefined;
  override dataset = async () => DETAIL;
  override flights = async () =>
    flightsOf({
      ...{ flight_id: [7], start: [EPOCH], end: [EPOCH + 3600], callsign: ['TEST1'] },
      ...{ altitude_min_m: [3000], altitude_max_m: [3000], west: [20], east: [21], south: [50], north: [50] },
    });
  override chunk: Api['chunk'] = async (_id, key, level) => ({
    ...chunkOf([{ flight: 0, points: [later(20, 0), later(21, 3600)] }]),
    ...{ key, level },
  });
  override flight = async (_id: string, flightId: number) => ({
    ...{ id: flightId, length: 2, kinds: {} },
    columns: { timestamp: [EPOCH, EPOCH + 3600], longitude: [20, 21], latitude: [50, 50] },
  });
  override airborne = async () => ({
    ...{ flight: new Int32Array(), start: new Float64Array(), end: new Float64Array() },
    altitudeEnd: new Float32Array(),
  });
  override datasets = async () => [DETAIL];
  override plugins = async () => ({ plugins: [], problems: [] });
  override aero = async () => ({
    ...{ online: true, sources: [], sets: server.sets, damaged: [], countries: [] },
  });
  override aeroTable: Api['aeroTable'] = async (_set, table) => {
    if (table === 'procedures') return PROCEDURES.procedures;
    if (table === 'procedure_legs') return PROCEDURES.legs;
    return table === 'procedure_lines' ? PROCEDURES.lines : airspaceBytes(AIRSPACES);
  };
  override events: Api['events'] = (onEvent) => {
    this.send = onEvent;
    return () => undefined;
  };
}

const answers = new Answers();
const BLACK = {
  ...{ version: 8, sources: {} },
  layers: [{ id: 'back', type: 'background', paint: { 'background-color': '#000' } }],
};
const viewer = new Viewer(document.getElementById('map')!, {
  api: answers,
  style: styles as unknown as StyleAnswer,
  config: {
    version: 'test',
    basemap: { style: `data:application/json,${encodeURIComponent(JSON.stringify(BLACK))}` },
    imports: {} as never,
  },
});
const errors: string[] = [];
viewer.on('error', ({ message, detail }) => errors.push(`${message}: ${detail}`));
const events: unknown[] = [];
viewer.on('dataset', (open) => events.push(['dataset', open?.detail.id ?? null, viewer.place]));
viewer.on('place', (place) => events.push(['place', place, viewer.current?.detail.id ?? null]));
const clicks: ViewerEvents['click'][] = [];
viewer.on('click', (click) => clicks.push(click));
const hovers: string[][] = [];
viewer.on('procedureHover', (hover) => hovers.push(hover?.procedures.map(({ name }) => name) ?? []));
const { aero } = viewer.store.get();
viewer.store.set({ theme: 'dark', aero: { ...aero, sets: [SET], labels: false, procedures: false } });

interface Inside {
  stage: { map: import('maplibre-gl').Map };
}
const map = () => (viewer as unknown as Inside).stage.map;
const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Until everything is loaded and drawn, and the map rests. */
async function settled(): Promise<void> {
  do await pause(100);
  while (viewer.aero.loading || map().isMoving() || !map().isStyleLoaded());
  await pause(300);
}

/** How many pixels are not black, at full size and as the user sees it. */
async function lit(): Promise<number> {
  const picture = await createImageBitmap(await viewer.screenshot());
  const context = new OffscreenCanvas(picture.width, picture.height).getContext('2d')!;
  context.drawImage(picture, 0, 0);
  const { data } = context.getImageData(0, 0, picture.width, picture.height);
  let count = 0;
  for (let i = 0; i < data.length; i += 4) if (data[i]! + data[i + 1]! + data[i + 2]! > 60) count++;
  return count;
}

const pixelOf = (longitude: number, latitude: number): [number, number] => {
  const { x, y } = map().project([longitude, latitude]);
  return [x, y];
};
const loseContext = () =>
  map().getCanvas().getContext('webgl2')!.getExtension('WEBGL_lose_context')!.loseContext();
const camera = () => viewer.store.get().camera;

const api = {
  ...{ viewer, server, answers, errors, events, clicks, hovers, memory, map, pause, settled, lit, pixelOf },
  ...{ loseContext, camera, SET, EPOCH },
};
export type ViewerPage = typeof api;
Object.assign(window, { stage: api });
