import type { Api } from '../api.ts';
import { ArrowResultTable } from './resultTable.ts';
import type { AnalysisResult, ResultInfo } from './types.ts';

/** A result on the server. Its tables come when they are needed, each one once. */
export class LoadedResult implements AnalysisResult {
  readonly info: ResultInfo;
  /** The tables that have arrived. */
  readonly tables = new Map<string, ArrowResultTable>();
  private readonly api: Pick<Api, 'table'>;
  private readonly requests = new Map<string, Promise<ArrowResultTable>>();

  constructor(info: ResultInfo, api: Pick<Api, 'table'>) {
    this.info = info;
    this.api = api;
  }

  table(name: string): Promise<ArrowResultTable> {
    let request = this.requests.get(name);
    if (!request) {
      this.requests.set(name, (request = this.load(name)));
      // The next one who asks tries again.
      request.catch(() => this.requests.delete(name));
    }
    return request;
  }

  private async load(name: string): Promise<ArrowResultTable> {
    const { id, tables } = this.info;
    const info = tables.find((table) => table.name === name);
    if (!info) {
      const names = tables.map((table) => table.name).join(', ') || 'none';
      throw new Error(`The result has no table "${name}". It has: ${names}`);
    }
    const table = new ArrowResultTable(info, await this.api.table(id, name));
    this.tables.set(name, table);
    return table;
  }
}
