import type {
  AeroAnswer,
  AeroIssue,
  AeroSetInfo,
  AeroView,
  Airspace,
  AirspaceVolume,
} from '@visualizair/sdk';
import { describe, expect, it } from 'vitest';
import { shownGroups, shownProcedureKinds } from '../src/airspace/AirspaceLegend';
import { issueGroups } from '../src/airspace/issues';
import { limitsOf, openLimits } from '../src/airspace/limits';
import { aeroSourceText, dateWarning, doubled, isElsewhere, licenceWarning } from '../src/airspace/sets';
import { fullName, kindName, kindText } from '../src/airspace/words';

const day = (text: string) => Date.parse(text) / 1000;
const recording = { start: day('2026-09-18'), end: day('2026-09-19') };
const set = (change: Partial<AeroSetInfo>): AeroSetInfo =>
  ({
    ...{ id: 'openaip/DE/2026-12-24', source: 'openaip', title: 'Germany', country: 'DE', added: false },
    ...{ retrieved: '2026-12-24', effectiveFrom: null, effectiveTo: null, publisher: null },
    ...{ licence: 'CC BY-NC 4.0: not for commercial use', terms: null, kinds: [], procedures: [] },
    counts: { airspaces: 3, navaids: 0, points: 0, procedures: 0, rejected: 0, warnings: 0 },
    ...change,
  }) as AeroSetInfo;
const answer = (...sets: AeroSetInfo[]) =>
  ({ online: true, sources: [{ id: 'openaip', title: 'openAIP' }], sets }) as unknown as AeroAnswer;
const view = (change: Partial<AeroView>) =>
  ({
    sets: [],
    airspaces: true,
    kinds: null,
    classes: null,
    airports: false,
    runways: false,
    ...change,
  }) as AeroView;

describe('warnings', () => {
  it('come if recording and data are more than two months apart, before or after', () => {
    expect(dateWarning(set({}), recording)).toBe('Airspaces of 24 Dec 2026, recording of Fri 18 Sep 2026.');
    expect(dateWarning(set({ retrieved: '2026-10-20' }), recording)).toBeNull();
    expect(dateWarning(set({ retrieved: '2026-05-01' }), recording)).toContain('1 May 2026');
  });
  it('say what the data is about', () => {
    const counts = (airspaces: number, procedures: number, points: number) =>
      dateWarning(
        set({ counts: { airspaces, procedures, points, navaids: 0, rejected: 0, warnings: 0 } }),
        recording,
      )!.split(' of ')[0];
    expect(counts(0, 12, 4)).toBe('Procedures');
    expect(counts(3, 12, 4)).toBe('Airspaces and procedures');
    expect(counts(0, 0, 4)).toBe('Navaids and points');
  });
  it('do not come for old data that was still valid', () => {
    const old = { effectiveFrom: '2026-01-01' };
    expect(dateWarning(set({ ...old, effectiveTo: '2026-10-01' }), recording)).toBeNull();
    expect(dateWarning(set(old), recording)).not.toBeNull();
  });
  it('name a missing date of an own file, whenever it was added', () => {
    const own = set({ added: true, retrieved: '2026-09-18' });
    expect(dateWarning(own, recording)).toContain('No date is known');
  });
  it('name a missing licence, or the terms of use that the file has instead', () => {
    expect(licenceWarning(set({}))).toBeNull();
    expect(licenceWarning(set({ licence: null }))).toContain('licence is not known');
    expect(licenceWarning(set({ licence: null, terms: 'Only for training.' }))).toContain('terms of use');
  });
});

it('names the sources of what is shown, each once', () => {
  const list = answer(set({}), set({ id: 'openaip/AT/2026-12-24', title: 'Austria', country: 'AT' }));
  expect(aeroSourceText(list, view({}))).toBe('');
  const both = view({ sets: ['openaip/DE/2026-12-24', 'openaip/AT/2026-12-24'], runways: true });
  expect(aeroSourceText(list, both)).toBe('Airspaces: openAIP (CC BY-NC 4.0). Airports: OurAirports');
  expect(aeroSourceText(list, both, true)).toContain('Germany, 24 Dec 2026; openAIP');
  const own = set({ id: 'own/x/1', added: true, publisher: 'DFS', licence: null });
  expect(aeroSourceText(answer(own), view({ sets: ['own/x/1'] }))).toBe(
    'Airspaces: DFS (licence not stated)',
  );
  expect(aeroSourceText(answer({ ...own, terms: 'Ask us' }), view({ sets: ['own/x/1'] }))).toBe(
    'Airspaces: DFS (see the terms in the file)',
  );
  const counts = { airspaces: 0, procedures: 2, navaids: 0, points: 4, rejected: 0, warnings: 0 };
  const shown = view({ sets: ['openaip/DE/2026-12-24', 'own/x/1'] });
  expect(aeroSourceText(answer(set({}), { ...own, counts }), shown)).toBe(
    'Airspaces: openAIP (CC BY-NC 4.0). Procedures: DFS (licence not stated)',
  );
});

it('says when a country is shown twice', () => {
  expect(doubled([set({}), set({ id: 'own/DE/1' }), set({ country: 'AT', title: 'Austria' })])).toEqual([
    'Germany',
  ]);
  expect(doubled([set({ country: null }), set({ country: null })])).toEqual([]);
  // Own routes in the country of a download cover no airspace.
  const counts = { airspaces: 0, procedures: 2, navaids: 0, points: 4, rejected: 0, warnings: 0 };
  expect(doubled([set({}), set({ id: 'files/routes/1', counts })])).toEqual([]);
});

it('explains only groups of which something can be on the map', () => {
  const kinds: AeroSetInfo['kinds'] = [
    { kind: 'danger', group: 'special_use', airspaces: 3 },
    { kind: 'ctr', group: 'controlled', airspaces: 2 },
    { kind: 'fir', group: 'region', airspaces: 1 },
  ];
  const groups = (change: Partial<AeroView>) =>
    shownGroups(answer(set({ kinds })), view({ sets: ['openaip/DE/2026-12-24'], ...change })).map(
      ({ group }) => group,
    );
  expect(groups({})).toEqual(['controlled', 'special_use']);
  expect(groups({ kinds: ['fir'] })).toEqual(['region']);
  expect(groups({ airspaces: false })).toEqual([]);
  expect(groups({ sets: [] })).toEqual([]);
});

it('explains only procedures of which something can be on the map', () => {
  const procedures: AeroSetInfo['procedures'] = [
    { kind: 'sid', procedures: 9, drawn: 4 },
    { kind: 'star', procedures: 3, drawn: 0 },
    { kind: 'approach', procedures: 5, drawn: 5 },
  ];
  const kinds = (change: Partial<AeroView>) =>
    shownProcedureKinds(
      answer(set({ procedures })),
      view({ sets: ['openaip/DE/2026-12-24'], procedures: true, procedureKinds: null, ...change }),
    ).map(({ kind }) => kind);
  expect(kinds({})).toEqual(['sid']);
  expect(kinds({ procedureKinds: ['approach', 'star'] })).toEqual(['approach']);
  expect(kinds({ procedures: false })).toEqual([]);
});

const limit = (metres: number | null, text: string, basis = 'pressure') =>
  ({ metres, text, basis }) as AirspaceVolume['lower'];

it('takes the outermost limits of all parts', () => {
  const parts = [
    { lower: limit(762, '2500 ft MSL'), upper: limit(3048, 'FL 100'), icaoClass: 'D' },
    { lower: limit(0, 'GND'), upper: limit(1067, '3500 ft MSL'), icaoClass: 'C' },
  ];
  expect(limitsOf(parts)).toEqual({ lower: 'GND', upper: 'FL 100' });
  const open = {
    lower: limit(3048, 'FL 100'),
    upper: limit(null, 'unlimited', 'unlimited'),
    icaoClass: null,
  };
  expect(limitsOf([...parts, open]).upper).toBe('unlimited');
  const missing = { ...open, upper: limit(null, 'not published', 'missing') };
  expect(limitsOf([missing]).upper).toBe('not published');
  // A part with a number says more than one without.
  expect(limitsOf([missing, ...parts]).upper).toBe('FL 100');
});

it('says which heights count where a limit is not published', () => {
  const known = { lower: limit(0, 'GND'), upper: limit(3048, 'FL 100'), icaoClass: null };
  const missing = limit(null, 'not published', 'missing');
  expect(openLimits([known])).toBeNull();
  expect(openLimits([known, { ...known, upper: missing }])).toContain('every height above');
  expect(openLimits([{ ...known, lower: missing }])).toContain('every height below');
  expect(openLimits([{ ...known, lower: missing, upper: missing }])).toContain('no limits in height');
});

it('says which of several airspaces with one name', () => {
  const airspace = (name: string, kind: string, icaoClass: string) =>
    fullName({ name, kind, activity: null, volumes: [{ icaoClass }] } as unknown as Airspace);
  expect(airspace('TESTSTADT', 'ctr', 'D')).toBe('TESTSTADT (CTR, class D)');
  expect(airspace('TESTSTADT', 'class_area', 'C')).toBe('TESTSTADT (Class C)');
  expect(airspace('CTR TESTSTADT', 'ctr', 'D')).toBe('CTR TESTSTADT');
});

it('names kinds and classes', () => {
  const airspace = (kind: string, classes: (string | null)[], activity: string | null = null) =>
    kindText({ kind, activity, volumes: classes.map((icaoClass) => ({ icaoClass })) } as unknown as Airspace);
  expect(airspace('ctr', ['D'])).toBe('CTR, class D');
  expect(airspace('tma', ['D', 'C', 'D'])).toBe('TMA, class C, D');
  expect(airspace('class_area', ['E'])).toBe('Class E');
  expect(airspace('restricted', [null])).toBe('Restricted');
  expect(airspace('activity', [null], 'hang_gliding')).toBe('Hang gliding');
  expect(kindName('glider_corridor')).toBe('Glider corridor');
});

it('groups the report by reason, what is missing first', () => {
  const issue = (severity: AeroIssue['severity'], code: string): AeroIssue => ({
    ...{ severity, code, name: '', detail: '', file: '' },
  });
  const groups = issueGroups([
    ...Array.from({ length: 150 }, () => issue('warning', 'shape_repaired')),
    issue('info', 'not_read_yet'),
    issue('rejected', 'unknown_unit'),
  ]);
  expect(groups.map(({ title, entries, more }) => [title, entries.length, more])).toEqual([
    ['Unknown unit', 1, 0],
    ['Shape repaired', 100, 50],
    ['Not read yet', 1, 0],
  ]);
});

describe('isElsewhere', () => {
  const germany: [number, number, number, number] = [6, 47, 15, 55];
  it('compares two areas', () => {
    expect(isElsewhere([-9, 36, 4, 44], germany)).toBe(true);
    expect(isElsewhere([14, 50, 24, 55], germany)).toBe(false);
    expect(isElsewhere([6, 56, 15, 60], germany)).toBe(true);
    expect(isElsewhere(null, germany)).toBe(false);
  });
  it('understands areas on both sides of 180 degrees', () => {
    const newZealand: [number, number, number, number] = [160, -60, -170, -20];
    expect(isElsewhere(newZealand, [174, -42, 176, -40])).toBe(false);
    expect(isElsewhere(newZealand, [-175, -42, -172, -40])).toBe(false);
    expect(isElsewhere(newZealand, [150, -42, 155, -40])).toBe(true);
  });
});
