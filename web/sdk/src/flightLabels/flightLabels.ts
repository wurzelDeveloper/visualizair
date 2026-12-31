import { type Api, ApiError, isAbort } from '../api.ts';
import type { Attributes, AttributesSource } from '../plugin/attributes.ts';
import { LoadedAttributes } from '../plugin/attributeTable.ts';
import { AnalysisError } from '../plugin/run.ts';
import type { ListedAttributes } from '../plugin/types.ts';
import type { FlightPaint, OpenDataset, ResolvedStyle } from '../types.ts';
import { findLabelColumn, labelsName, labelsPart, listedLabels, OWNER, tableColumns } from './columns.ts';
import { labelPaint, waitingPaint } from './paint.ts';
import { LabelRows } from './rows.ts';
import type {
  ChangedLabelColumn,
  FlightLabelsApi,
  FlightLabelsState,
  GivenLabel,
  LabelChange,
  LabelColumnInfo,
  LabelColumnRef,
  LabelsAnswer,
  LabelSetInfo,
  LabelSummary,
  LabelWrite,
  NewLabelColumn,
  ReadLabels,
} from './types.ts';

export interface FlightLabelsParts {
  api: Pick<
    Api,
    | 'labels'
    | 'createLabelSet'
    | 'addLabelColumn'
    | 'changeLabelColumn'
    | 'saveLabelName'
    | 'labelTable'
    | 'saveLabel'
    | 'labelsOfFlight'
    | 'labelSummary'
  >;
  attributes: Attributes;
  /** The open dataset, or null. */
  current(): Pick<OpenDataset, 'detail' | 'flights'> | null;
  /** Labels came, or the sets have other columns: what depends on them may be out of date. */
  onChange(): void;
}

/** What others write is read at most this often. */
const OTHERS_MS = 1000;
/** The numbers of the sets follow the own labels only after a rest. */
const REST_MS = 1500;
/** Saved labels that stay in the list, for whoever says so on the page. */
const KEPT = 20;

type Loaded = { rows: LabelRows; version: string; column: LabelColumnInfo };
type Write = LabelWrite & {
  readonly seen: boolean;
  /** The server did not answer, so it is worth to try again by itself. */
  readonly isLost: boolean;
};
type State = Omit<FlightLabelsState, 'writes'> & { readonly writes: readonly Write[] };
/** What was on the screen of one recording: tables, and by table the flights whose labels of others somebody asked for. */
type Seen = { recording: string; tables: Set<string>; flights: Map<string, Set<number>> };
type Event = { set: string | null; columns: string[] | null; version: string };

/**
 * The labels of the open recording. They are the tables "labels.<set>.<column>" of the attributes, and a new label puts a
 * changed table in the place of the old one. Everything that the page writes goes through here, one after the other.
 */
export class FlightLabels implements FlightLabelsApi, AttributesSource {
  readonly owner = OWNER;
  private readonly parts: FlightLabelsParts;
  private readonly listeners = new Set<() => void>();
  private now: State = { answer: null, problem: null, writes: [], gone: [] };
  private listed: readonly ListedAttributes[] = [];
  private readonly tables = new Map<string, Loaded>();
  /** Ends with the open recording. */
  private closing = new AbortController();

  private reloading: Promise<void> | null = null;
  private reloadsAgain = false;
  private rest: ReturnType<typeof setTimeout> | undefined;

  /** Grows with every answer about a label, so that a table from before is not taken for a new one. */
  private clock = 0;
  private lastWrite = 0;
  private sending: number | null = null;
  /**
   * Versions that came from own labels. The event of each says nothing new, and it comes once. After that, the same version
   * is news: it comes back when somebody puts an older file in the place of a newer one, and the system keeps its times.
   */
  private readonly own = new Set<string>();
  /** What came while an own label was on its way: perhaps it is about that one. */
  private postponed: Event[] = [];
  private readonly outdated = new Set<string>();
  private others: ReturnType<typeof setTimeout> | undefined;
  private othersAt = -Infinity;

  private seen: Seen = nothingSeen();
  /** Of the recording before: what was begun there is given when its card goes away, which is after it was closed. */
  private seenBefore: Seen = nothingSeen();
  private painted: { parts: readonly unknown[]; paint: FlightPaint } | null = null;

  constructor(parts: FlightLabelsParts) {
    this.parts = parts;
    parts.attributes.addSource(this);
  }

  get state(): FlightLabelsState {
    return this.now;
  }

  /** All versions as one text, for what was calculated with labels. Null until they are known. */
  get version(): string | null {
    return this.now.answer?.sets.map(({ name, version }) => `${name} ${version}`).join('\n') ?? null;
  }

  onChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  }

  // ---------------------------------------------------------------- the sets

  reload(): Promise<void> {
    if (this.reloading) this.reloadsAgain = true;
    else this.reloading = this.askForSets().finally(() => (this.reloading = null));
    return this.reloading;
  }

  private async askForSets(): Promise<void> {
    do {
      this.reloadsAgain = false;
      const { clock } = this;
      try {
        const answer = await this.parts.api.labels();
        // It may be from before a label that was saved in the meantime.
        if (clock === this.clock) this.adopt(answer);
        else this.reloadsAgain = true;
      } catch (error) {
        this.set({ problem: error instanceof Error ? error.message : String(error) });
        return;
      }
    } while (this.reloadsAgain);
  }

  private adopt(answer: LabelsAnswer): void {
    this.listed = listedLabels(answer);
    const known = [...(this.now.answer?.sets ?? []), ...this.now.gone];
    const gone = known.filter(({ name }) => !answer.sets.some((set) => set.name === name));
    this.now = { ...this.now, answer, problem: null, gone };
    // Another name or colour of a value needs no new rows.
    for (const [name, table] of this.tables) {
      const column = findLabelColumn(answer, name);
      if (!column || looksLike(column, table.column)) continue;
      this.tables.set(name, { ...table, column });
      this.show(name);
    }
    const { attributes } = this.parts;
    attributes.sourceChanged(OWNER);
    // The colours want a column that could not be found before.
    const name = this.painted?.parts[0] as string | undefined;
    if (name && attributes.state(name).status === 'failed' && findLabelColumn(answer, name))
      attributes.load(name).catch(() => undefined);
    this.publish();
    this.parts.onChange();
  }

  async create(title: string, by: string): Promise<LabelSetInfo> {
    return this.take(await this.parts.api.createLabelSet(title, by));
  }

  async addColumn(set: string, column: NewLabelColumn): Promise<LabelSetInfo> {
    return this.take(await this.parts.api.addLabelColumn(set, column));
  }

  async changeColumn(set: string, column: string, change: ChangedLabelColumn): Promise<LabelSetInfo> {
    return this.take(await this.parts.api.changeLabelColumn(set, column, change));
  }

  async propose(name: string): Promise<void> {
    await this.parts.api.saveLabelName(name);
    const { answer } = this.now;
    if (answer) this.set({ answer: { ...answer, me: name } });
  }

  /** A set as it is after a change of the page. */
  private take(info: LabelSetInfo): LabelSetInfo {
    this.clock += 1;
    const { answer } = this.now;
    if (!answer) return info;
    const before = answer.sets.find(({ name }) => name === info.name);
    // Otherwise the event was here first, or there is none: that of a new set has another version.
    if (before && before.version !== info.version) this.own.add(info.version);
    // The rows stay as they are.
    for (const table of this.tablesOf(info.name))
      if (table.version === before?.version) table.version = info.version;
    const sets = before
      ? answer.sets.map((set) => (set === before ? info : set))
      : [...answer.sets, info].sort((a, b) => (a.name < b.name ? -1 : 1));
    this.adopt({ ...answer, sets });
    return info;
  }

  // ---------------------------------------------------------------- tables for filters, colours and the list

  list(): readonly ListedAttributes[] {
    return this.listed;
  }

  async load(name: string, signal: AbortSignal): Promise<LoadedAttributes> {
    const open = this.parts.current();
    const part = labelsPart(name);
    if (!open || !part) throw new AnalysisError('No recording is open', null);
    if (!this.now.answer) await this.reload();
    if (!this.now.answer) throw new AnalysisError(this.now.problem ?? 'The label sets are not known', null);
    const { api } = this.parts;
    for (;;) {
      signal.throwIfAborted();
      const { clock } = this;
      const answer = await api.labelTable(open.detail.id, part.set, part.column, signal);
      signal.throwIfAborted();
      // The numbers of the flights would belong to other ones.
      if (answer.datasetVersion !== open.detail.version)
        throw new AnalysisError('The recording has changed. Open it again', null);
      const column = findLabelColumn(this.now.answer, name) ?? (await this.lookAgain(name));
      signal.throwIfAborted();
      // A label was saved in the meantime, and it may be missing here.
      if (clock !== this.clock) continue;
      if (!column) throw new AnalysisError('This label column is not on this computer', null);
      this.tables.set(name, { rows: LabelRows.read(answer.bytes), version: answer.version, column });
      return this.made(name, open.flights);
    }
  }

  /** The table is there, so the column must be a new one. */
  private async lookAgain(name: string): Promise<LabelColumnInfo | null> {
    await this.reload();
    return findLabelColumn(this.now.answer, name);
  }

  private made(name: string, flights: OpenDataset['flights']): LoadedAttributes {
    const { rows, column } = this.tables.get(name)!;
    const title = this.listed.find((entry) => entry.name === name)?.title ?? column.title;
    const notes = column.description ? [column.description] : [];
    return new LoadedAttributes({ title, notes, columns: tableColumns(column), info: null }, rows, flights);
  }

  /** Puts what is in `tables` in the place of what the filters have, if they have it. */
  private show(name: string): void {
    const open = this.parts.current();
    const { attributes } = this.parts;
    if (open && attributes.state(name).table) attributes.replace(name, this.made(name, open.flights));
  }

  private tablesOf(set: string): Loaded[] {
    return [...this.tables].flatMap(([name, table]) => (labelsPart(name)!.set === set ? [table] : []));
  }

  // ---------------------------------------------------------------- what others write

  receive(event: Event): void {
    if (this.sending !== null) this.postponed.push(event);
    else this.heed(event);
  }

  private heed({ set, columns, version }: Event): void {
    if (this.own.delete(version)) return;
    const before = this.now.answer?.sets.find(({ name }) => name === set)?.version;
    for (const [name, table] of this.tables) {
      const part = labelsPart(name)!;
      if (set !== null && part.set !== set) continue;
      if (columns?.includes(part.column) ?? true) this.outdated.add(name);
      else if (table.version === before) table.version = version;
    }
    if (set !== null) this.setVersion(set, version);
    this.readSoon();
  }

  private readSoon(): void {
    if (this.others !== undefined) return;
    const wait = Math.max(0, this.othersAt + OTHERS_MS - performance.now());
    this.others = setTimeout(() => void this.readOthers(), wait);
  }

  private async readOthers(): Promise<void> {
    await this.reload();
    this.others = undefined;
    this.othersAt = performance.now();
    const names = [...this.outdated];
    this.outdated.clear();
    const { signal } = this.closing;
    await Promise.all(
      names.map(async (name) => {
        const table = this.tables.get(name);
        const set = this.now.answer?.sets.find((other) => other.name === labelsPart(name)!.set);
        if (!table || !set || table.version === set.version) return;
        try {
          await this.load(name, signal);
          this.show(name);
        } catch (error) {
          // It stays as it was, and is read again with the next label.
          if (!isAbort(error)) console.warn(`The labels "${name}" could not be read again`, error);
        }
      }),
    );
  }

  /** The connection was lost, so nobody knows what was missed. */
  reconnected(): void {
    this.own.clear(); // their events may be among what was missed
    for (const name of this.tables.keys()) this.outdated.add(name);
    this.readSoon();
    for (const { id, state, isLost } of this.now.writes) if (state === 'failed' && isLost) this.again(id);
  }

  // ---------------------------------------------------------------- writing

  give(label: GivenLabel): void {
    if (label.flights.length === 0) return;
    const recording = `${label.dataset} ${label.version}`;
    const seen = [this.seen, this.seenBefore].find((other) => other.recording === recording);
    const write: Write = {
      ...{ ...label, id: ++this.lastWrite },
      ...{ state: 'saving', error: null, moment: Infinity, isLost: false, isObsolete: false },
      seen: seen !== undefined && isSeen(seen, label, label.flights),
    };
    this.set({ writes: [...withoutOlder(this.now.writes, write, this.sending), write] });
    void this.send();
  }

  again(id?: number): void {
    const writes = this.now.writes.map((write) =>
      write.state === 'failed' && !write.isObsolete && (id === undefined || write.id === id)
        ? { ...write, state: 'saving' as const, error: null }
        : write,
    );
    this.set({ writes });
    void this.send();
  }

  forget(id: number): void {
    this.set({ writes: this.now.writes.filter((write) => write.id !== id || write.state !== 'failed') });
  }

  private async send(): Promise<void> {
    if (this.sending !== null) return;
    for (;;) {
      const next = this.now.writes.find(({ state }) => state === 'saving');
      if (!next) break;
      this.sending = next.id;
      try {
        await this.save(next);
      } finally {
        this.sending = null;
      }
    }
    for (const event of this.postponed.splice(0)) this.heed(event);
  }

  private async save(write: Write): Promise<void> {
    const { id, dataset, version, set, setId, column, flights, value, by, over, seen } = write;
    let change: LabelChange;
    try {
      change = await this.parts.api.saveLabel(dataset, set, {
        ...{ version, setId, flights: [...flights], column, value, by, seen: seen ? ['others'] : [] },
        ...(over && { over: [...over] }),
      });
    } catch (error) {
      const isLost = error instanceof ApiError && error.status === 0;
      const isObsolete = error instanceof ApiError && error.status === 409 && error.field === 'version';
      const message = error instanceof Error ? error.message : String(error);
      this.replace(id, { state: 'failed', error: message, isLost, isObsolete });
      // What was said in the meantime takes its place.
      const rest = this.now.writes.filter((other) => other.id > id);
      const writes = rest.reduce((kept, other) => withoutOlder(kept, other, null), this.now.writes);
      if (writes !== this.now.writes) this.set({ writes });
      return;
    }
    this.clock += 1;
    this.own.add(change.version);
    this.replace(id, { state: 'saved', moment: this.clock });
    this.apply(write, change);
    clearTimeout(this.rest);
    this.rest = setTimeout(() => void this.reload(), REST_MS);
  }

  /** Puts the answer into the tables. */
  private apply({ dataset, set, column }: Write, change: LabelChange): void {
    const { before, version, flights, rows } = change;
    const { detail } = this.parts.current() ?? {};
    if (detail?.id === dataset && detail.version === change.datasetVersion) {
      const own = labelsName({ set, column });
      for (const [name, table] of this.tables) {
        if (labelsPart(name)!.set !== set) continue;
        const isComplete = table.version === before;
        const changed = name === own ? table.rows.with(flights, rows) : table.rows;
        // Without what others have written before it, it is no version that the server knows.
        this.tables.set(name, { ...table, rows: changed, version: isComplete ? version : '' });
        if (name !== own) continue;
        this.show(name);
        if (!isComplete) {
          this.outdated.add(name);
          this.readSoon();
        }
      }
    }
    this.setVersion(set, version);
  }

  private setVersion(set: string, version: string): void {
    const { answer } = this.now;
    if (!answer) return;
    const sets = answer.sets.map((other) => (other.name === set ? { ...other, version } : other));
    this.set({ answer: { ...answer, sets } });
    this.parts.onChange();
  }

  private replace(id: number, change: Partial<Write>): void {
    const writes = this.now.writes.map((write) => (write.id === id ? { ...write, ...change } : write));
    const saved = writes.filter(({ state }) => state === 'saved');
    const old = new Set(saved.slice(0, -KEPT));
    this.set({ writes: writes.filter((write) => !old.has(write)) });
  }

  // ---------------------------------------------------------------- one flight, and what was on the screen

  async read(set: string, flight: number, signal?: AbortSignal): Promise<ReadLabels> {
    const open = this.parts.current();
    if (!open) throw new Error('No recording is open');
    const { clock: moment } = this;
    const { id, version } = open.detail;
    return { ...(await this.parts.api.labelsOfFlight(id, version, flight, set, signal)), moment };
  }

  summary(set: string, signal?: AbortSignal): Promise<LabelSummary> {
    const open = this.parts.current();
    if (!open) return Promise.reject(new Error('No recording is open'));
    return this.parts.api.labelSummary(open.detail.id, set, signal);
  }

  saw(what: (LabelColumnRef & { flight: number }) | string): void {
    const open = this.parts.current();
    if (!open) return;
    const { seen } = this;
    seen.recording = `${open.detail.id} ${open.detail.version}`;
    if (typeof what === 'string') return void (labelsPart(what) && seen.tables.add(what));
    const name = labelsName(what);
    const flights = seen.flights.get(name) ?? new Set();
    seen.flights.set(name, flights.add(what.flight));
  }

  hasSeen(column: LabelColumnRef, flights: readonly number[]): boolean {
    return isSeen(this.seen, column, flights);
  }

  /** The colours of the flights by the label column with this name. Asks for its table if it is not there yet. */
  paint(name: string, style: ResolvedStyle): FlightPaint | null {
    const open = this.parts.current();
    if (!open) return null;
    const { attributes } = this.parts;
    if (attributes.state(name).status === 'off') attributes.load(name).catch(() => undefined);
    const { table, error } = attributes.state(name);
    const column = this.tables.get(name)?.column ?? null;
    const parts = [name, style, open.flights, table, column, error];
    if (this.painted && parts.every((part, i) => part === this.painted!.parts[i])) return this.painted.paint;
    const { flights } = open;
    const title = this.listed.find((entry) => entry.name === name)?.title ?? 'Labels';
    const paint =
      table && column
        ? labelPaint(style, name, column, table, flights)
        : waitingPaint(style, name, title, error?.message ?? 'The labels are loading', flights.length);
    this.painted = { parts, paint };
    return paint;
  }

  // ---------------------------------------------------------------- the end

  /** The recording closes. The tables number its flights. What is on its way to the disk goes on. */
  closed(): void {
    this.closing.abort();
    this.closing = new AbortController();
    this.tables.clear();
    this.outdated.clear();
    this.seenBefore = this.seen;
    this.seen = nothingSeen();
    this.painted = null;
  }

  destroy(): void {
    this.closed();
    clearTimeout(this.rest);
    clearTimeout(this.others);
    this.listeners.clear();
  }

  private set(change: Partial<State>): void {
    this.now = { ...this.now, ...change };
    this.publish();
  }

  private publish(): void {
    for (const listener of [...this.listeners]) listener();
  }
}

const nothingSeen = (): Seen => ({ recording: '', tables: new Set(), flights: new Map() });

function isSeen(
  { tables, flights: asked }: Seen,
  column: LabelColumnRef,
  flights: readonly number[],
): boolean {
  const name = labelsName(column);
  const ofFlights = asked.get(name);
  return tables.has(name) || (ofFlights !== undefined && flights.some((id) => ofFlights.has(id)));
}

/**
 * Without what a newer label says anew: if an older one was saved after it, that would count. One that is on its way right
 * now cannot be called back; it is older on the disk too.
 */
function withoutOlder(writes: readonly Write[], newer: Write, sending: number | null): readonly Write[] {
  const isSame = (write: Write): boolean =>
    write.id < newer.id &&
    write.id !== sending &&
    write.state !== 'saved' &&
    write.dataset === newer.dataset &&
    write.version === newer.version &&
    write.set === newer.set &&
    write.setId === newer.setId &&
    write.column === newer.column &&
    write.by === newer.by &&
    (write.over === undefined) === (newer.over === undefined);
  if (!writes.some(isSame)) return writes;
  const said = new Set(newer.flights);
  return writes.flatMap((write) => {
    if (!isSame(write)) return [write];
    const flights = write.flights.filter((flight) => !said.has(flight));
    return flights.length > 0 ? [{ ...write, flights }] : [];
  });
}

/** Whether both are drawn and named in the same way. How many labels there are does not matter. */
function looksLike(a: LabelColumnInfo, b: LabelColumnInfo): boolean {
  const look = ({ title, description, kind, ordered, unit, values }: LabelColumnInfo): string =>
    JSON.stringify([title, description, kind, ordered, unit, values]);
  return look(a) === look(b);
}
