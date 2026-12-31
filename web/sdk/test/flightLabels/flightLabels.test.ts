import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../src/api.ts';
import { LabelRows } from '../../src/flightLabels/rows.ts';
import { arrowBytes } from '../table.ts';
import { atMost } from '../speed.ts';
import { columnInfo, labelsPage, row, setInfo } from './server.ts';

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

const NAME = 'labels.eddh.rules';
const settle = (ms = 0) => vi.advanceTimersByTimeAsync(ms);
const ready = async () => {
  const page = labelsPage();
  await page.labels.reload();
  await page.attributes.load(NAME);
  return page;
};

describe('the tables of labels', () => {
  it('are listed with titles, also those of hidden columns', async () => {
    const { labels, attributes, server } = labelsPage();
    server.answer.sets.push(setInfo('other', [columnInfo('rules', 'choice', [], { hidden: true })]));
    await labels.reload();
    const ofLabels = attributes.list.filter(({ plugin }) => plugin === 'labels');
    expect(ofLabels.map(({ name, title }) => [name, title])).toEqual([
      [NAME, 'Rules (eddh)'],
      ['labels.eddh.heavy', 'Heavy'],
      ['labels.other.rules', 'Rules (other)'],
    ]);
  });

  it('come from the server, with names of values, although the sets were not known yet', async () => {
    const { attributes, values, api } = labelsPage();
    const table = await attributes.load(NAME);
    expect(values('rules')).toEqual({ 10: 'vfr', 30: 'ifr' });
    expect(table.columns[0]).toMatchObject({ title: 'Rules', empty: 'People differ or unclear' });
    expect(table.columns[0]!.values!.map(({ title }) => title)).toEqual(['VFR', 'IFR']);
    expect(api.labels).toHaveBeenCalledTimes(1);
  });

  it('say so if there is no such column', async () => {
    const { attributes, server } = labelsPage();
    server.rows.gone = [];
    await expect(attributes.load('labels.eddh.gone')).rejects.toThrow('not on this computer');
  });

  it('get new names without new rows', async () => {
    const { labels, attributes, server, api } = await ready();
    const [set] = server.answer.sets;
    const rules = columnInfo('rules', 'choice', ['VFR', 'IFR'], { title: 'Flight rules' });
    api.changeLabelColumn.mockResolvedValueOnce({ ...set!, version: 'x', columns: [rules] });
    await labels.changeColumn('eddh', 'rules', { by: 'anna', title: 'Flight rules' });
    expect(attributes.state(NAME).table!.title).toBe('Flight rules');
    expect(api.labelTable).toHaveBeenCalledTimes(1);
  });
});

describe('a new label', () => {
  it('takes its place in the table in one step, and says saved only after the server has', async () => {
    const { give, states, values, attributes, api, settled } = await ready();
    attributes.need([NAME]);
    const before = attributes.state(NAME).table;
    give(20, 'vfr');
    expect(states()).toEqual(['saving']);
    expect(attributes.state(NAME).table).toBe(before);
    await settle();
    expect(states()).toEqual(['saved']);
    expect(values('rules')).toEqual({ 10: 'vfr', 20: 'vfr', 30: 'ifr' });
    expect(settled).toHaveBeenCalledTimes(1);
    expect(api.labelTable).toHaveBeenCalledTimes(1);
    give(10, null);
    await settle();
    expect(values('rules')).toEqual({ 20: 'vfr', 30: 'ifr' });
  });

  it('goes to the disk one after the other', async () => {
    const { give, states, server } = await ready();
    let release = () => undefined as void;
    server.hold = new Promise((resolve) => (release = resolve));
    give(10, 'ifr');
    give(20, 'vfr');
    give(20, 'ifr');
    // The one that was waiting is no longer wanted, the first one is on its way.
    expect(states()).toEqual(['saving', 'saving']);
    release();
    await settle();
    expect(server.given.map(({ flights, value }) => [flights, value])).toEqual([
      [[10], 'ifr'],
      [[20], 'ifr'],
    ]);
  });

  it('stays with its error if the server is away, and is saved when it is back', async () => {
    const { give, states, labels, server, values } = await ready();
    server.down = true;
    give(10, 'ifr');
    await settle();
    expect(labels.state.writes[0]).toMatchObject({ state: 'failed', error: 'The server does not answer' });
    expect(values('rules')).toEqual({ 10: 'vfr', 30: 'ifr' });
    server.down = false;
    labels.reconnected();
    await settle();
    expect(states()).toEqual(['saved']);
    expect(values('rules')).toEqual({ 10: 'ifr', 30: 'ifr' });
  });

  it('is not sent again by itself if the server has refused it', async () => {
    const { give, states, labels, server } = await ready();
    server.refusal = new ApiError('The disk is full', 507);
    give(10, 'ifr');
    await settle();
    labels.reconnected();
    await settle();
    expect(states()).toEqual(['failed']);
    server.refusal = null;
    labels.again();
    await settle();
    expect(states()).toEqual(['saved']);
  });

  it('takes the place of an older one that has failed, for the flights that it names', async () => {
    const { give, labels, server } = await ready();
    server.down = true;
    give([10, 20, 30], 'ifr');
    await settle();
    give(20, 'vfr');
    await settle();
    expect(labels.state.writes.map(({ flights, value }) => [flights, value])).toEqual([
      [[10, 30], 'ifr'],
      [[20], 'vfr'],
    ]);
    labels.forget(labels.state.writes[0]!.id);
    expect(labels.state.writes).toHaveLength(1);
    // Of another person, or in another column, it is another label.
    give(20, true, 'heavy');
    give(20, 'vfr', 'rules', 'ben');
    await settle();
    expect(labels.state.writes).toHaveLength(3);
  });

  it('goes on to the disk after the recording was closed', async () => {
    const { give, close, server, attributes } = await ready();
    give(10, 'ifr');
    close();
    await settle();
    expect(server.given).toHaveLength(1);
    expect(attributes.state(NAME).table).toBeNull();
  });

  it('is given up for good if the recording was replaced, because its numbers are other flights now', async () => {
    const { give, labels, server, api } = await ready();
    server.down = true;
    give(10, 'ifr');
    await settle();
    server.down = false;
    server.version = 'v2';
    labels.reconnected();
    await settle();
    expect(labels.state.writes[0]).toMatchObject({ state: 'failed', isObsolete: true, about: 'ACR1' });
    labels.again();
    await settle();
    expect(api.saveLabel).toHaveBeenCalledTimes(2);
    expect(server.given).toEqual([]);
  });

  it('goes only to the set that was on the screen, and not to another one of the same name', async () => {
    const { give, labels, server, api } = await ready();
    server.down = true;
    give(10, 'ifr');
    await settle();
    server.down = false;
    server.answer = { ...server.answer, sets: [{ ...server.answer.sets[0]!, id: 'another' }] };
    await labels.reload();
    server.refusal = new ApiError('Another set', 409);
    labels.reconnected();
    await settle();
    expect(api.saveLabel.mock.calls.at(-1)![2]).toMatchObject({ setId: 'eddh', version: 'v1' });
    // With the right folders again it can still be saved.
    expect(labels.state.writes[0]).toMatchObject({ state: 'failed', isObsolete: false });
    server.refusal = null;
    labels.again();
    await settle();
    expect(server.given).toHaveLength(1);
  });

  it('that was begun before the recording closed is saved, with what was on the screen', async () => {
    const { give, labels, server, close } = await ready();
    labels.saw(NAME);
    close();
    give(20, 'vfr');
    await settle();
    expect(server.given).toMatchObject([{ version: 'v1', flights: [20], seen: ['others'] }]);
  });

  it('is in a table that was asked for before it', async () => {
    const { labels, attributes, server, values, give, api } = labelsPage();
    await labels.reload();
    let release = () => undefined as void;
    api.labelTable.mockImplementationOnce(async (_, set) => {
      const old = arrowBytes({
        flight_id: [10],
        value: ['vfr'],
        place: [0],
        agreement: ['one'],
        people: [1],
      });
      await new Promise<void>((resolve) => (release = resolve));
      return { bytes: old, datasetVersion: 'v1', version: `${set}0` };
    });
    const loading = attributes.load(NAME);
    await settle();
    give(20, 'vfr');
    await settle();
    expect(server.given).toHaveLength(1);
    release();
    await loading;
    expect(values('rules')).toEqual({ 10: 'vfr', 20: 'vfr', 30: 'ifr' });
  });
});

describe('a table that is read while the page goes on', () => {
  /** Waits for the sets after the rows have come, because the column is a new one. */
  const loading = async () => {
    const page = await ready();
    const { labels, attributes, server, api } = page;
    const [set] = server.answer.sets;
    const { answer } = server;
    server.answer = {
      ...answer,
      sets: [{ ...set!, columns: [...set!.columns, columnInfo('late', 'choice', ['A'])] }],
    };
    server.rows.late = [row(10, 'a')];
    let release = () => undefined as void;
    api.labels.mockImplementationOnce(async () => {
      await new Promise<void>((resolve) => (release = resolve));
      return server.answer;
    });
    const table = attributes.load('labels.eddh.late');
    await settle();
    expect(labels.state.answer!.sets[0]!.columns).toHaveLength(2);
    return { ...page, table, release: () => release() };
  };

  it('belongs to nobody after the recording was closed', async () => {
    const { table, release, close, attributes } = await loading();
    const failed = expect(table).rejects.toThrow();
    close();
    release();
    await settle();
    await failed;
    expect(attributes.state('labels.eddh.late')).toMatchObject({ status: 'off', table: null });
  });

  it('is read again if somebody has labelled in the meantime', async () => {
    const { table, release, give, values, api } = await loading();
    give(20, 'a', 'late');
    await settle();
    release();
    await settle();
    await table;
    expect(values('late')).toEqual({ 10: 'a', 20: 'a' });
    expect(api.labelTable).toHaveBeenCalledTimes(3);
  });
});

describe('a set whose folder is gone', () => {
  it('is remembered until it is back', async () => {
    const { labels, server } = await ready();
    const { answer } = server;
    server.answer = { ...answer, sets: [] };
    await labels.reload();
    await labels.reload();
    expect(labels.state.gone.map(({ folder }) => folder)).toEqual(['/labels/eddh']);
    server.answer = answer;
    await labels.reload();
    expect(labels.state.gone).toEqual([]);
  });
});

describe('labels of others', () => {
  it('are read when the server tells of them, but not for the own ones', async () => {
    const { labels, server, values, give, api } = await ready();
    give(20, 'vfr');
    await settle();
    labels.receive({ set: 'eddh', columns: ['rules'], version: 'own1' });
    await settle(1000);
    expect(api.labelTable).toHaveBeenCalledTimes(1);
    server.write('rules', [row(40, 'ifr')], 'b1');
    labels.receive({ set: 'eddh', columns: ['rules'], version: 'b1' });
    await settle(1000);
    expect(values('rules')).toEqual({ 10: 'vfr', 20: 'vfr', 30: 'ifr', 40: 'ifr' });
    expect(api.labelTable).toHaveBeenCalledTimes(2);
  });

  it('are gone when an older file takes the place of a newer one, although the page knows that version', async () => {
    const { labels, server, values, give } = await ready();
    const event = (version: string) => labels.receive({ set: 'eddh', columns: null, version });
    give(20, 'vfr');
    await settle();
    event('own1');
    const older = { answer: server.answer, rows: { ...server.rows } };
    give(40, 'ifr');
    await settle();
    event('own2');
    await settle(5000);
    expect(values('rules')).toEqual({ 10: 'vfr', 20: 'vfr', 30: 'ifr', 40: 'ifr' });
    Object.assign(server, older);
    event('own1');
    await settle(1000);
    expect(values('rules')).toEqual({ 10: 'vfr', 20: 'vfr', 30: 'ifr' });
  });

  it('wait until it is known whether an event is about the own label', async () => {
    const { labels, server, give, api } = await ready();
    let release = () => undefined as void;
    server.hold = new Promise((resolve) => (release = resolve));
    give(20, 'vfr');
    labels.receive({ set: 'eddh', columns: ['rules'], version: 'own1' });
    release();
    await settle(3000);
    expect(api.labelTable).toHaveBeenCalledTimes(1);
  });

  it('are found at the next own label, if the event has not come', async () => {
    const { server, give, values, api } = await ready();
    server.write('rules', [row(40, 'ifr')], 'b1');
    give(20, 'vfr');
    await settle();
    await settle(1000);
    expect(api.labelTable).toHaveBeenCalledTimes(2);
    expect(values('rules')).toEqual({ 10: 'vfr', 20: 'vfr', 30: 'ifr', 40: 'ifr' });
  });

  it('in one column leave the tables of the others as they are', async () => {
    const { labels, attributes, server, give, api } = await ready();
    await attributes.load('labels.eddh.heavy');
    server.write('rules', [row(40, 'ifr')], 'b1');
    labels.receive({ set: 'eddh', columns: ['rules'], version: 'b1' });
    await settle(1000);
    expect(api.labelTable).toHaveBeenCalledTimes(3);
    give(10, true, 'heavy');
    await settle(5000);
    expect(api.labelTable).toHaveBeenCalledTimes(3);
  });

  it('change the version for analyses', async () => {
    const { labels, changed, server } = await ready();
    const before = labels.version;
    changed.mockClear();
    server.write('rules', [row(40, 'ifr')], 'b1');
    labels.receive({ set: 'eddh', columns: null, version: 'b1' });
    expect(changed).toHaveBeenCalled();
    expect(labels.version).not.toBe(before);
  });
});

describe('what was on the screen', () => {
  it('goes with the label: a table for all flights, or the labels of one', async () => {
    const { labels, give, server, close } = await ready();
    give(10, 'vfr');
    labels.saw({ set: 'eddh', column: 'rules', flight: 20 });
    give(20, 'vfr');
    await settle();
    give([20, 30], 'vfr');
    await settle();
    give(30, 'vfr');
    labels.saw(NAME);
    give(40, 'vfr');
    give(40, true, 'heavy');
    await settle();
    expect(server.given.map(({ seen }) => seen.length)).toEqual([0, 1, 1, 0, 1, 0]);
    close();
    expect(labels.hasSeen({ set: 'eddh', column: 'rules' }, [20])).toBe(false);
  });
});

describe('the rows', () => {
  it('stay sorted by flight, and the values of one flight in their order', () => {
    const { flight_id: ids, ...rest } = {
      flight_id: [1, 3, 5],
      ...{ value: ['a', 'b', 'c'], place: [1, 1, 1], agreement: ['one', 'one', 'one'], people: [1, 1, 1] },
      ...{ blind: [1, 1, 1], carried: [false, false, false], how: ['hand', 'hand', 'hand'] },
      labelled_at: [1, 2, 3],
    };
    const rows = LabelRows.read(arrowBytes({ flight_id: ids, ...rest }));
    const next = rows.with([0, 3, 4, 9], [row(9, 'z'), row(4, 'y', { place: 1 }), row(4, 'x', { place: 2 })]);
    expect([...next.numbers('flight_id')]).toEqual([1, 4, 4, 5, 9]);
    expect(next.asFlights().column('value')).toEqual(['a', 'y', 'x', 'c', 'z']);
    expect([...rows.numbers('flight_id')]).toEqual([1, 3, 5]);
  });

  it('of 100,000 flights take a new label in time', async () => {
    vi.useRealTimers();
    const ids = Array.from({ length: 100_000 }, (_, i) => i + 1);
    const { labels, attributes, server, give, states } = labelsPage(ids);
    server.rows.rules = ids.map((id) => row(id, id % 3 ? 'vfr' : 'ifr'));
    await labels.reload();
    await attributes.load(NAME);
    const start = performance.now();
    give(500, 'ifr');
    await vi.waitFor(() => expect(states()).toContain('saved'), { interval: 1 });
    attributes.state(NAME).table!.counts('value', {}, null);
    expect(performance.now() - start).toBeLessThan(atMost(100));
  });
});
