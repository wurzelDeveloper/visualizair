// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import {
  createStore,
  DEFAULT_AERO,
  type AeroInspection,
  type AeroSetInfo,
  type Job,
  type ViewerState,
} from '@visualizair/sdk';
import { AddForm } from '../src/airspace/AddForm';
import { olderVersion } from '../src/airspace/replace';
import { type AeroAdd, useAeroAdd } from '../src/airspace/useAeroAdd';
import { ServicesContext } from '../src/hooks';

const set = (id: string, title: string, change: Partial<AeroSetInfo> = {}) =>
  ({
    ...{ id, title, added: true, country: 'DE', publisher: 'Me', licence: 'CC0', attribution: null },
    ...{ effectiveFrom: '2026-12-01', retrieved: '2026-12-02' },
    ...change,
  }) as AeroSetInfo;
const OLD = set('files/vfr-routes/2026-12-01', 'VFR routes');

const found: AeroInspection = {
  ...{ reader: 'geojson', title: 'GeoJSON', contents: [], confirm: [], notes: [] },
  proposed: {
    ...{ title: 'vfr routes', country: null, publisher: null, licence: null, attribution: null },
    effectiveFrom: '2026-12-29',
  },
  options: {
    properties: {
      default_line_kind: { enum: ['vfr_route', 'sid', 'new_kind'], default: 'vfr_route', title: 'Lines' },
    },
  },
};

async function form(sets: AeroSetInfo[], old: AeroSetInfo | null) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const onAdd = vi.fn();
  const aero = {
    answer: { sets, countries: [{ code: 'DE', name: 'Germany' }] },
    onChange: () => () => undefined,
  };
  const place = document.body.appendChild(document.createElement('div'));
  await act(() =>
    createRoot(place).render(
      <ServicesContext value={{ viewer: { aero } } as never}>
        <AddForm {...{ found, old, onAdd }} busy={false} mistake={null} onBack={vi.fn()} />
      </ServicesContext>,
    ),
  );
  const box = () => place.querySelector<HTMLInputElement>('section .check input');
  const submit = place.querySelector<HTMLButtonElement>('button[type=submit]')!;
  return { place, onAdd, box, submit, send: () => act(() => submit.click()) };
}

it('finds the older version by the title or the name of the file, among own sets only', () => {
  const sets = [set('openaip/DE/1', 'Routes', { added: false }), OLD, set('files/x/1', 'Study (2)')];
  expect(olderVersion(sets, ['Routes'])).toBeNull();
  expect(olderVersion(sets, ['Something else', 'vfr routes '])).toBe(OLD);
  expect(olderVersion(sets, ['study'])?.id).toBe('files/x/1');
  expect(olderVersion(sets, [''])).toBeNull();
});

it('replaces an older version only if that is ticked, and takes over what the file does not say', async () => {
  const { place, onAdd, box, submit, send } = await form([OLD], null);
  expect(place.textContent).toContain('Replace the stored “VFR routes” of 1 Dec 2026');
  await send();
  expect(onAdd).toHaveBeenLastCalledWith(expect.anything(), found.proposed, null);
  await act(() => box()!.click());
  expect(submit.textContent).toBe('Replace');
  await send();
  expect(onAdd).toHaveBeenLastCalledWith(
    { default_line_kind: 'vfr_route' },
    { ...found.proposed, country: 'DE', publisher: 'Me', licence: 'CC0' },
    OLD.id,
  );
});

it('asks nothing if the set was chosen before the file', async () => {
  const { onAdd, box, submit, send } = await form([OLD], OLD);
  expect(box()).toBeNull();
  expect(submit.textContent).toBe('Replace');
  await send();
  expect(onAdd.mock.lastCall![1]).toMatchObject({ title: 'VFR routes', effectiveFrom: '2026-12-29' });
  expect(onAdd.mock.lastCall![2]).toBe(OLD.id);
});

it('has nothing to replace under a new title, and names kinds in words', async () => {
  const { place, box } = await form([], null);
  expect(box()).toBeNull();
  const choices = [...place.querySelectorAll('.param-form option')].map((option) => option.textContent);
  expect(choices).toEqual(['VFR route', 'SID', 'new kind']);
});

it('sends the id of the old set, and does not miss it afterwards', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const job = { id: '1', kind: 'aero', state: 'done', result: 'files/other/2026-12-29' } as Job;
  const store = createStore({
    aero: { ...DEFAULT_AERO, sets: [OLD.id, job.result!] },
  } as unknown as ViewerState);
  const start = vi.fn(async () => job);
  const show = vi.fn(async () => undefined);
  const services = {
    aero: { inspect: vi.fn(async () => found), start },
    viewer: { store, aero: { show }, jobs: { follow: async () => job } },
  };
  let add!: AeroAdd;
  function Probe() {
    add = useAeroAdd(vi.fn());
    return null;
  }
  await act(() =>
    createRoot(document.createElement('div')).render(
      <ServicesContext value={services as never}>
        <Probe />
      </ServicesContext>,
    ),
  );
  act(() => add.prepare(OLD));
  await act(() => add.choose(['/data/a.geojson']));
  expect(add.state).toMatchObject({ step: 'form', old: OLD });
  // The dialog was closed and opened for the same set: nothing is lost. For other files it begins anew.
  act(() => add.prepare(OLD));
  expect(add.state.step).toBe('form');
  await act(() => add.begin({}, found.proposed, OLD.id));
  expect(start).toHaveBeenCalledWith(expect.objectContaining({ replace: OLD.id }));
  expect(show).toHaveBeenCalledWith(job.result);
  expect(store.get().aero.sets).toEqual([job.result]);
  expect(add.state).toMatchObject({ step: 'files', old: null });

  act(() => add.prepare(OLD));
  act(() => add.prepare(null));
  await act(() => add.choose(['/data/a.geojson']));
  await act(() => add.begin({}, found.proposed, null));
  expect(start.mock.lastCall).toEqual([{ paths: ['/data/a.geojson'], options: {}, set: found.proposed }]);
});
