import type { DatasetDetail } from '../types.ts';
import { pointsName } from './names.ts';
import type { ListedAttributes } from './types.ts';

/** Columns of the engine whose values change during a flight. The same titles as in the engine (plugins/points.py). */
const OF_THE_ENGINE = { squawk: 'Squawk', callsign: 'Callsign during the flight' };
/** Types of DuckDB by which nobody can filter: lists, structures, bytes. */
const NO_VALUE = /\[\d*\]$|^(STRUCT|MAP|UNION|BLOB|BIT|VARIANT|GEOMETRY)/;

/**
 * The columns of the positions as attributes. The list needs no answer of the server: the manifest names the columns that a
 * source has added. Those with one value for each flight are in the table of flights and not here.
 */
export function attributesOfPoints(detail: Pick<DatasetDetail, 'manifest'>): ListedAttributes[] {
  const entry = (column: string, title: string): ListedAttributes => ({
    ...{ id: column, name: pointsName(column), plugin: 'points', title },
    description: '',
    labels: false,
  });
  return [
    ...Object.entries(OF_THE_ENGINE).map(([column, title]) => entry(column, title)),
    ...extraColumns(detail)
      .filter(([, type]) => !NO_VALUE.test(type))
      .map(([column]) => entry(column, column)),
  ];
}

/** Name and type of each column that a source has given to the positions. */
function extraColumns({ manifest }: Pick<DatasetDetail, 'manifest'>): [string, string][] {
  const { points } = (manifest?.extra_columns ?? {}) as { points?: unknown };
  return typeof points === 'object' && points !== null
    ? Object.entries(points).map(([column, type]) => [column, String(type)])
    : [];
}
