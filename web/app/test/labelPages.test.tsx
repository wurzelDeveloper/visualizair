// @vitest-environment happy-dom
import { act, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LabelEntry, LabelRow, OpenDataset, ViewerState } from '@visualizair/sdk';
import { createStore } from '@visualizair/sdk';
import { columnInfo, labelsPage, row, setInfo } from '../../sdk/test/flightLabels/server';
import { style } from '../../sdk/test/plugin/results';
import type { ExportedLabels, ExportPreview } from '../../sdk/src/plugin/types';
import { ServicesContext } from '../src/hooks';
import { CardLabels } from '../src/labels/CardLabels';
import { ExportLabels } from '../src/labels/ExportLabels';
import { goToLabels } from '../src/labels/focus';
import { LabelFilters } from '../src/labels/LabelFilters';
import { LabelsPanel } from '../src/labels/LabelsPanel';
import { UnsavedLabels } from '../src/labels/UnsavedLabels';
import { LabelsProvider, useLabelsOfPage } from '../src/labels/useLabels';

vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
let close = () => {};
beforeEach(() => localStorage.clear());
afterEach(() => close());

const me = (name: string) => localStorage.setItem('visualizair.labelsMe', JSON.stringify(name));
const entry = (id: string, by: string, value: LabelEntry['value'], more: Partial<LabelEntry> = {}) => ({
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

async function show(
  part: (current: OpenDataset) => ReactNode,
  prepare: (page: ReturnType<typeof labelsPage>) => void = () => {},
) {
  const page = labelsPage();
  prepare(page);
  const store = createStore<ViewerState>({
    filter: { text: '', columns: {}, area: null, flights: null, attributes: {} },
    altitude: [null, null],
    selection: [],
  } as unknown as ViewerState);
  const viewer = {
    ...{ store, attributes: page.attributes, flightLabels: page.labels, moments: null },
    ...{ style: { light: style, dark: style }, mode: 'light', on: () => () => undefined },
  };
  const current = {
    flights: page.flights,
    visible: new Uint8Array(page.flights.length).fill(1),
    detail: { id: 'day', version: 'v1', start: 0, extraFlightColumns: [] },
  } as unknown as OpenDataset;
  const warn = vi.fn();
  const host = document.body.appendChild(document.createElement('div'));
  const root = createRoot(host);
  close = () => {
    close = () => {};
    act(() => root.unmount());
    host.remove();
  };
  function Page() {
    return <LabelsProvider value={useLabelsOfPage(warn)}>{part(current)}</LabelsProvider>;
  }
  const draw = () =>
    root.render(
      <ServicesContext value={{ viewer } as never}>
        <Page />
      </ServicesContext>,
    );
  await act(async () => draw());
  await act(() => page.labels.reload());
  await act(async () => undefined);
  const buttons = () => [...host.querySelectorAll<HTMLButtonElement>('button')];
  const button = (text: string) => buttons().find((each) => each.textContent.trim() === text)!;
  return {
    ...{ ...page, host, store, button, warn, viewer },
    /** With another recording, or another version of this one. */
    become: (change: { id?: string; version?: string }) =>
      act(async () => {
        Object.assign(current, { detail: { ...current.detail, ...change } });
        draw();
      }),
    click: (target: string | HTMLElement) =>
      act(async () => (typeof target === 'string' ? button(target) : target).click()),
    type: (field: HTMLInputElement | HTMLTextAreaElement, text: string) =>
      act(async () => {
        // React compares with the value that it has set itself.
        const kind = field instanceof HTMLInputElement ? HTMLInputElement : HTMLTextAreaElement;
        Object.getOwnPropertyDescriptor(kind.prototype, 'value')!.set!.call(field, text);
        field.dispatchEvent(new Event('input', { bubbles: true }));
      }),
    press: (target: HTMLElement, key: string) =>
      act(async () => {
        target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
      }),
    line: (text: string) => {
      const label = [...host.querySelectorAll('label')].find((each) => each.textContent.includes(text));
      return (
        label && { box: label.querySelector('input')!, count: label.querySelector('.count')?.textContent }
      );
    },
  };
}

const card =
  (flight: number, selection = [flight], onPanel = () => {}) =>
  (current: OpenDataset) => <CardLabels {...{ current, flight, selection, onPanel }} />;
/** What the server says about every flight that is asked for. */
const says = (labels: object[], of: Partial<LabelRow>) => (page: ReturnType<typeof labelsPage>) =>
  page.api.labelsOfFlight.mockImplementation(
    async () =>
      ({
        ...{ datasetVersion: 'v1', version: page.server.answer.sets[0]!.version, labels },
        rows: [{ ...row(10, 'vfr', of), column: 'rules' }],
      }) as never,
  );

describe('the card of a flight', () => {
  it('shows nothing without a set', async () => {
    const { host } = await show(card(10), ({ server }) => (server.answer = { ...server.answer, sets: [] }));
    expect(host.textContent).toBe('');
  });

  it('asks who labels before the first label, and whether it is somebody who has labelled already', async () => {
    const page = await show(card(10), ({ server }) => {
      const people = [{ name: 'anna', labels: 12 }];
      server.answer = { ...server.answer, me: null, sets: [{ ...server.answer.sets[0]!, people }] };
    });
    expect(page.host.querySelectorAll('.values')).toHaveLength(0);
    const field = page.host.querySelector('input')!;
    await page.type(field, 'Anna B');
    await page.click('That is me');
    expect(page.host.textContent).toContain('Use 1 to 20 letters');
    await page.type(field, 'Anna');
    await page.click('That is me');
    expect(page.host.textContent).toContain('“anna” has given 12 labels already. Is this you?');
    await page.click('No, another name');
    await page.type(page.host.querySelector('input')!, 'anna-2');
    await page.click('That is me');
    expect(localStorage.getItem('visualizair.labelsMe')).toBe('"anna-2"');
    // Nobody has proposed a name to this server yet.
    expect(page.api.saveLabelName).toHaveBeenCalledWith('anna-2');
    expect(page.host.querySelectorAll('.values')).toHaveLength(2);
  });

  it('gives a label with one click, and says how far it is', async () => {
    me('anna');
    const page = await show(card(20));
    let release = () => undefined as void;
    page.server.hold = new Promise((resolve) => (release = resolve));
    await page.click('IFR');
    expect(page.button('IFR').getAttribute('aria-pressed')).toBe('true');
    expect(page.host.textContent).toContain('Saving…');
    release();
    await vi.waitFor(() => act(async () => expect(page.host.textContent).toContain('Saved')));
    expect(page.server.given).toMatchObject([
      { version: 'v1', flights: [20], column: 'rules', value: 'ifr', by: 'anna', seen: [] },
    ]);
  });

  it('says that a label is not saved, and saves it when asked to', async () => {
    me('anna');
    const page = await show((current) => (
      <>
        {card(20)(current)}
        <UnsavedLabels />
      </>
    ));
    page.server.down = true;
    await page.click('IFR');
    expect(page.host.textContent).toContain('Not saved');
    expect(page.host.textContent).toContain('A label is not saved. Keep this page open.');
    // What was meant stays in view.
    expect(page.button('IFR').getAttribute('aria-pressed')).toBe('true');
    page.server.down = false;
    await page.click('Try again');
    await act(async () => undefined);
    expect(page.host.textContent).not.toContain('ot saved');
    expect(page.server.given).toHaveLength(1);
  });

  it('hides what others said until somebody asks for it, and notes that in the next label', async () => {
    me('anna');
    const page = await show(card(10), says([entry('b1', 'ben', 'ifr')], { agreement: 'one' }));
    expect(page.host.textContent).not.toContain('ben');
    await page.click('Show what others said');
    expect(page.host.textContent).toContain('ben: IFR');
    await page.click('VFR');
    expect(page.server.given[0]!.seen).toEqual(['others']);
  });

  it('shows them after the own label, and lets somebody decide', async () => {
    me('anna');
    const both = [entry('a1', 'anna', 'vfr'), entry('b1', 'ben', 'ifr')];
    const page = await show(card(10), says(both, { agreement: 'differ', people: 2 }));
    expect(page.host.textContent).toContain('2 people differ.');
    const [, decide] = [...page.host.querySelectorAll<HTMLButtonElement>('.decide button')];
    expect(decide!.textContent).toBe('IFR');
    await page.click(decide!);
    expect(page.server.given[0]).toMatchObject({ value: 'ifr', over: ['a1', 'b1'], flights: [10] });
  });

  it('names a rule, and calls nothing checked that nobody has looked at', async () => {
    me('anna');
    const rule = entry('r1', 'rule', 'vfr', { how: 'rule', from: 'squawk 7000' });
    const page = await show(card(10), says([rule], { agreement: 'rule', people: 0 }));
    await page.click('Show what a rule says');
    expect(page.host.textContent).toContain('From the rule “squawk 7000”: VFR. Nobody has checked it.');
  });

  it('asks before it labels several flights', async () => {
    me('anna');
    const page = await show(card(20, [10, 20, 40]));
    await page.click('All 3 selected');
    await page.click('IFR');
    expect(page.server.given).toHaveLength(0);
    expect(page.host.textContent).toContain('Label 3 flights in “Rules” as IFR?');
    expect(page.host.textContent).toContain('1 of these flights has a label there already.');
    await page.press(page.button('Cancel'), 'Escape');
    expect(page.host.textContent).not.toContain('?');
    await page.click('IFR');
    await page.click('Label 3 flights');
    expect(page.server.given).toMatchObject([{ flights: [10, 20, 40], value: 'ifr' }]);
  });

  it('takes a number only if it can be read in one way', async () => {
    me('anna');
    const prepare = ({ server }: ReturnType<typeof labelsPage>) => {
      server.answer.sets = [setInfo('eddh', [columnInfo('circuits', 'number')])];
      server.rows = { circuits: [] };
    };
    const page = await show(card(20), prepare);
    const field = () => page.host.querySelector('input')!;
    for (const wrong of ['1,234', '1.234,5', '1 5', 'Infinity', '1e999', '0x10']) {
      await page.type(field(), wrong);
      await page.press(field(), 'Enter');
      expect(page.host.querySelector('[role=alert]')?.textContent, wrong).toContain('This is not a number');
      expect(field().value).toBe(wrong);
    }
    expect(page.server.given).toEqual([]);
    await page.type(field(), '1,5');
    await page.press(field(), 'Enter');
    expect(page.server.given.map(({ value }) => value)).toEqual([1.5]);
    // With the next flight the field goes away, and what stood in it must not go in silence.
    await page.type(field(), '12O');
    close();
    expect(page.warn).toHaveBeenCalledWith(expect.stringContaining('“12O”'));
    expect(page.server.given).toHaveLength(1);
  });

  it('gives several values as one label, when somebody has finished', async () => {
    me('anna');
    const values = ['Go-around', 'Low pass', 'Circuit'];
    const prepare = (page: ReturnType<typeof labelsPage>) => {
      page.server.answer.sets = [setInfo('eddh', [columnInfo('events', 'choices', values)])];
      page.server.rows = { events: [row(10, 'circuit')] };
      const labels = [entry('b1', 'ben', ['circuit'], { column: 'events' })];
      const rows = [{ ...row(10, 'circuit'), column: 'events' }];
      page.api.labelsOfFlight.mockResolvedValue({
        ...{ datasetVersion: 'v1', version: 'eddh0', labels, rows },
      } as never);
    };
    const page = await show(card(10), prepare);
    await page.click(page.line('Go-around')!.box);
    await page.click(page.line('Low pass')!.box);
    // Nothing is said yet, so nobody sees what others said either.
    expect(page.server.given).toEqual([]);
    expect(page.host.textContent).not.toContain('ben');
    await page.press(page.line('Low pass')!.box, 'Escape');
    expect(page.line('Go-around')!.box.checked).toBe(false);
    await page.click(page.line('Circuit')!.box);
    await page.click(page.line('Go-around')!.box);
    await page.click('Save');
    expect(page.server.given).toMatchObject([{ value: ['go-around', 'circuit'], seen: [] }]);
    expect(page.button('Save')).toBeUndefined();
    expect(document.activeElement).toBe(page.line('Go-around')!.box);
  });

  it('gives what was chosen with the arrows in a long list only at the end', async () => {
    me('anna');
    const titles = Array.from({ length: 20 }, (_, i) => `V${i}`);
    const page = await show(card(20), ({ server }) => {
      server.answer.sets = [setInfo('eddh', [columnInfo('route', 'choice', titles)])];
      server.rows = { route: [] };
    });
    const list = page.host.querySelector<HTMLSelectElement>('select.values')!;
    const choose = (value: string) =>
      act(async () => {
        list.value = value;
        list.dispatchEvent(new Event('change', { bubbles: true }));
      });
    for (const value of ['v1', 'v2', 'v3']) {
      await page.press(list, 'ArrowDown');
      await choose(value);
    }
    expect(page.server.given).toEqual([]);
    await page.press(list, 'Enter');
    await act(async () => void list.dispatchEvent(new Event('pointerdown', { bubbles: true })));
    await choose('v7');
    expect(page.server.given.map(({ value }) => value)).toEqual(['v3', 'v7']);
  });

  it('keeps the place of the keyboard when a button goes away', async () => {
    me('anna');
    const both = [entry('a1', 'anna', 'vfr'), entry('b1', 'ben', 'ifr')];
    const page = await show(card(10), says(both, { agreement: 'differ', people: 2 }));
    const first = page.button('VFR');
    const press = async (button: HTMLElement) => {
      button.focus();
      await page.click(button);
      expect(document.activeElement).toBe(first);
    };
    await press(page.host.querySelector<HTMLElement>('.decide button')!);
    await press(page.button('Clear Rules'));
    expect(page.server.given).toHaveLength(2);
    close();
    const other = await show(card(10), says([entry('b1', 'ben', 'ifr')], { agreement: 'one' }));
    await other.click('Show what others said');
    expect(document.activeElement).toBe(other.host.querySelector('.label-others'));
  });

  it('says why one label alone is unclear', async () => {
    me('anna');
    const part = entry('b1', 'ben', 'vfr', { fit: 'part' });
    const page = await show(card(10), says([part], { agreement: 'unclear' }));
    await page.click('Show what others said');
    expect(page.host.textContent).toContain('Unclear: the label holds for only a part of this flight.');
    expect(page.host.textContent).not.toContain('different things');
  });

  it('gives nothing that was typed to another flight after the recording was replaced', async () => {
    me('anna');
    const prepare = ({ server }: ReturnType<typeof labelsPage>) => {
      server.answer.sets = [setInfo('eddh', [columnInfo('note', 'text')])];
      server.rows = { note: [] };
    };
    const page = await show(
      (current) => (
        <>
          {card(20)(current)}
          <UnsavedLabels />
        </>
      ),
      prepare,
    );
    await page.type(page.host.querySelector('textarea')!, 'low pass');
    page.server.version = 'v2';
    await page.become({ version: 'v2' });
    await act(async () => undefined);
    expect(page.api.saveLabel.mock.calls.map(([, , label]) => label.version)).toEqual(['v1']);
    expect(page.server.given).toEqual([]);
    expect(page.host.querySelector('textarea')!.value).toBe('');
    const notice = page.host.querySelector('.lost-labels')!.closest('[role=alert]') ?? page.host;
    expect(notice.textContent).toContain('The recording was replaced');
    expect(notice.textContent).toContain('Note: low pass');
    expect(page.button('Try again')).toBeUndefined();
    await page.click('Give up this label');
    expect(page.host.querySelector('.lost-labels')).toBeNull();
  });

  it('asks before the page is left while something is typed', async () => {
    me('anna');
    const page = await show(card(20), ({ server }) => {
      server.answer.sets = [setInfo('eddh', [columnInfo('note', 'text')])];
      server.rows = { note: [] };
    });
    const isAsked = () => {
      const event = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(isAsked()).toBe(false);
    await page.type(page.host.querySelector('textarea')!, 'low');
    expect(isAsked()).toBe(true);
    await page.press(page.host.querySelector('textarea')!, 'Escape');
    expect(isAsked()).toBe(false);
  });

  it('takes numbers and texts with Enter, and what was typed when the flight changes', async () => {
    me('anna');
    const columns = [columnInfo('circuits', 'number', [], { unit: 'x' }), columnInfo('note', 'text')];
    const prepare = ({ server }: ReturnType<typeof labelsPage>) => {
      server.answer.sets = [setInfo('eddh', columns)];
      server.rows = { circuits: [], note: [] };
    };
    const page = await show(card(20), prepare);
    const field = page.host.querySelector('input')!;
    await page.type(field, 'three');
    await page.press(field, 'Enter');
    expect(page.host.textContent).toContain('This is not a number. Write it like 1234.5');
    await page.type(field, '1,200.5');
    await page.press(field, 'Enter');
    await page.type(page.host.querySelector('textarea')!, ' low pass ');
    close();
    await act(async () => undefined);
    expect(page.server.given.map(({ value }) => value)).toEqual([1200.5, 'low pass']);
  });

  it('is reached and left with one key, and the arrows go along the values', async () => {
    me('anna');
    const page = await show((current) => (
      <>
        <button type="button">Before</button>
        {card(20)(current)}
      </>
    ));
    page.button('Before').focus();
    goToLabels();
    expect(document.activeElement).toBe(page.button('VFR'));
    await page.press(page.button('VFR'), 'ArrowRight');
    expect(document.activeElement).toBe(page.button('IFR'));
    await page.press(page.button('IFR'), 'ArrowRight');
    expect(document.activeElement).toBe(page.button('IFR'));
    goToLabels();
    expect(document.activeElement).toBe(page.button('Before'));
  });

  it('only shows a set that cannot be written', async () => {
    const page = await show(card(10), (each) => {
      says([entry('b1', 'ben', 'ifr')], { agreement: 'one' })(each);
      each.server.answer.sets[0]!.writable = false;
    });
    expect(page.host.textContent).toContain('cannot be written');
    expect(page.button('VFR').disabled).toBe(true);
    expect(page.host.textContent).toContain('ben: IFR');
  });
});

describe('the filters by labels', () => {
  const NAME = 'labels.eddh.rules';
  const filters = (current: OpenDataset) => <LabelFilters current={current} />;
  const differ = ({ server }: ReturnType<typeof labelsPage>) => void server.rows.rules!.push(row(40, null));

  it('are the values, those without a value and those without a label, all together every flight', async () => {
    const page = await show(filters, differ);
    const counts = ['VFR', 'IFR', 'People differ or unclear', 'Without a label'].map(
      (text) => page.line(text)?.count,
    );
    expect(counts).toEqual(['1', '1', '1', '1']);
    await page.click(page.line('VFR')!.box);
    expect(page.store.get().filter.attributes[NAME]).toEqual({ columns: { value: { in: ['vfr'] } } });
    await page.click(page.line('People differ or unclear')!.box);
    expect(page.store.get().filter.attributes[NAME]).toEqual({ columns: { value: { in: ['vfr', null] } } });
    await page.click(page.line('Without a label')!.box);
    expect(page.store.get().filter.attributes[NAME]).toEqual({ none: true });
    await page.click(page.line('Without a label')!.box);
    expect(page.store.get().filter.attributes).toEqual({});
  });

  it('show that those without a label cannot be added to the values', async () => {
    const page = await show(filters);
    expect(page.line('VFR')!.box.type).toBe('checkbox');
    expect(page.line('Without a label')!.box.type).toBe('radio');
    expect(page.host.textContent).toContain('Or instead:');
  });

  it('follow a label at once, without reading the table again', async () => {
    const page = await show(filters);
    expect(page.line('Without a label')!.count).toBe('2');
    await act(async () => page.give(20, 'ifr'));
    expect(page.line('IFR')!.count).toBe('2');
    expect(page.line('Without a label')!.count).toBe('1');
    expect(page.api.labelTable).toHaveBeenCalledTimes(2);
  });

  it('keep a hidden column and one of another set as long as they are used', async () => {
    const page = await show(filters, ({ server }) => {
      server.answer.sets[0]!.columns[0]!.hidden = true;
      server.answer.sets.push(setInfo('zurich', [columnInfo('rules', 'choice', ['VFR'])]));
    });
    const titles = () => [...page.host.querySelectorAll('.fold h3')].map((each) => each.textContent);
    expect(titles()).toEqual(['Heavy']);
    const { filter } = page.store.get();
    const attributes = { [NAME]: { none: true as const }, 'labels.zurich.rules': { none: true as const } };
    await act(async () => page.store.set({ filter: { ...filter, attributes } }));
    expect(titles()).toEqual(['Rules', 'Heavy', 'Rules (zurich)']);
  });
});

describe('the panel', () => {
  const panel = (current: OpenDataset) => <LabelsPanel current={current} onNotice={() => undefined} />;

  it('begins with a set, and then its first column', async () => {
    me('anna');
    const page = await show(panel, ({ server }) => (server.answer = { ...server.answer, sets: [] }));
    expect(page.host.textContent).toContain('Label flights yourself');
    await page.type(page.host.querySelector('input')!, 'EDDH');
    await page.click('Create the set');
    expect(page.api.createLabelSet).toHaveBeenCalledWith('EDDH', 'anna');
    expect(page.host.querySelector('h3, h2')!.textContent).toBe('New column');
    await page.click('Flight rules');
    await page.click('Add the column');
    expect(page.api.addLabelColumn).toHaveBeenCalledWith('EDDH', {
      ...{ by: 'anna', title: 'Flight rules', kind: 'choice' },
      values: [{ title: 'VFR' }, { title: 'IFR' }, { title: 'Cannot tell' }],
    });
  });

  it('says what the server says if it cannot be done', async () => {
    me('anna');
    const page = await show(panel, ({ server, api }) => {
      server.answer = { ...server.answer, sets: [] };
      api.createLabelSet.mockRejectedValueOnce(new Error('The disk is full.'));
    });
    await page.type(page.host.querySelector('input')!, 'EDDH');
    await page.click('Create the set');
    expect(page.host.querySelector('[role=alert]')!.textContent).toBe('The disk is full.');
    expect(page.host.querySelector('input')!.value).toBe('EDDH');
  });

  it('counts, and each number is a filter', async () => {
    me('anna');
    const page = await show(panel, ({ server, api }) => {
      server.rows.rules!.push(row(40, null));
      server.rows.heavy = [row(20, false, { agreement: 'agreed' })];
      const numbers = { noFlight: 3, tooLittle: 1, several: 0, withoutAddress: 0 };
      const columns = [{ column: 'rules', ...numbers }];
      api.labelSummary.mockResolvedValue({ datasetVersion: 'v1', version: '', columns } as never);
    });
    await vi.waitFor(() => act(async () => expect(page.host.textContent).toContain('Also 3 labels')));
    const [rules, heavy] = [...page.host.querySelectorAll('.column-list > li')];
    expect(rules!.textContent).toContain('2 labelled1 without a label1 where people differ');
    expect(rules!.textContent).toContain('3 labels for flights that are not in this recording, 1 label for');
    expect(heavy!.textContent).toContain('1 labelled3 without a label1 checked');
    await page.click('1 where people differ');
    expect(page.store.get().filter.attributes['labels.eddh.rules']).toEqual({
      columns: { agreement: { in: ['differ'] } },
    });
    await page.click('1 where people differ');
    expect(page.store.get().filter.attributes).toEqual({});
  });

  it('keeps to the set whose folder is gone, until it is back or another one is chosen', async () => {
    me('anna');
    const page = await show(
      (current) => (
        <>
          {panel(current)}
          {card(20)(current)}
        </>
      ),
      ({ server }) => server.answer.sets.push(setInfo('zurich', [columnInfo('rules', 'choice', ['VFR'])])),
    );
    const { answer } = page.server;
    const reload = (sets: typeof answer.sets) => {
      page.server.answer = { ...answer, sets };
      return act(() => page.labels.reload());
    };
    await reload(answer.sets.slice(1));
    expect(page.host.textContent).toContain('The folder of the set “eddh” is no longer there: /labels/eddh');
    // Nobody labels into another set without having chosen it.
    expect(page.host.querySelector('.card-labels')).toBeNull();
    await reload(answer.sets);
    expect(page.host.textContent).not.toContain('no longer there');
    expect(page.host.querySelector<HTMLSelectElement>('select')!.value).toBe('eddh');
    await reload(answer.sets.slice(1));
    const others = page.host.querySelector<HTMLSelectElement>('.missing-set select')!;
    await act(async () => {
      others.value = 'zurich';
      others.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(page.host.querySelector('.card-labels')).not.toBeNull();
  });

  it('shows problems of the files', async () => {
    const page = await show(panel, ({ server }) => {
      server.answer.problems.push('The folder x is no label set.');
      server.answer.sets[0]!.problems.push('Line 3 of anna.jsonl cannot be read.');
    });
    expect(page.host.textContent).toContain('Line 3 of anna.jsonl cannot be read.');
    expect(page.host.textContent).toContain('The folder x is no label set.');
  });
});

describe('the export', () => {
  it('begins with one column, and always keeps one', async () => {
    const chosen: (ExportedLabels | null)[] = [];
    let value: ExportedLabels | null = null;
    const page = await show(() => (
      <ExportLabels {...{ value, preview: null }} onChange={(next) => chosen.push((value = next))} />
    ));
    await page.click(page.line('Only flights with a label')!.box);
    expect(chosen.at(-1)).toEqual({
      ...{ set: 'eddh', columns: ['rules'], checked: false, carried: false, anonymous: false },
    });
    await act(async () => page.store.set({}));
    await act(() => page.labels.reload());
    expect(page.line('Rules')!.box.disabled).toBe(true);
    await page.click(page.line('Heavy')!.box);
    expect(chosen.at(-1)!.columns).toEqual(['rules', 'heavy']);
  });

  it('says for each column why flights are left out', async () => {
    const value = {
      set: 'eddh',
      columns: ['rules', 'heavy'],
      checked: false,
      carried: false,
      anonymous: false,
    };
    const labelColumns = [
      { column: 'rules', withoutValue: { none: 3, carried: 1 } },
      { column: 'heavy', withoutValue: { other: 4 } },
    ];
    const preview = { withoutLabels: 4, labelColumns } as unknown as ExportPreview;
    const page = await show(() => <ExportLabels {...{ value, preview }} onChange={() => undefined} />);
    expect([...page.host.querySelectorAll('.left-out li')].map((line) => line.textContent)).toEqual([
      'Rules: 3 have no label; 1 has only a label for a longer or shorter flight',
      'Heavy: 4 have a label here, but not in another column',
    ]);
  });
});
