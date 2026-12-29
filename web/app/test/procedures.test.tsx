// @vitest-environment happy-dom
import { act, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  createStore,
  DEFAULT_AERO,
  type AeroApi,
  type AeroSetInfo,
  type AeroView,
  type Airspace,
  type Procedure,
  type ProcedureKind,
  type ProcedureLeg,
  type ViewerState,
} from '@visualizair/sdk';
import { MapCard, type Click } from '../src/airspace/MapCard';
import {
  choiceText,
  chosenRunways,
  isForRunways,
  legEnd,
  legWay,
  partTitle,
  procedureText,
  shownPoints,
  toggled,
  wayStart,
  withoutPath,
  withPoints,
} from '../src/airspace/procedures';
import { ProcedureSection } from '../src/airspace/ProcedureSection';
import { ServicesContext } from '../src/hooks';

const SET = 'files/procedures/2026-12-24';

const procedure = (name: string, change: Partial<Procedure> = {}): Procedure => ({
  ...{ ref: { set: SET, uid: name, name }, name, designator: null, kind: 'sid', airport: 'XXMF' },
  ...{ runways: ['05'], rnav: null, description: null, remarks: null, incomplete: null },
  ...{ sourceType: 'SID', hasPath: true, parts: [] },
  ...change,
});
const leg = (change: Partial<ProcedureLeg>): ProcedureLeg => ({
  ...{ type: 'TF', start: null, end: null, height: null, heightRule: null, speed: null, course: null },
  ...{ length: null, turn: null, flyOver: null, remarks: null, hasPath: true },
  ...change,
});
const view = (change: Partial<AeroView>): AeroView => ({ ...DEFAULT_AERO, sets: [SET], ...change });

describe('words', () => {
  it('name kind, airport and runways', () => {
    expect(procedureText(procedure('A'))).toBe('SID, XXMF, runway 05');
    expect(procedureText(procedure('A', { runways: ['05', '23'], kind: 'approach' }))).toBe(
      'Approach, XXMF, runways 05, 23',
    );
    expect(procedureText(procedure('A', { runways: [], airport: null, kind: 'vfr_route' }))).toBe(
      'VFR route',
    );
  });
  it('say where a leg leads to, also without a point at its end', () => {
    expect(legEnd(leg({ end: 'TIMBO' }))).toBe('TIMBO');
    expect(legEnd(leg({ type: 'CA' }))).toBe('Until the height');
    expect(legEnd(leg({ type: 'VM' }))).toBe('Until the controller says otherwise');
    expect(legEnd(leg({ type: 'HA' }))).toBe('Holding');
    expect(legEnd(leg({ type: null }))).toBe('Unnamed point');
    expect(legEnd(leg({ type: null }), true)).toBe('End of the line');
  });
  it('name the point where a line begins, but a holding pattern begins and ends at the same', () => {
    expect(wayStart([leg({ start: 'MF1', end: 'MF2' })])).toBe('MF1');
    expect(wayStart([leg({ start: 'MF1', end: 'MF1' })])).toBeNull();
    expect(wayStart([leg({ end: 'MF1' })])).toBeNull();
    expect(wayStart([])).toBeNull();
  });
  it('give the way there as pilots write it', () => {
    expect(legWay(leg({ turn: 'left', course: 7.4, length: 7778.4 }))).toBe('left turn, 007° true, 4.2 NM');
    expect(legWay(leg({ course: 359.8 }))).toBe('360° true');
    expect(legWay(leg({ course: 0 }))).toBe('360° true');
    expect(legWay(leg({}))).toBe('');
  });
  it('say what a part is for', () => {
    const part = (role: Procedure['parts'][number]['role'], name: string | null, runways: string[] = []) =>
      partTitle({ role, name, runways, legs: [] });
    expect(part('runway', 'RW05', ['05'])).toBe('For runway 05');
    expect(part('runway', 'RW05')).toBe('For RW05');
    expect(part('enroute', 'TIMBO')).toBe('Transition TIMBO');
    expect(part('common', null)).toBeNull();
    expect(part('missed', null)).toBe('Missed approach');
  });
  it('tell of a choice of airports and runways', () => {
    expect(choiceText(view({}))).toBe('');
    const chosen = view({ procedureAirports: ['XXMF', 'XXAB'], procedureRunways: ['XXMF/05', 'XXMF/23'] });
    expect(choiceText(chosen)).toBe('Only XXMF (runways 05, 23) and XXAB.');
    expect(choiceText({ ...chosen, procedureAirports: null })).toBe('XXMF: only runways 05, 23.');
    expect(chosenRunways(chosen, 'XXMF')).toEqual(['05', '23']);
    expect(chosenRunways(chosen, 'XXAB')).toEqual([]);
  });
});

describe('choices', () => {
  it('without any entry are no filter', () => {
    expect(toggled(null, 'XXMF')).toEqual(['XXMF']);
    expect(toggled(['XXMF', 'XXAB'], 'XXMF')).toEqual(['XXAB']);
    expect(toggled(['XXMF'], 'XXMF')).toBeNull();
  });
  it('of runways let those pass that name none', () => {
    expect(isForRunways(procedure('A'), ['23'])).toBe(false);
    expect(isForRunways(procedure('A', { runways: [] }), ['23'])).toBe(true);
    expect(isForRunways(procedure('A'), [])).toBe(true);
  });
  it('of points switch one kind, and keep new kinds visible once all are on', () => {
    const there = ['vfr', 'ifr', 'other'] as const;
    const off = view({ points: false });
    expect(shownPoints(off, there)).toEqual([]);
    const vfr = view(withPoints(off, there, 'vfr', true));
    expect(vfr).toMatchObject({ points: true, pointKinds: ['vfr'] });
    expect(shownPoints(vfr, there)).toEqual(['vfr']);
    expect(withPoints(vfr, there, 'vfr', false)).toEqual({ points: false, pointKinds: null });
    const all = view({ points: true });
    expect(withPoints(all, there, 'other', false)).toEqual({ points: true, pointKinds: ['vfr', 'ifr'] });
    const two = view({ points: true, pointKinds: ['vfr', 'ifr'] });
    expect(withPoints(two, there, 'other', true)).toEqual({ points: true, pointKinds: null });
  });
  it('count what cannot be drawn', () => {
    const procedures: AeroSetInfo['procedures'] = [
      { kind: 'sid', procedures: 9, drawn: 4 },
      { kind: 'approach', procedures: 8, drawn: 1 },
    ];
    expect(withoutPath([{ procedures }], ['sid', 'star'])).toBe(5);
  });
});

// ---------------------------------------------------------------- on the page

const info = {
  ...{ id: SET, source: 'files', title: 'Procedures', added: true, effectiveFrom: '2026-12-24' },
  ...{ publisher: 'Chart office', kinds: [], classes: [], pointKinds: [] },
  counts: { airspaces: 0, navaids: 0, points: 0, procedures: 4, rejected: 0, warnings: 0 },
  procedures: [
    { kind: 'sid', procedures: 2, drawn: 1 },
    { kind: 'approach', procedures: 1, drawn: 1 },
    { kind: 'vfr_route', procedures: 1, drawn: 1 },
  ],
} as unknown as AeroSetInfo;

const TIMBO = procedure('TIMBO 1A', {
  parts: [
    {
      ...{ name: null, role: 'common', runways: [] },
      legs: [
        leg({ type: 'IF', end: 'MF050', hasPath: false }),
        leg({
          ...{ end: 'TIMBO', height: 'at or above 4000 ft MSL', heightRule: 'at_or_above' },
          ...{ speed: 'max 220 kt', course: 51, length: 9260 },
        }),
        leg({ type: 'CF', end: 'LUMBO', height: '6000 ft MSL', length: 1852, hasPath: false }),
      ],
    },
  ],
});
const OTHER = procedure('TIMBO 1B', {
  runways: ['23'],
  hasPath: false,
  description: 'Climb straight ahead, then turn left.',
});
const ILS = procedure('ILS RWY 23', { kind: 'approach', runways: ['23'] });
const ROUTE = procedure('Route North', { kind: 'vfr_route', airport: null, runways: [] });
const ALL = [TIMBO, OTHER, ILS, ROUTE];

const zone = {
  ...{ ref: { set: SET, uid: 'zone', name: 'Zone' }, name: 'Zone', kind: 'ctr', group: 'controlled' },
  ...{ designator: null, activity: null, volumes: [] },
} as unknown as Airspace;

/** Answers like the real one as far as the page can tell. */
function standIn(store: { get(): Readonly<ViewerState> }) {
  const chosen = (kind: ProcedureKind) =>
    (store.get().aero.procedureKinds ?? ['sid', 'vfr_route']).includes(kind);
  return {
    answer: { sets: [info], sources: [] },
    loading: false,
    shownProcedures: 2,
    at: vi.fn((): Airspace[] => []),
    get: vi.fn(async () => zone),
    highlight: vi.fn(),
    highlightProcedure: vi.fn(),
    flyToProcedure: vi.fn(),
    onChange: () => () => undefined,
    procedureCounts: () => new Map<ProcedureKind, number>([['sid', 2]]),
    procedureAirports: () => [
      {
        ...{ code: 'XXMF', name: 'Musterfeld', procedures: chosen('approach') ? 3 : 2, drawn: 1 },
        runways: [
          { name: '05', procedures: 1 },
          { name: '23', procedures: 1 },
        ],
      },
      { code: null, name: null, procedures: 1, drawn: 1, runways: [] },
    ],
    proceduresOf: (airport: string | null) => ALL.filter((entry) => entry.airport === airport),
    findProcedures: (text: string) => ({
      procedures: ALL.filter(({ name }) => name.toLowerCase().includes(text)),
      more: 3,
    }),
    getProcedure: vi.fn(async (ref: Procedure['ref']) => ALL.find(({ ref: { uid } }) => uid === ref.uid)!),
  } satisfies Partial<Record<keyof AeroApi, unknown>>;
}

const ended: (() => void)[] = [];
afterEach(() => ended.splice(0).forEach((end) => end()));

async function show(page: ReactNode, change: Partial<AeroView> = {}) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  localStorage.clear();
  const store = createStore({ aero: view(change), filter: { area: null } } as unknown as ViewerState);
  const aero = standIn(store);
  const viewer = { store, aero, style: null, mode: 'dark' };
  const place = document.body.appendChild(document.createElement('div'));
  const root = createRoot(place);
  ended.push(() => {
    act(() => root.unmount());
    place.remove();
  });
  const render = (next: ReactNode) =>
    act(async () => root.render(<ServicesContext value={{ viewer } as never}>{next}</ServicesContext>));
  await render(page);
  const button = (name: string | RegExp) =>
    [...place.querySelectorAll('button')].find((entry) => {
      const text = entry.getAttribute('aria-label') ?? entry.textContent;
      return typeof name === 'string' ? text === name : name.test(text);
    });
  const press = (name: string | RegExp) => act(async () => button(name)!.click());
  const type = (text: string) =>
    act(async () => {
      const input = place.querySelector<HTMLInputElement>('input[type=search]')!;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, text);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
  return { place, aero, store, render, button, press, type, state: () => store.get().aero };
}

describe('the section of procedures', () => {
  const section = <ProcedureSection sets={[info]} />;

  it('lists an airport with its runways and procedures by kind', async () => {
    const { place, press, button, state } = await show(section);
    expect(place.textContent).toContain('2 procedures on the map');
    expect(place.textContent).toContain('1 more has no coordinates');
    expect(button(/TIMBO 1A/)).toBeUndefined();
    await press(/^XXMF/);
    expect(button(/^Departures \(SID\)/)!.textContent).toContain('2');
    // Those that are not on the map can be found all the same.
    expect(button(/^Approaches/)!.textContent).toContain('hidden');
    expect(button(/^TIMBO 1B/)!.textContent).toContain('text only');

    await press('05');
    expect(state().procedureRunways).toEqual(['XXMF/05']);
    expect(button(/^TIMBO 1A/)).toBeDefined();
    expect(button(/^TIMBO 1B/)).toBeUndefined();
    await press('Only XXMF');
    expect(state().procedureAirports).toEqual(['XXMF']);
    expect(place.textContent).toContain('Only XXMF (runway 05).');
    await press('All airports');
    expect(state()).toMatchObject({ procedureAirports: null, procedureRunways: null });
    await press(/^XXMF/);
    expect(button(/^TIMBO 1A/)).toBeUndefined();
  });

  it('marks a procedure and goes there, unless there is nothing to see', async () => {
    const zoneRef = { ...zone.ref };
    const { press, aero, state } = await show(section, { selected: zoneRef });
    await press(/^XXMF/);
    await press(/^TIMBO 1A/);
    expect(state()).toMatchObject({ selected: null, selectedProcedure: TIMBO.ref });
    expect(aero.flyToProcedure).toHaveBeenCalledWith(TIMBO.ref);
    await press(/^TIMBO 1B/);
    expect(state().selectedProcedure).toEqual(OTHER.ref);
    expect(aero.flyToProcedure).toHaveBeenCalledTimes(1);
    await press(/^XXMF/);
  });

  it('switches kinds, and all of them back to the usual ones', async () => {
    const { place, press, state } = await show(section);
    const boxes = [...place.querySelectorAll<HTMLInputElement>('input[type=checkbox]')];
    expect(boxes.map((box) => box.checked)).toEqual([true, false, true]);
    await act(async () => boxes[1]!.click());
    expect(state().procedureKinds).toContain('approach');
    await press('Usual kinds');
    expect(state().procedureKinds).toBeNull();
  });

  it('finds airports, procedures and nothing', async () => {
    const { place, type, button } = await show(section);
    await type('muster');
    expect(button(/^XXMF/)).toBeDefined();
    expect(button(/^Without an airport/)).toBeUndefined();
    await type('timbo');
    expect(button(/^TIMBO 1A/)!.textContent).toContain('SID, XXMF, runway 05');
    expect(place.textContent).toContain('and 3 more procedures');
    await type('xxmf');
    // The code of an airport opens it.
    expect(button(/^ILS RWY 23/)).toBeDefined();
    expect(place.textContent).not.toContain('more procedures');
  });

  it('only offers to show them while they are switched off', async () => {
    const { place, press, state } = await show(section, { procedures: false });
    expect(place.textContent).toContain('All procedures are hidden');
    expect(place.querySelector('input')).toBeNull();
    await press('Show procedures');
    expect(state().procedures).toBe(true);
  });
});

describe('the card on the map', () => {
  const click: Click = { longitude: 9, latitude: 51, procedures: [TIMBO, ILS], shows: 'procedures' };
  const card = (value: Click | null, onShow = vi.fn()) => (
    <MapCard click={value} onShow={onShow} onClose={vi.fn()} />
  );

  it('tells the steps of a procedure that was chosen by its name', async () => {
    const { place } = await show(card(null), { selectedProcedure: TIMBO.ref });
    const steps = [...place.querySelectorAll('.way li')].map((entry) => entry.textContent);
    expect(steps).toEqual([
      'MF050',
      'TIMBOat or above 4000 ft MSLmax 220 kt051° true, 5.0 NM',
      'LUMBOexpected 6000 ft MSL1.0 NMnot drawn',
    ]);
    expect(place.textContent).toContain('It is no restriction.');
    expect(place.textContent).toContain('XXMF, Musterfeld');
    expect(place.textContent).toContain('Procedures, Chart office, 24 Dec 2026');
  });

  it('lists procedures first and leads to the airspaces of the same place', async () => {
    const onShow = vi.fn();
    const { place, aero, press, render, state } = await show(card(click, onShow));
    expect(place.querySelector('h2')!.textContent).toBe('2 procedures here');
    expect(place.textContent).not.toContain('airspace');
    aero.at.mockReturnValue([zone]);
    await render(card({ ...click }, onShow));
    await press(/^TIMBO 1A/);
    expect(state().selectedProcedure).toEqual(TIMBO.ref);
    await press('Show the airspace here');
    expect(onShow).toHaveBeenCalledWith('airspaces');
    expect(state().selectedProcedure).toBeNull();
    await render(card({ ...click, shows: 'airspaces' }, onShow));
    expect(place.querySelector('h2')!.textContent).toBe('1 airspace here');
    await press('Show the 2 procedures here');
    expect(onShow).toHaveBeenLastCalledWith('procedures');
  });

  it('shows what was chosen in the side panel instead of an older place', async () => {
    const { place } = await show(card(click), { selectedProcedure: OTHER.ref });
    expect(place.querySelector('h2')!.textContent).toBe('Procedure');
    expect(place.textContent).toContain('Published in words only');
    expect(place.textContent).toContain('Climb straight ahead');
  });

  it('forgets procedures of a set that is not shown any more', async () => {
    const { place } = await show(card(click), { sets: [] });
    expect(place.textContent).toBe('');
  });
});
