/** The viewer without a recording: `exploreAirspace`, and the way to it and back. */
import { expect, test as base, type Page } from '@playwright/test';
import type { ViewerPage } from './page/viewer.ts';

/** Exists in the browser, where the functions given to `run` are executed. */
declare const stage: ViewerPage;

const test = base.extend<{ run: Page['evaluate'] }>({
  run: async ({ page }, use) => {
    const messages: string[] = [];
    page.on('pageerror', (error) => messages.push(error.message));
    await page.goto('/viewer.html');
    await page.waitForFunction('window.stage');
    await use(page.evaluate.bind(page) as Page['evaluate']);
    expect(messages).toEqual([]);
    expect(await page.evaluate(() => stage.errors)).toEqual([]);
  },
});

test('nothing is drawn until there is a place, and then only the airspaces', async ({ run }) => {
  const seen = await run(async () => {
    const { viewer, settled, lit, camera } = stage;
    await settled();
    viewer.fitDataset();
    viewer.startFresh();
    await settled();
    const before = { place: viewer.place, lit: await lit(), zoom: camera().zoom };
    viewer.exploreAirspace();
    await settled();
    return { before, place: viewer.place, lit: await lit(), camera: camera(), events: stage.events };
  });
  expect(seen.before).toEqual({ place: null, lit: 0, zoom: 4 });
  expect(seen.place).toBe('airspace');
  expect(seen.lit).toBeGreaterThan(1000);
  // It went to the data.
  expect(seen.camera.longitude).toBeCloseTo(10.3, 1);
  expect(seen.camera.zoom).toBeGreaterThan(7);
  expect(seen.events).toEqual([['place', 'airspace', null]]);
});

test('a recording that closes leaves nothing behind, and opens again', async ({ run }) => {
  const seen = await run(async () => {
    const { viewer, settled, lit, camera, memory, events, EPOCH } = stage;
    const { store } = viewer;
    const held = () => [memory.buffers, memory.textures];
    // Some things are made once and kept.
    await viewer.openDataset('day');
    await settled();
    viewer.exploreAirspace();
    await settled();
    const empty = held();
    events.length = 0;

    await viewer.openDataset('day', { selection: [7], cursor: EPOCH + 1800 });
    store.set({ altitude: [2000, 4000], recurring: { days: null, from: 0, to: 80_000, zone: 'UTC' } });
    viewer.playback.play();
    await settled();
    const open = { onMap: viewer.onMap, playing: viewer.playback.playing, lit: await lit() };
    const at = camera();
    const { shownCount } = viewer.aero;
    // Both at once: the closing wins.
    const opening = viewer.openDataset('day');
    const drawing = viewer.drawPolygon();
    viewer.exploreAirspace({ camera: at, selection: [7], timeWindow: [1, 2], showTracks: false });
    await Promise.all([opening, drawing]);
    const { current, onMap, shown, periods, moments, place, playback } = viewer;
    const state = store.get();
    await settled();
    const closed = {
      ...{ current, onMap, shown, periods, moments, place, playing: playback.playing },
      // The band of heights is gone for the airspaces, too.
      airspaces: [shownCount, viewer.aero.shownCount],
      ...{ drawn: await drawing, lit: await lit(), held: held(), same: camera().longitude === at.longitude },
    };
    playback.play();
    store.set({ view: { mode: '3d', exaggeration: 20 } });
    await settled();
    const { pitch } = camera();
    viewer.exploreAirspace({ altitude: [null, 2000] });
    const again = store.get().altitude;
    await viewer.openDataset('day');
    await settled();
    return {
      ...{ empty, open, closed, state, pitch, again, events },
      ...{ back: viewer.onMap, playing: playback.playing, now: viewer.place, altitude: store.get().altitude },
    };
  });
  expect(seen.open).toMatchObject({ onMap: 1, playing: true });
  expect(seen.closed).toEqual({
    ...{ current: null, onMap: 0, shown: null, periods: null, moments: null, place: 'airspace' },
    airspaces: [0, 2],
    ...{ playing: false, drawn: null, lit: 0, held: seen.empty, same: true },
  });
  expect(seen.state).toMatchObject({
    ...{ dataset: null, cursor: null, recurring: null, altitude: [null, null], selection: [] },
    ...{ timeWindow: [0, 0], showTracks: true, playback: { speed: 60, window: null } },
  });
  expect(seen.pitch).toBeCloseTo(50);
  expect(seen.again).toEqual([null, 2000]);
  expect([seen.back, seen.playing, seen.now, seen.altitude]).toEqual([1, false, 'recording', [null, null]]);
  expect(seen.events).toEqual([
    ['dataset', 'day', 'recording'],
    ['place', 'recording', 'day'],
    ['dataset', null, 'airspace'],
    ['place', 'airspace', null],
    ['dataset', 'day', 'recording'],
    ['place', 'recording', 'day'],
  ]);
});

test('clicks, heights, pictures and a lost graphics card work without a recording', async ({ run, page }) => {
  const [x, y] = await run(async () => {
    stage.viewer.exploreAirspace();
    await stage.settled();
    return stage.pixelOf(10.6, 50);
  });
  await page.mouse.click(x!, y!);
  await page.mouse.click(x!, y!, { button: 'right' });
  const seen = await run(async () => {
    const { viewer, clicks, lit, settled, loseContext, camera, map } = stage;
    const [first] = clicks;
    const names = viewer.aero.at(first!.longitude, first!.latitude).map(({ name }) => name);
    const both = await lit();
    viewer.store.set({ altitude: [null, 2000] });
    await settled();
    const low = await lit();
    const old = map();
    loseContext();
    await settled();
    const again = await lit();
    const isNew = map() !== old;
    map().jumpTo({ center: [-60, 0], zoom: 6 });
    await settled();
    viewer.startFresh();
    await settled();
    const { altitude } = viewer.store.get();
    return {
      ...{ clicks: clicks.length, names, both, low, again, isNew, altitude, fresh: await lit() },
      ...{ longitude: camera().longitude, middle: viewer.middle()! },
    };
  });
  expect([seen.clicks, seen.names]).toEqual([2, ['HIGH']]);
  expect(seen.low).toBeLessThan(0.7 * seen.both);
  expect(seen.low).toBeGreaterThan(0);
  expect(seen.isNew).toBe(true);
  expect(seen.again).toBe(seen.low);
  expect(seen.altitude).toEqual([null, null]);
  expect(seen.fresh).toBeGreaterThan(seen.low);
  expect(seen.longitude).toBeCloseTo(10.3, 1);
  expect(seen.middle[1]).toBeCloseTo(50, 1);
});

test('procedures are found under the pointer without a recording', async ({ run, page }) => {
  const [x, y] = await run(async () => {
    const { viewer, settled, pixelOf } = stage;
    viewer.exploreAirspace();
    viewer.store.set({ aero: { ...viewer.store.get().aero, procedures: true } });
    await settled();
    return pixelOf(10.3, 50.1);
  });
  await page.mouse.move(x!, y!);
  await expect.poll(() => run(() => stage.hovers.at(-1))).toEqual(['SID']);
  await page.mouse.move(x!, y! + 60);
  await expect.poll(() => run(() => stage.hovers.at(-1))).toEqual([]);
});

test('the map goes to what arrives only if nothing of it is in sight', async ({ run }) => {
  const seen = await run(async () => {
    const { viewer, server, answers, settled, camera, map, SET } = stage;
    const all = server.sets;
    const arrive = async (sets: typeof all) => {
      server.sets = [];
      answers.send({ type: 'aero' });
      await settled();
      viewer.store.set({ aero: { ...viewer.store.get().aero, sets: [] } });
      server.sets = sets;
      answers.send({ type: 'aero' });
      await settled();
      return camera().longitude;
    };
    await viewer.openDataset('day');
    await settled();
    // A recording keeps its place.
    const withFlights = await arrive(all);
    viewer.exploreAirspace();
    await settled();
    const entered = camera().longitude;
    map().jumpTo({ center: [10.9, 50], zoom: 8 });
    const near = await arrive(all);
    viewer.exploreAirspace();
    await settled();
    const stayed = camera().longitude;
    map().jumpTo({ center: [-60, 0], zoom: 6 });
    const far = await arrive(all);
    return { withFlights, entered, near, stayed, far, sets: viewer.store.get().aero.sets, SET };
  });
  expect(seen.withFlights).toBeCloseTo(20.5, 5);
  expect(seen.entered).toBeCloseTo(10.3, 1);
  expect(seen.near).toBeCloseTo(10.9, 9);
  expect(seen.stayed).toBe(seen.near);
  expect(seen.far).toBeCloseTo(10.3, 1);
  expect(seen.sets).toEqual([seen.SET]);
});

test('Start fresh shows the whole recording and leaves the general settings', async ({ run }) => {
  const seen = await run(async () => {
    const { viewer, settled, camera, map, EPOCH } = stage;
    const { store } = viewer;
    await viewer.openDataset('day');
    await settled();
    const start = { ...store.get() };
    store.set({ style: { width: 3 } });
    const { filter } = store.get();
    store.set({ filter: { ...filter, text: 'nothing' }, altitude: [0, 10], showTracks: false });
    store.set({ timeWindow: [EPOCH + 60, EPOCH + 120], cursor: EPOCH + 120 });
    viewer.playback.play();
    map().jumpTo({ center: [0, 0], zoom: 3 });
    await settled();
    const hidden = viewer.onMap;
    viewer.startFresh();
    await settled();
    const { playing } = viewer.playback;
    return { start, now: store.get(), hidden, onMap: viewer.onMap, playing, camera: camera() };
  });
  const { camera, ...rest } = seen.now;
  expect(rest).toEqual({ ...seen.start, style: { width: 3 }, camera: undefined });
  expect(camera.longitude).toBeCloseTo(20.5);
  expect([seen.hidden, seen.onMap, seen.playing]).toEqual([0, 1, false]);
});
