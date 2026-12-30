import { readFileSync } from 'node:fs';
import type { ColumnInfo, Job, LayerSpec, ResultInfo, TableInfo } from '../../src/plugin/types.ts';
import type { StyleAnswer } from '../../src/types.ts';
import { ArrowResultTable } from '../../src/plugin/resultTable.ts';
import { arrowBytes } from '../table.ts';

const styleFile = `${import.meta.dirname}/../../../../packages/visualizair/tests/style_default.json`;
/** The built-in style, as the server sends it. */
export const style = (JSON.parse(readFileSync(styleFile, 'utf8')) as StyleAnswer).light;

type Values = (string | number | boolean | null)[];

const kindOf = (values: Values): ColumnInfo['kind'] => {
  const example = values.find((value) => value !== null);
  return typeof example === 'string' ? 'text' : typeof example === 'boolean' ? 'boolean' : 'number';
};

/** What the server would say about these columns. */
export function tableInfo(
  name: string,
  columns: Record<string, Values>,
  more: Partial<TableInfo> & { units?: Record<string, string>; times?: string[]; event?: string } = {},
): TableInfo {
  const { units = {}, times = [], event, ...info } = more;
  return {
    ...{ name, title: name, truncated: false, flights: null },
    rows: Object.values(columns)[0]?.length ?? 0,
    columns: Object.entries(columns).map(([column, values]) => ({
      ...{ name: column, title: column, unit: units[column] ?? '', decimals: null, hidden: false },
      event: column === event,
      kind: times.includes(column) ? 'time' : kindOf(values),
    })),
    ...info,
  };
}

/** What a table of attributes says about itself, for rows that `resultTable` made. */
export const aboutRows = ({ info }: ArrowResultTable, title = 'Cells') => ({
  ...{ title, notes: [], columns: info.columns, info: null },
});

export const resultTable = (
  columns: Record<string, Values>,
  more?: Parameters<typeof tableInfo>[2],
): ArrowResultTable => new ArrowResultTable(tableInfo('table', columns, more), arrowBytes(columns));

export function resultInfo(id: string, tables: TableInfo[], layers: LayerSpec[] = []): ResultInfo {
  const scope = {
    ...{ start: null, end: null, altitudeMin: null, altitudeMax: null, recurring: null, where: null },
  };
  return {
    ...{ id, analysis: 'test.cells', title: 'Cells', params: {}, dataset: 'day', datasetVersion: 'v1' },
    ...{ scope: { ...scope, flights: 4 }, flights: 4, facts: [], notes: [], charts: [] },
    ...{ created: 0, seconds: 1, hideTracks: false, tables, layers },
  };
}

export const job = (id: string, state: Job['state'], more: Partial<Job> = {}): Job => ({
  ...{ id, kind: 'analysis', title: 'Cells', state, progress: 0, text: '', result: null, error: null },
  ...{ source: null, signIn: null },
  ...more,
});
