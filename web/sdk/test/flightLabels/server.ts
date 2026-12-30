import { vi } from 'vitest';
import { ApiError } from '../../src/api.ts';
import { FlightLabels } from '../../src/flightLabels/flightLabels.ts';
import type {
  LabelChange,
  LabelColumnInfo,
  LabelContent,
  LabelRow,
  LabelsAnswer,
  LabelSetInfo,
  NewLabel,
} from '../../src/flightLabels/types.ts';
import { Attributes } from '../../src/plugin/attributes.ts';
import { Jobs } from '../../src/plugin/jobs.ts';
import type { OpenDataset } from '../../src/types.ts';
import { arrowBytes, flightsOf } from '../table.ts';

export const columnInfo = (
  id: string,
  kind: LabelColumnInfo['kind'],
  titles: string[] = [],
  more: Partial<LabelColumnInfo> = {},
): LabelColumnInfo => ({
  ...{ id, title: id[0]!.toUpperCase() + id.slice(1), description: '', kind, ordered: false, unit: '' },
  ...{ hidden: false, labels: 0, people: [] },
  values: titles.map((title) => ({
    ...{ id: title.toLowerCase(), title, color: null, key: null, retired: false },
  })),
  ...more,
});

export const setInfo = (name: string, columns: LabelColumnInfo[], more: Partial<LabelSetInfo> = {}) => ({
  ...{ name, id: name, title: name, note: '', folder: `/labels/${name}`, writable: true, anonymous: false },
  ...{ version: `${name}0`, labels: 0, columns, people: [], problems: [] },
  ...more,
});

export const row = (flightId: number, value: LabelRow['value'], more: Partial<LabelRow> = {}): LabelRow => ({
  ...{ flightId, value, place: null, agreement: value === null ? 'differ' : 'one', people: 1, blind: 1 },
  ...{ carried: false, how: 'hand', labelledAt: 0 },
  ...more,
});

const bytesOf = (rows: LabelRow[]) =>
  arrowBytes({
    flight_id: rows.map(({ flightId }) => flightId),
    value: rows.map(({ value }) => value),
    place: rows.map(({ place }) => place ?? 0),
    agreement: rows.map(({ agreement }) => agreement),
    people: rows.map(({ people }) => people),
    blind: rows.map(({ blind }) => blind),
    carried: rows.map(({ carried }) => carried),
    how: rows.map(({ how }) => how),
    labelled_at: rows.map(({ labelledAt }) => labelledAt),
  });

/** The labels of the page, with a server that holds one row for each flight and column. */
export function labelsPage(ids = [10, 20, 30, 40]) {
  const flights = flightsOf({ flight_id: ids });
  const detail = { id: 'day', version: 'v1', manifest: {} };
  const recording = { detail, flights } as unknown as Pick<OpenDataset, 'detail' | 'flights'>;
  let open: typeof recording | null = recording;
  const rules = columnInfo('rules', 'choice', ['VFR', 'IFR']);
  const server = {
    answer: {
      ...{ me: 'anna', folder: '/labels', version: '0', problems: [] },
      sets: [setInfo('eddh', [rules, columnInfo('heavy', 'yesno')])],
    } as LabelsAnswer,
    rows: { rules: [row(10, 'vfr'), row(30, 'ifr')], heavy: [row(20, false)] } as Record<string, LabelRow[]>,
    down: false,
    refusal: null as ApiError | null,
    /** Of the recording. */
    version: 'v1',
    given: [] as NewLabel[],
    hold: null as Promise<void> | null,
    /** As another person would do it, with the event that comes after it. */
    write(column: string, changed: LabelRow[], version: string) {
      const gone = new Set(changed.map(({ flightId }) => flightId));
      const rest = server.rows[column]!.filter(({ flightId }) => !gone.has(flightId));
      server.rows[column] = [...rest, ...changed].sort((a, b) => a.flightId - b.flightId);
      const before = server.answer.sets[0]!.version;
      const sets = [{ ...server.answer.sets[0]!, version }, ...server.answer.sets.slice(1)];
      server.answer = { ...server.answer, sets };
      return before;
    },
  };
  let count = 0;
  const reached = async () => {
    await server.hold;
    if (server.down) throw new ApiError('The server does not answer', 0);
  };
  const api = {
    labels: vi.fn(async () => (await reached(), server.answer)),
    labelTable: vi.fn(async (_: string, set: string, column: string) => {
      await reached();
      const { version } = server.answer.sets.find(({ name }) => name === set)!;
      return { bytes: bytesOf(server.rows[column]!), datasetVersion: detail.version, version };
    }),
    saveLabel: vi.fn(async (_dataset: string, _set: string, label: NewLabel): Promise<LabelChange> => {
      await reached();
      if (server.refusal) throw server.refusal;
      if (label.version !== server.version) throw new ApiError('The recording was replaced', 409, 'version');
      server.given.push(label);
      const rows = label.value === null ? [] : label.flights.map((id) => row(id, one(label.value)));
      const version = `own${++count}`;
      const rest = server.rows[label.column]!.filter(({ flightId }) => !label.flights.includes(flightId));
      server.rows[label.column] = rest;
      const before = server.write(label.column, rows, version);
      return { datasetVersion: label.version, before, version, flights: label.flights, rows };
    }),
    labelsOfFlight: vi.fn(async () => ({ datasetVersion: 'v1', version: '', rows: [], labels: [] })),
    labelSummary: vi.fn(async () => ({ datasetVersion: 'v1', version: '', columns: [] })),
    createLabelSet: vi.fn(async (title: string) => setInfo(title, [])),
    addLabelColumn: vi.fn(async (): Promise<LabelSetInfo> => server.answer.sets[0]!),
    changeLabelColumn: vi.fn(async (): Promise<LabelSetInfo> => server.answer.sets[0]!),
    saveLabelName: vi.fn(async () => undefined),
  };
  const settled = vi.fn();
  const attributes = new Attributes({
    api: { startAttributes: vi.fn() } as never,
    jobs: new Jobs({} as never),
    ...{ current: () => open as never, plugins: () => [], onSettled: settled, onError: vi.fn() },
  });
  const changed = vi.fn();
  const labels = new FlightLabels({ api, attributes, current: () => open, onChange: changed });
  /** What the table says, as flight: value. */
  const values = (column: string) => {
    const table = attributes.state(`labels.eddh.${column}`).table;
    if (!table) return null;
    const { values: all, codes } = table.coded('value');
    return Object.fromEntries([...table.flight].map((at, i) => [flights.idOf(at), all[codes[i]!]]));
  };
  return {
    ...{ server, api, labels, attributes, settled, changed, values, flights },
    give: (flight: number | number[], value: LabelContent, column = 'rules', by = 'anna') =>
      labels.give({
        ...{ set: 'eddh', setId: 'eddh', dataset: 'day', version: 'v1', about: 'ACR1' },
        ...{ column, flights: [flight].flat(), value, by },
      }),
    states: () => labels.state.writes.map(({ state }) => state),
    close: () => {
      open = null;
      attributes.clear();
      labels.closed();
    },
  };
}

const one = (value: LabelContent) => (Array.isArray(value) ? value[0]! : value);
