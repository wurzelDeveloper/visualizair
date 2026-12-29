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
  const [onAdd, onReplace] = [vi.fn(), vi.fn()];
  const aero = {
    answer: { sets, countries: [{ code: 'DE', name: 'Germany' }] },
    onChange: () => () => undefined,
  };
  const place = document.body.appendChild(document.createElement('div'));
  const root = createRoot(place);
  const render = (inspection: AeroInspection) =>
    act(() =>
      root.render(
        <ServicesContext value={{ viewer: { aero } } as never}>
          <AddForm
            {...{ found: inspection, old, onAdd, onReplace }}
            busy={false}
            mistake={null}
            onBack={vi.fn()}
          />
        </ServicesContext>,
      ),
    );
  await render(found);
  const box = () => place.querySelector<HTMLInputElement>('section .check input');
  const submit = place.querySelector<HTMLButtonElement>('button[type=submit]')!;
  const entitle = (title: string) =>
    act(() => {
      const input = place.querySelector<HTMLInputElement>('input[type=text]')!;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, title);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
  return { place, render, onAdd, onReplace, box, submit, entitle, send: () => act(() => submit.click()) };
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

it('replaces only the set for which the box was ticked, whatever the title becomes', async () => {
  const { place, onAdd, box, submit, entitle, send } = await form([set('files/study/1', 'Study'), OLD], null);
  await act(() => box()!.click());
  await entitle('Study');
  expect(place.textContent).toContain('Replace the stored “Study”');
  expect(box()!.checked).toBe(false);
  expect(submit.textContent).not.toBe('Replace');
  await send();
  expect(onAdd.mock.lastCall![2]).toBeNull();
  // The one that was meant is still meant.
  await entitle('VFR routes');
  expect(box()!.checked).toBe(true);
  await send();
  expect(onAdd.mock.lastCall![2]).toBe(OLD.id);
});

it('proposes what was chosen for the replaced set, but keeps what somebody has changed', async () => {
  const { place, render, onAdd, onReplace, box, send } = await form([OLD], null);
  const again = (initial: string): AeroInspection => ({
    ...found,
    options: {
      properties: {
        default_line_kind: { enum: ['vfr_route', 'sid', 'new_kind'], default: initial, title: 'Lines' },
      },
    },
  });
  await act(() => box()!.click());
  expect(onReplace).toHaveBeenLastCalledWith(OLD.id);
  await render(again('sid'));
  await send();
  expect(onAdd.mock.lastCall![0]).toEqual({ default_line_kind: 'sid' });
  const choice = place.querySelector<HTMLSelectElement>('.param-form select')!;
  await act(() => {
    choice.selectedIndex = 2;
    choice.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await act(() => box()!.click());
  expect(onReplace).toHaveBeenLastCalledWith(null);
  await render(again('vfr_route'));
  await send();
  expect(onAdd.mock.lastCall![0]).toEqual({ default_line_kind: 'new_kind' });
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

/** The hook behind the dialog, with a set under a new id as the result. */
async function adding(state: object = {}, get = vi.fn(async (): Promise<object | null> => ({}))) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const job = { id: '1', kind: 'aero', state: 'done', result: 'files/other/2026-12-29' } as Job;
  const store = createStore({
    ...{ aero: { ...DEFAULT_AERO, sets: [OLD.id, job.result!] }, filter: { area: null }, ...state },
  } as unknown as ViewerState);
  const start = vi.fn(async () => job);
  const show = vi.fn(async () => undefined);
  const inspect = vi.fn(async () => found);
  const services = {
    aero: { inspect, start },
    viewer: { store, aero: { show, get }, jobs: { follow: async () => job } },
  };
  const hook = {} as { add: AeroAdd };
  function Probe() {
    hook.add = useAeroAdd(vi.fn());
    return null;
  }
  await act(() =>
    createRoot(document.createElement('div')).render(
      <ServicesContext value={services as never}>
        <Probe />
      </ServicesContext>,
    ),
  );
  return { hook, job, store, start, show, inspect };
}

it('sends the id of the old set, and does not miss it afterwards', async () => {
  const { hook, job, store, start, show, inspect } = await adding();
  act(() => hook.add.prepare(OLD));
  await act(() => hook.add.choose(['/data/a.geojson']));
  expect(inspect).toHaveBeenLastCalledWith(
    { paths: ['/data/a.geojson'], options: {}, replace: OLD.id },
    expect.anything(),
  );
  expect(hook.add.state).toMatchObject({ step: 'form', old: OLD });
  // The dialog was closed and opened for the same set: nothing is lost, but the file may have been corrected.
  await act(async () => hook.add.prepare(OLD));
  expect(hook.add.state.step).toBe('form');
  expect(inspect).toHaveBeenCalledTimes(2);
  await act(() => hook.add.begin({}, found.proposed, OLD.id));
  expect(start).toHaveBeenCalledWith(expect.objectContaining({ replace: OLD.id }));
  expect(show).toHaveBeenCalledWith(job.result);
  expect(store.get().aero.sets).toEqual([job.result]);
  expect(hook.add.state).toMatchObject({ step: 'files', old: null });

  // For other files it begins anew.
  act(() => hook.add.prepare(OLD));
  act(() => hook.add.prepare(null));
  await act(() => hook.add.choose(['/data/a.geojson']));
  await act(() => hook.add.begin({}, found.proposed, null));
  expect(start.mock.lastCall).toEqual([{ paths: ['/data/a.geojson'], options: {}, set: found.proposed }]);
});

it('takes the filter by an area along to the new set, if the area is still there', async () => {
  const filter = { area: { airspace: { set: OLD.id, uid: 'zone', name: 'Zone' } } };
  const replaced = async (area: object | null) => {
    const get = vi.fn(async () => area);
    const { hook, job, store } = await adding({ filter }, get);
    act(() => hook.add.prepare(OLD));
    await act(() => hook.add.choose(['/data/a.geojson']));
    await act(() => hook.add.begin({}, found.proposed, OLD.id));
    expect(get).toHaveBeenCalledWith({ set: job.result, uid: 'zone', name: 'Zone' });
    return store.get().filter.area;
  };
  expect(await replaced({ name: 'Zone' })).toMatchObject({ airspace: { set: 'files/other/2026-12-29' } });
  expect(await replaced(null)).toBeNull();
});
