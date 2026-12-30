import { describe, expect, it } from 'vitest';
import type { LabelContent, LabelEntry, LabelRow, LabelWrite, ReadLabels } from '@visualizair/sdk';
import { tableColumns } from '../../sdk/src/flightLabels/columns';
import { LoadedAttributes } from '../../sdk/src/plugin/attributeTable';
import { LabelRows } from '../../sdk/src/flightLabels/rows';
import { columnInfo, row, setInfo } from '../../sdk/test/flightLabels/server';
import { arrowBytes, flightsOf } from '../../sdk/test/table';
import { emptyText, exportRequest, FIRST_CHOICE, reasonTexts, withoutText } from '../src/exports/request';
import { withLabels } from '../src/flights/columns';
import { labelCells, orderOf } from '../src/labels/cells';
import { changedColumn, type ColumnDraft, newColumn } from '../src/labels/ColumnForm';
import { ofColumn } from '../src/labels/ofFlight';
import { canColour, closedText, contentText, saysSame, shortName } from '../src/labels/words';

const RULES = columnInfo('rules', 'choice', ['VFR', 'IFR']);
const EVENTS = columnInfo('events', 'choices', ['Holding', 'Circuit']);

describe('the words', () => {
  it('are titles and never ids', () => {
    expect(contentText(RULES, 'vfr')).toBe('VFR');
    expect(contentText(EVENTS, ['holding', 'circuit'])).toBe('Holding, Circuit');
    expect(contentText({ ...EVENTS, ordered: true }, ['circuit', 'holding'])).toBe('Circuit → Holding');
    expect(contentText({ values: [], ordered: false, unit: 'NM' }, 4.5)).toBe('4.5 NM');
    expect([true, false, null].map((value) => contentText(RULES, value))).toEqual(['Yes', 'No', 'No label']);
    // Of a value that somebody has taken out of the file by hand, only the id is left.
    expect(contentText(RULES, 'gone')).toBe('gone');
  });

  it('know when two contents are the same', () => {
    expect(saysSame(false, ['a', 'b'], ['b', 'a'])).toBe(true);
    expect(saysSame(true, ['a', 'b'], ['b', 'a'])).toBe(false);
    expect(saysSame(false, 'a', 'b')).toBe(false);
  });

  it('take a short name as the files want it', () => {
    expect([' Anna ', 'lk-2'].map(shortName)).toEqual(['anna', 'lk-2']);
    expect(['', 'Lena M', 'jörg', 'a'.repeat(21), '../x'].map(shortName)).toEqual(Array(5).fill(null));
  });

  it('say why nothing can be added', () => {
    expect(closedText(setInfo('a', []))).toBeNull();
    expect(closedText(setInfo('a', [], { anonymous: true }))).toContain('export without names');
    expect(closedText(setInfo('a', [], { writable: false }))).toContain('cannot be written');
  });

  it('offer colours only where they can be told apart', () => {
    const kinds = ['choice', 'choices', 'yesno', 'number', 'text'] as const;
    expect(kinds.filter((kind) => canColour({ kind }))).toEqual(['choice', 'yesno', 'number']);
  });
});

const entry = (id: string, by: string, value: LabelContent, more: Partial<LabelEntry> = {}): LabelEntry => ({
  ...{
    id,
    by,
    value,
    at: '2026-12-30T10:00:00Z',
    column: 'rules',
    how: 'hand',
    seen: [],
    note: '',
    from: '',
  },
  ...{ over: null, fit: 'exact', counts: true },
  ...more,
});
const read = (labels: LabelEntry[], of: Partial<LabelRow> = {}, moment = 1): ReadLabels => ({
  ...{ datasetVersion: 'v1', version: '1', labels, moment },
  rows: labels.length > 0 ? [{ ...row(1, 'vfr', of), column: 'rules' }] : [],
});
const OF = { dataset: 'day', version: 'v1', set: 's', setId: 'i' };
const write = (value: LabelContent, more: Partial<LabelWrite> = {}): LabelWrite => ({
  ...{ ...OF, id: 1, about: 'ACR1', isObsolete: false, column: 'rules', flights: [1], value, by: 'anna' },
  ...{ state: 'saving', error: null, moment: Infinity },
  ...more,
});
const asked = { column: RULES, me: 'anna', of: OF, flight: 1 };

describe('one flight in the card', () => {
  it('has nothing if nobody has said anything', () => {
    expect(ofColumn(null, [], asked)).toMatchObject({ mine: null, isGiven: false, others: [], write: null });
  });

  it('shows my label at once, but opens the others only when it is on the disk', () => {
    const others = read([entry('b1', 'ben', 'ifr')]);
    const saving = ofColumn(others, [write('vfr')], asked);
    expect(saving).toMatchObject({ mine: 'vfr', isGiven: false });
    // Saved, but the answer with it is not there yet.
    const saved = [write('vfr', { state: 'saved', moment: 2 })];
    expect(ofColumn(others, saved, asked)).toMatchObject({ mine: 'vfr', isGiven: false });
    const both = read([entry('a1', 'anna', 'vfr'), entry('b1', 'ben', 'ifr')], { agreement: 'differ' }, 3);
    const known = ofColumn(both, saved, asked);
    expect(known).toMatchObject({ mine: 'vfr', isGiven: true, agreement: 'differ', over: ['a1', 'b1'] });
    expect(known.contents).toEqual(['vfr', 'ifr']);
    expect(known.others.map(({ by }) => by)).toEqual(['ben']);
  });

  it('hides the others again when I take my label back', () => {
    const both = read([entry('a1', 'anna', 'vfr'), entry('b1', 'ben', 'ifr')]);
    expect(ofColumn(both, [write(null)], asked)).toMatchObject({ mine: null, isGiven: false });
  });

  it('takes only what was given for this flight, column, recording, set and person', () => {
    const wrong: Partial<LabelWrite>[] = [
      // In another version of the recording, the number is another flight.
      ...[
        { dataset: 'other' },
        { version: 'v2' },
        { set: 't' },
        { setId: 'j' },
        { column: 'events' },
        { by: 'ben' },
        { flights: [2] },
      ],
    ];
    for (const more of wrong) expect(ofColumn(null, [write('vfr', more)], asked).mine).toBeNull();
    expect(ofColumn(null, [write('vfr', { flights: [2, 1] })], asked).mine).toBe('vfr');
  });

  it('prefers a label for this very flight to one for a longer one, and says which it is', () => {
    const part = entry('a1', 'anna', 'ifr', { fit: 'part' });
    expect(ofColumn(read([part]), [], asked)).toMatchObject({ mine: 'ifr', isPart: true });
    const exact = entry('a2', 'anna', 'vfr');
    expect(ofColumn(read([part, exact]), [], asked)).toMatchObject({ mine: 'vfr', isPart: false });
  });

  it('keeps rules and decisions apart from what people say', () => {
    const rule = entry('r1', 'rule', 'ifr', { how: 'rule' });
    expect(ofColumn(read([rule], { agreement: 'rule' }), [], asked)).toMatchObject({
      ...{ mine: null, others: [], agreement: 'rule' },
      rule: { id: 'r1' },
    });
    const decision = entry('d1', 'anna', 'ifr', { how: 'decision', over: ['a1', 'b1'] });
    const settled = read([decision, entry('a1', 'anna', 'vfr'), entry('b1', 'ben', 'ifr')]);
    expect(ofColumn(settled, [], asked)).toMatchObject({ mine: 'vfr', decision: { id: 'd1' } });
    expect(ofColumn(settled, [write('ifr', { over: ['a1'] })], asked)).toMatchObject({
      ...{ write: null, deciding: { value: 'ifr' } },
    });
  });
});

describe('labels in the list of flights', () => {
  const flights = flightsOf({ flight_id: [10, 20, 30, 40] });
  const tableOf = (column: typeof RULES, rows: LabelRow[]) => {
    const none = { flight_id: [0], place: [0], people: [0], blind: [0], labelled_at: [0], carried: [false] };
    const value = [column.kind === 'number' ? 0 : 'x'];
    const empty = LabelRows.read(arrowBytes({ ...none, value, agreement: ['x'], how: ['x'] }));
    const source = empty.with([0, ...rows.map(({ flightId }) => flightId)], rows);
    const about = { title: column.title, notes: [], columns: tableColumns(column), info: null };
    return new LoadedAttributes(about, source, flights);
  };

  it('show titles, all of several values, and why there is none', () => {
    const table = tableOf(RULES, [row(10, 'ifr'), row(30, null, { agreement: 'unclear' }), row(40, 'vfr')]);
    const cells = labelCells(table, 4);
    expect([0, 1, 2, 3].map((i) => cells.text(i))).toEqual(['IFR', '', 'Unclear', 'VFR']);
    expect(labelCells(table, 4)).toBe(cells);
    const several = tableOf(EVENTS, [row(20, 'holding', { place: 1 }), row(20, 'circuit', { place: 2 })]);
    expect(labelCells(several, 4).text(1)).toBe('Holding, Circuit');
  });

  it('are sorted, and those without a label come last', () => {
    const cells = labelCells(tableOf(RULES, [row(10, 'vfr'), row(30, 'ifr')]), 4);
    expect([...cells.order(false)].slice(0, 2)).toEqual([2, 0]);
    expect([...cells.order(true)].slice(0, 2)).toEqual([0, 2]);
    const numbers = labelCells(tableOf(columnInfo('n', 'number'), [row(20, 7), row(40, 3)]), 4);
    expect(numbers.text(1)).toBe('7');
    expect([...numbers.order(false)].slice(0, 2)).toEqual([3, 1]);
    expect([...orderOf(null, { column: 'x', descending: false }, 3)]).toEqual([0, 1, 2]);
  });

  it('stand beside the callsign', () => {
    expect(withLabels(['icao24', 'callsign', 'start'], ['l'])).toEqual(['icao24', 'callsign', 'l', 'start']);
    expect(withLabels(['icao24', 'start'], ['l'])).toEqual(['l', 'icao24', 'start']);
  });
});

describe('the form of a column', () => {
  const draft = (change: Partial<ColumnDraft> = {}): ColumnDraft => ({
    ...{ title: ' Rules ', description: ' ', kind: 'choice', ordered: true, unit: 'NM', hidden: false },
    values: ['VFR ', ' ', 'IFR'].map((title, key) => ({ id: null, title, color: null, retired: false, key })),
    ...change,
  });

  it('sends only what belongs to the kind', () => {
    expect(newColumn(draft(), 'anna')).toEqual({
      ...{ by: 'anna', title: 'Rules', kind: 'choice', values: [{ title: 'VFR' }, { title: 'IFR' }] },
    });
    expect(newColumn(draft({ kind: 'number' }), 'anna')).toEqual({
      ...{ by: 'anna', title: 'Rules', kind: 'number', unit: 'NM' },
    });
    expect(newColumn(draft({ kind: 'choices' }), 'anna')).toMatchObject({ ordered: true });
  });

  it('sends only what differs', () => {
    const old = { ...RULES, title: 'Rules' };
    const values = old.values.map((value, key) => ({ ...value, key }));
    const same = draft({ title: 'Rules', description: '', unit: '', values });
    expect(changedColumn(old, same, 'anna')).toBeNull();
    const [vfr, ifr] = values;
    const next = [
      { ...vfr!, color: 'green' },
      { ...ifr!, retired: true },
      { id: null, title: 'Y', color: null, retired: false, key: 9 },
      { id: null, title: '', color: null, retired: false, key: 10 },
    ];
    expect(changedColumn(old, { ...same, hidden: true, values: next }, 'anna')).toEqual({
      ...{ by: 'anna', hidden: true },
      values: [{ id: 'vfr', color: 'green' }, { id: 'ifr', retired: true }, { title: 'Y' }],
    });
  });
});

describe('an export with labels', () => {
  const all = {
    ...{ flightBits: null, start: null, end: null, altitudeMin: null, altitudeMax: null, recurring: null },
  };
  const labels = { set: 'eddh', columns: ['rules'], checked: true, carried: false, anonymous: false };

  it('names them, and only then', () => {
    const asked = { dataset: 'day', version: 'v1', scope: { ...all, start: 5 }, filters: [] };
    expect(exportRequest({ ...FIRST_CHOICE, labels }, asked)).toMatchObject({ labels });
    expect(exportRequest(FIRST_CHOICE, asked)).not.toHaveProperty('labels');
  });

  it('says how many flights are left out, and why', () => {
    expect(withoutText(1)).toBe('1 more flight passes the filters, but is left out:');
    expect(withoutText(1200)).toMatch(/^1,200 more flights pass/);
    const withoutValue = { unclear: 316, none: 128_148, carried: 5879 };
    expect(reasonTexts({ column: 'rules', withoutValue })).toEqual([
      '128,148 have no label',
      '5,879 have only a label for a longer or shorter flight',
      '316 are unclear',
    ]);
    // Two people have agreed, and a new import has cut their flight.
    expect(reasonTexts({ column: 'rules', withoutValue: { together: 8 } })).toEqual([
      expect.stringMatching(/^8 have labels that agree, but/),
    ]);
  });

  it('says what would help if nothing is left', () => {
    const text = (columns: Record<string, Record<string, number>>, more: Partial<typeof labels> = {}) =>
      emptyText(
        {
          ...{ flights: 0, rows: 0, bytes: 0, unpacked: 0, redistributable: true, licence: [] },
          withoutLabels: 12,
          labelColumns: Object.entries(columns).map(([column, withoutValue]) => ({ column, withoutValue })),
        },
        { ...labels, checked: false, ...more },
        (column) => column.toUpperCase(),
      );
    // All have a label in the one column, and none in the other.
    expect(text({ rules: { other: 12 }, quality: { none: 12 } })).toMatch(
      /^No flight has a label in “QUALITY”\. W/,
    );
    expect(text({ rules: { none: 12 } })).toBe('No flight has a label in “RULES”.');
    expect(text({ rules: { carried: 10, none: 2 } })).toContain('Tick “Also labels');
    expect(text({ rules: { carried: 10, none: 2 } }, { carried: true })).toBe(
      'No flight has a label that counts.',
    );
    expect(text({ rules: { one: 12 } }, { checked: true })).toContain('second person');
    expect(text({ rules: { together: 12 } }, { checked: true, carried: true })).toMatch(
      /^People agree, but on/,
    );
    expect(text({ rules: { none: 6, other: 6 }, quality: { none: 6, other: 6 } })).toContain('each of these');
  });
});
