// @vitest-environment happy-dom
import { act, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import type { AeroAnswer, AeroSetInfo, Airspace, DatasetSummary } from '@visualizair/sdk';
import { AirspaceCard } from '../src/airspace/AirspaceCard';
import { AirspaceSidebar, NoAirspaces } from '../src/airspace/AirspaceMode';
import type { AeroWork } from '../src/airspace/useAeroWork';
import { ServicesContext } from '../src/hooks';
import { captionAlone } from '../src/picture/PictureMenu';
import { Attribution } from '../src/status/Attribution';
import { Help } from '../src/topbar/Help';
import { TopBar } from '../src/topbar/TopBar';
import { ViewsMenu } from '../src/topbar/ViewsMenu';
import { standInViewer } from './viewer';

const SET = {
  ...{ id: 'openaip/DE/2026-12-28', source: 'openaip', country: 'DE', title: 'openAIP Germany' },
  ...{ added: false, licence: 'CC BY-NC 4.0', terms: null, attribution: null, publisher: null },
  ...{ effectiveFrom: null, effectiveTo: null, retrieved: '2020-01-01', box: [5, 47, 15, 55] },
  counts: { airspaces: 3, navaids: 0, points: 0, procedures: 0, rejected: 0, warnings: 0 },
  kinds: [{ kind: 'ctr', group: 'controlled', airspaces: 3 }],
  ...{ procedures: [], classes: [], pointKinds: [] },
} as unknown as AeroSetInfo;
const ZONE = {
  ...{ ref: { set: SET.id, uid: 'z', name: 'Zone' }, name: 'Zone', kind: 'ctr', group: 'controlled' },
  ...{ designator: null, activity: null, activation: null, remarks: null, sourceType: null, volumes: [] },
} as unknown as Airspace;
const answerOf = (sets: AeroSetInfo[], online = true): AeroAnswer =>
  ({
    ...{ sets, damaged: [], online },
    sources: [{ id: 'openaip', title: 'openAIP', url: 'https://www.openaip.net', countries: [] }],
  }) as unknown as AeroAnswer;
const work = (change: Partial<AeroWork> = {}): AeroWork => ({
  ...{ job: null, problem: null, fetch: vi.fn(), cancel: vi.fn(), forget: vi.fn() },
  ...change,
});

const ended: (() => void)[] = [];
afterEach(() => ended.splice(0).forEach((end) => end()));

async function show(page: ReactNode, answer = answerOf([]), sets: string[] = []) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  // happy-dom knows neither of the two.
  HTMLDialogElement.prototype.showModal ??= () => undefined;
  localStorage.clear();
  const { viewer, store } = standInViewer();
  const aero = {
    ...{ answer, loading: false, missing: [], shownCount: 3, vfrReports: [] },
    onChange: () => () => undefined,
    at: () => [ZONE],
    counts: () => ({ kinds: new Map(), classes: new Map() }),
    find: () => ({ airspaces: [], more: 0 }),
    findAirports: () => [],
    flyToSet: vi.fn(),
  };
  Object.assign(viewer, { aero, style: null, mode: 'dark', foreignMap: null });
  viewer.exploreAirspace();
  store.set({ aero: { ...store.get().aero, sets } });
  const element = document.body.appendChild(document.createElement('div'));
  const root = createRoot(element);
  ended.push(() => {
    act(() => root.unmount());
    element.remove();
  });
  await act(async () => root.render(<ServicesContext value={{ viewer } as never}>{page}</ServicesContext>));
  const button = (name: string | RegExp) =>
    [...element.querySelectorAll('button')].find((entry) => {
      const text = entry.getAttribute('aria-label') ?? entry.textContent;
      return typeof name === 'string' ? text === name : name.test(text);
    });
  /** The browser opens a popover, happy-dom does not. */
  const unfold = (name: RegExp) =>
    act(async () => {
      const panel = document.getElementById(button(name)!.getAttribute('popovertarget')!)!;
      panel.hidePopover = () => undefined;
      panel.dispatchEvent(Object.assign(new Event('toggle'), { newState: 'open' }));
    });
  return { element, viewer, store, aero, button, unfold };
}

const bar = (change: Partial<Parameters<typeof TopBar>[0]> = {}) => {
  const none = () => undefined;
  const calls = { onOpen: vi.fn(), onExplore: vi.fn() };
  const node = (
    <TopBar
      {...{ datasets: [], current: null, hasMenu: true, sidebar: true, importing: null, exporting: null }}
      {...{ onSidebar: none, onHelp: none, onNotice: none, onImport: none, onExport: none, ...calls }}
      {...{ onDownload: null, downloads: [] }}
      {...change}
    />
  );
  return { node, ...calls };
};

it('has a menu without a recording that leads back to one', async () => {
  const datasets = [{ id: 'day', title: 'Day', start: 0, end: 60, flights: 3 }] as DatasetSummary[];
  const { node, onOpen, onExplore } = bar({ datasets });
  const { element, button, unfold } = await show(node);
  expect(button(/^Airspace only/)!.textContent).toBe('Airspace only');
  await unfold(/^Airspace only/);
  const entry = button(/^Airspace onlyNo flights, only airspaces and procedures$/)!;
  expect(entry.getAttribute('aria-current')).toBe('true');
  // It is open already.
  await act(async () => entry.click());
  expect(onExplore).not.toHaveBeenCalled();
  await act(async () => button(/^Day/)!.click());
  expect(onOpen).toHaveBeenCalledWith('day');
  expect(element.textContent).toContain('Import files…');
});

it('says in the menu that there is no recording yet', async () => {
  const { element, unfold } = await show(bar({ onImport: null }).node);
  await unfold(/^Airspace only/);
  expect(element.textContent).toContain('There is no recording here yet.');
  expect(element.textContent).not.toContain('Import files');
});

it('offers no saved views without a recording, but a fresh start', async () => {
  const { element, viewer, button, unfold } = await show(<ViewsMenu dataset={null} onNotice={vi.fn()} />);
  await unfold(/^Views$/);
  expect(element.querySelector('form')).toBeNull();
  await act(async () => button(/^Start fresh/)!.click());
  expect(viewer.startFresh).toHaveBeenCalled();
});

it('explains only the keys that work', async () => {
  const { element } = await show(
    <Help place="airspace" canImport canDownload={false} open onClose={() => undefined} />,
  );
  expect([...element.querySelectorAll('kbd')].map(({ textContent }) => textContent)).toEqual(
    ['F', '2', '3', 'A', 'H', 'Esc', '?'], // prettier-ignore
  );
  expect(element.textContent).not.toMatch(/flight|track|timeline/i);
});

it('tells a newcomer what to do, and how if the panel is closed', async () => {
  const open = vi.fn();
  const first = await show(<NoAirspaces work={work()} canAddFile onOpenPanel={open} />);
  expect(first.element.textContent).toContain('Choose a country in the side panel');
  await act(async () => first.button('Choose a country')!.click());
  expect(open).toHaveBeenCalled();
  const closed = <NoAirspaces work={work()} canAddFile onOpenPanel={null} />;
  expect((await show(closed, answerOf([], false))).element.textContent).toBe(
    'There are no airspaces on this computer yet. Add a file of your own in the side panel.',
  );
  expect((await show(closed, answerOf([SET]))).element.textContent).toContain('Tick a country');
  expect((await show(closed, answerOf([SET]), [SET.id])).element.textContent).toBe('');
  const busy = <NoAirspaces work={work({ job: {} as never })} canAddFile onOpenPanel={null} />;
  expect((await show(busy)).element.textContent).toBe('');
});

it('shows only what belongs to airspaces in the side panel, with an altitude band', async () => {
  const panel = <AirspaceSidebar work={work()} onAddFile={null} />;
  const { element, store } = await show(panel, answerOf([SET]), [SET.id]);
  expect(element.querySelector('[role=tab]')).toBeNull();
  // The date of 2020 is only a warning beside a recording.
  expect(element.textContent).not.toMatch(/recording/i);
  expect(element.textContent).toContain('Click the map to see which ones are at a place.');
  const slider = element.querySelector<HTMLElement>('[role=slider][aria-label="Altitude, upper limit"]')!;
  await act(async () =>
    slider.dispatchEvent(new KeyboardEvent('keydown', { key: 'PageDown', bubbles: true })),
  );
  expect(store.get().altitude[1]).toBeCloseTo(45_000 * 0.3048, 0);
  expect(element.textContent).toContain('Only airspaces that reach into the band are shown.');
});

it('goes to the first set that is switched on', async () => {
  const panel = <AirspaceSidebar work={work()} onAddFile={null} />;
  const { element, aero } = await show(panel, answerOf([SET]));
  await act(async () => element.querySelector<HTMLInputElement>('.aero-set input')!.click());
  expect(aero.flyToSet).toHaveBeenCalledWith(SET.id);
});

it('does not offer an airspace as a filter without flights', async () => {
  const page = <AirspaceCard place={{ longitude: 9, latitude: 51 }} onClose={() => undefined} />;
  const { button, store } = await show(page, answerOf([SET]), [SET.id]);
  await act(async () => button(/Zone/)!.click());
  expect(button(/Go to/)).toBeDefined();
  expect(button('Only flights through it')).toBeUndefined();
  await act(async () => store.set({ dataset: 'day' }));
  expect(button('Only flights through it')).toBeDefined();
});

it('names the source of the airspaces, on the map and in a picture', async () => {
  const { element, viewer, store } = await show(<Attribution detail={null} />, answerOf([SET]), [SET.id]);
  expect(element.querySelector('button')!.textContent).toContain('Airspaces: openAIP (CC BY-NC 4.0)');
  expect(element.textContent).not.toContain('Data:');
  store.set({ altitude: [null, 5000 * 0.3048] });
  const caption = captionAlone(viewer);
  expect(caption).toMatchObject({
    ...{ title: '', period: '', flights: '', filters: 'Altitude up to 5,000 ft' },
    legends: [{ title: 'Airspaces', note: '', entries: [{ label: 'Controlled' }] }],
  });
  expect(caption.source).toMatch(/^Airspaces: openAIP \(CC BY-NC 4\.0\), openAIP Germany, 1 Jan 2020\./);
  expect(caption.source).toMatch(/Map: Natural Earth\. Made with visualizAIR\.$/);
});
