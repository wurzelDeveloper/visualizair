import {
  ApiError,
  readGeneral,
  readState,
  type DatasetDetail,
  type LastOpened,
  type LastView,
  type ViewerApi,
  type ViewerState,
} from '@visualizair/sdk';
import { NOTHING_MARKED } from '../airspace/useAero';
import type { LastViews } from '../services';
import {
  aeroOfOldVersion,
  bytesOf,
  changesOf,
  forgetOldVersion,
  hadLongList,
  hasOtherTimes,
  toKeep,
} from './kept';

const WRITE_MS = 2000;
/** Browsers send at most 64 KB while a page closes, all its requests together. */
const MOST_WHILE_CLOSING = 60 * 1024;
/** Such a list of flights is more than that. It is written soon, because it cannot be written at the end. */
const LONG_LIST = 5000;
const WRITE_LONG_MS = 300;
/** An empty map does not wait longer for what was kept. */
const PATIENCE_MS = 2000;
/** While another recording is still shown, there is time, and a guess would mix up the two. */
const PATIENCE_LATER_MS = 10_000;

export interface Kept {
  state: Partial<ViewerState>;
  hadLongList: boolean;
  /** Whether the recording has other times now, and may be in another place. */
  hasMoved(detail: DatasetDetail): boolean;
}

interface Open {
  /** Null: the airspaces alone. */
  detail: DatasetDetail | null;
  /** What the server has or is about to get, or how the place was opened: that alone is nothing to keep. */
  base: Readonly<ViewerState>;
  now: Readonly<ViewerState>;
  /** It was opened in another way than the server knows, and somebody wanted that. */
  isOther: boolean;
}

/** `version`: of the files to which the state belongs. The server takes it for no others. */
type Entry = Pick<LastView, 'state' | 'version'>;

/**
 * Keeps on the server what is shown, so that the next start goes on there. It sends only what somebody has changed since
 * the place was opened, because whoever only looks, perhaps with `--fresh` or after a failed request, must not lose what
 * was kept.
 */
export class Memory {
  /** The start of the server that has answered; null if none has. */
  run: string | null = null;
  private open: Open | null = null;
  /** As `base`, for what is the same for all recordings. It can be changed before the first one is open. */
  private generalBase: Readonly<ViewerState>;
  /** Since the place was opened. Before that, the map moves by itself to fit. */
  private isTouched = false;
  /**
   * What the server does not have yet, by recording, and the last one was opened last. `state` null: only that it was
   * opened.
   */
  private readonly unsent = new Map<string | null, Entry>();
  private unsentGeneral: LastView['general'] = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private writing: Promise<void> = Promise.resolve();
  private isUnread = false;
  private hasComplained = false;

  constructor(
    private readonly viewer: ViewerApi,
    private readonly last: LastViews,
    /** Called once at most for reading, and once for writing. */
    private readonly onProblem: (text: string) => void,
    /** Somebody has asked for a page without what was kept, so the defaults take its place. */
    private readonly startsOver = false,
  ) {
    this.generalBase = viewer.store.get();
  }

  /** Returns the function that ends it. */
  follow(): () => void {
    const { viewer } = this;
    const stops = [
      viewer.store.subscribe(null, (state, changed) => this.changed(state, changed)),
      // At the first start of the airspaces alone nothing else may change.
      viewer.on('place', () => this.changed(viewer.store.get(), new Set())),
      // Nor if the files of the open recording were replaced.
      viewer.on('dataset', () => this.changed(viewer.store.get(), new Set())),
      viewer.playback.onChange(() => this.open && !viewer.playback.playing && this.writeSoon()),
    ];
    addEventListener('pagehide', this.onLeave);
    document.addEventListener('visibilitychange', this.onHide);
    for (const event of TOUCHES) addEventListener(event, this.onTouch, { capture: true, passive: true });
    return () => {
      clearTimeout(this.timer);
      stops.forEach((stop) => stop());
      removeEventListener('pagehide', this.onLeave);
      document.removeEventListener('visibilitychange', this.onHide);
      for (const event of TOUCHES) removeEventListener(event, this.onTouch, { capture: true });
    };
  }

  /** What was open last, or null without an answer. */
  async opened(): Promise<LastOpened | null> {
    const answer = await this.ask((signal) => this.last.opened(signal));
    this.run = answer?.run ?? null;
    return answer ?? null;
  }

  /** Takes over what is the same for all recordings. Only at the start: later, what is set in the page counts. */
  adopt({ general }: LastOpened): void {
    const { aero, ...rest } = general ? readGeneral(general) : aeroOfOldVersion();
    this.viewer.store.set({ ...rest, ...(aero && { aero: { ...aero, ...NOTHING_MARKED } }) });
    this.generalBase = this.viewer.store.get();
  }

  /** The same from before a reload, which nobody has changed either. Returns the rest of that view. */
  adoptView(view: Partial<ViewerState>): Partial<ViewerState> {
    const { store } = this.viewer;
    store.set(readGeneral(view));
    this.generalBase = store.get();
    return readState(view, store.get().playback);
  }

  /** Somebody has opened this place, and not as it was left. */
  keepAsOpened(): void {
    if (!this.open) return;
    this.open.isOther = true;
    this.writeSoon();
  }

  /** How a recording was left, or for null the airspaces alone. */
  async stateOf(dataset: string | null): Promise<Kept> {
    void this.write();
    // What is still on its way is newer than what the server would answer, and the map need not wait for it.
    const kept =
      this.unsent.get(dataset)?.state ??
      (await this.ask((signal) => this.last.state(dataset, signal))) ??
      null;
    return {
      state: readState(kept, this.viewer.store.get().playback),
      hadLongList: hadLongList(kept),
      hasMoved: (detail) => hasOtherTimes(kept, detail),
    };
  }

  /**
   * Whether another server has taken the place of the one that the page knew. If so, nothing of the old one goes to it.
   * Without an answer it counts as another one: what the server keeps is right in both cases.
   */
  async isElsewhere(): Promise<boolean> {
    const before = this.run;
    await this.opened();
    if (before !== null && this.run === before) return false;
    clearTimeout(this.timer);
    this.timer = undefined;
    this.unsent.clear();
    this.unsentGeneral = null;
    this.open = null;
    this.generalBase = this.viewer.store.get();
    return true;
  }

  /** Says that something could not be read, once there is something on the map. */
  tellUnread(): void {
    if (this.isUnread) this.onProblem('The filters and settings of last time could not be read.');
    this.isUnread = false;
  }

  /** Undefined if there is no answer, which is not the same as an answer that nothing was kept. */
  private async ask<T>(request: (signal: AbortSignal) => Promise<T>): Promise<T | undefined> {
    const signal = AbortSignal.timeout(this.viewer.place === null ? PATIENCE_MS : PATIENCE_LATER_MS);
    for (let attempt = 0; attempt < 2 && !signal.aborted; attempt++) {
      try {
        return await request(signal);
      } catch {
        // Once more, and then the page goes on without.
      }
    }
    this.isUnread = true;
    return undefined;
  }

  private changed(state: Readonly<ViewerState>, changed: ReadonlySet<keyof ViewerState>): void {
    const { place, current, playback } = this.viewer;
    // While a recording closes, its state already loses the playback, and nobody has chosen that.
    if (place === null || (place === 'recording' && current?.detail.id !== state.dataset)) return;
    const detail = current?.detail ?? null;
    if (this.open?.detail !== detail) return this.enter(state, detail);
    this.open.now = state;
    if (changed.has('camera') && !this.isTouched)
      this.open.base = { ...this.open.base, camera: state.camera };
    // The clock moves the time several times per second. Its end counts, and then it has stopped.
    if (!playback.playing || [...changed].some((key) => !CLOCK.has(key))) this.writeSoon();
  }

  /** Another place is open. */
  private enter(state: Readonly<ViewerState>, detail: DatasetDetail | null): void {
    // The last changes of the one before.
    this.collect();
    // Of this recording, before its files were replaced: the server does not take them any more, but they are shown.
    const old = detail && this.unsent.get(detail.id);
    const isReplaced = Boolean(old) && old!.version !== detail!.version;
    if (isReplaced) this.unsent.delete(detail!.id);
    void this.write();
    this.isTouched = false;
    // Without an answer about what was open last, the page has opened the first one by name, and nobody has chosen that.
    const isChosen = this.run !== null || (this.open !== null && this.open.now.dataset !== state.dataset);
    const open: Open = { detail, base: state, now: state, isOther: isReplaced && old!.state !== null };
    this.open = open;
    // The viewer is not done yet: it puts the clock where it was.
    queueMicrotask(() => {
      if (this.open !== open) return;
      open.base = open.now = this.viewer.store.get();
      if (this.startsOver) {
        const { general, state } = toKeep(open.now, detail);
        this.unsentGeneral = general;
        this.put(open.now.dataset, state);
      } else if (isChosen) this.put(open.now.dataset, null);
      this.writeSoon();
    });
  }

  /** Puts what has changed into `unsent`. */
  private collect(): void {
    if (!this.open) return;
    const { base, now, detail, isOther } = this.open;
    if (base === now && this.generalBase === now && !isOther) return;
    const isGeneral = changesOf(this.generalBase, now).general;
    const isOwn = isOther || changesOf(base, now).state;
    if (!isGeneral && !isOwn) return;
    const { general, state } = toKeep(now, detail);
    if (isGeneral) this.unsentGeneral = general;
    this.put(now.dataset, isOwn ? state : null);
    this.generalBase = this.open.base = now;
    this.open.isOther = false;
  }

  private put(dataset: string | null, state: LastView['state']): void {
    const version = this.open?.detail?.version ?? null;
    const before = this.unsent.get(dataset);
    this.unsent.delete(dataset); // so that it becomes the last one
    const isSame = before?.version === version;
    this.unsent.set(dataset, { state: state ?? (isSame ? before.state : null), version });
  }

  /** Writes now what is not written yet. Never rejects. */
  private write(): Promise<void> {
    clearTimeout(this.timer);
    this.timer = undefined;
    this.collect();
    // One after the other: two at once could arrive in the wrong order.
    this.writing = this.writing.then(() => this.send());
    return this.writing;
  }

  private async send(): Promise<void> {
    const { unsent, open } = this;
    // After one that is sent late, the server has to hear again what is open.
    if (unsent.size > 0 && open && !unsent.has(open.now.dataset)) this.put(open.now.dataset, null);
    for (const [dataset, entry] of [...unsent]) {
      // A newer one has taken its place, and has its own turn.
      if (unsent.get(dataset) !== entry) continue;
      const general = this.unsentGeneral;
      try {
        await this.last.save({ dataset, general, ...entry });
        this.arrived(dataset, entry, general);
      } catch (error) {
        const status = error instanceof ApiError ? error.status : null;
        // The files of the open recording were replaced. It opens anew in a moment, and then `enter` needs the entry.
        const opensAnew = status === 409 && this.open?.detail?.id === dataset;
        // It will not be taken later either. Everything else is sent again with the next change.
        if (status !== null && [404, 409, 413, 422].includes(status) && !opensAnew)
          this.arrived(dataset, entry, null);
        // Without a server, or without the recording, the page has said so in other words. A replaced one it opens anew.
        if ((status !== null && [0, 401, 403, 404, 409].includes(status)) || this.hasComplained) continue;
        this.hasComplained = true;
        this.onProblem(error instanceof Error ? error.message : String(error));
      }
    }
  }

  private arrived(dataset: string | null, entry: Entry, general: LastView['general']): void {
    if (this.unsent.get(dataset) === entry) this.unsent.delete(dataset);
    if (!general) return;
    if (this.unsentGeneral === general) this.unsentGeneral = null;
    forgetOldVersion();
  }

  private writeSoon(): void {
    const { flights } = this.viewer.store.get().filter;
    const wait = flights && flights.ids.length > LONG_LIST ? WRITE_LONG_MS : WRITE_MS;
    this.timer ??= setTimeout(() => void this.write(), wait);
  }

  private readonly onTouch = (): void => {
    this.isTouched = true;
  };

  /** Many pages are closed while another one is in front. */
  private readonly onHide = (): void => {
    if (document.visibilityState === 'hidden') void this.write();
  };

  /** What is on its way is sent again, because the browser may drop it. */
  private readonly onLeave = (): void => {
    this.collect();
    const general = this.unsentGeneral;
    let left = MOST_WHILE_CLOSING;
    for (const [dataset, entry] of [...this.unsent]) {
      const last = { dataset, general, ...entry };
      const bytes = bytesOf(last);
      // More than that would be refused. What was written last then counts.
      if (bytes > left) continue;
      left -= bytes;
      this.last.save(last, true).then(
        () => this.arrived(dataset, entry, general),
        () => undefined,
      );
    }
  };
}

const CLOCK = new Set<keyof ViewerState>(['timeWindow', 'cursor']);
const TOUCHES = ['pointerdown', 'wheel', 'keydown'] as const;
