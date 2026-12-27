import { equal } from './store.ts';
import type { Playback, PlaybackSettings } from './types.ts';

type Window = [number, number];

/** What the clock moves. */
export interface PlaybackHost {
  /** First and last moment of the dataset. */
  period(): Window;
  /** The time window that is set now. */
  window(): Window;
  /** Shows a moment. Called for every frame; `settled` is true if the others should know now and not only the map. */
  show(window: Window, cursor: number | null, settled: boolean): void;
  /** Speed, trail or the window from before changed. */
  onSettings(settings: PlaybackSettings): void;
  /** Asks for a call of `advance` with the next frame. */
  requestFrame(): void;
}

/** How often the state follows while playing. The map gets every frame. */
const SETTLE_MS = 250;
/** After a pause of the browser, for example in a hidden tab, the time does not jump. */
const LONGEST_STEP_MS = 250;

export const DEFAULT_PLAYBACK: PlaybackSettings = { speed: 60, trail: 1800, window: null };

export class PlaybackClock implements Playback {
  private readonly host: PlaybackHost;
  private readonly tickListeners = new Set<(cursor: number) => void>();
  private readonly changeListeners = new Set<() => void>();
  /** The moment shown now, more exact than the state; null outside playback. */
  private cursor: number | null = null;
  private lastFrame: number | null = null;
  private lastSettled = 0;
  private running = false;
  private settings = DEFAULT_PLAYBACK;

  constructor(host: PlaybackHost) {
    this.host = host;
  }

  get playing(): boolean {
    return this.running;
  }

  get speed(): number {
    return this.settings.speed;
  }

  set speed(speed: number) {
    if (speed > 0) this.change({ speed });
  }

  get trail(): number {
    return this.settings.trail;
  }

  set trail(trail: number) {
    if (!(trail >= 0) || trail === this.trail) return;
    this.change({ trail });
    if (this.cursor !== null) this.show(true);
  }

  /**
   * Starts at the beginning of the window, or goes on after a pause. At the end of the recording it starts again, where
   * it had started before.
   */
  play(): void {
    if (this.running) return;
    const [start, end] = this.host.period();
    if (end <= start) return;
    if (this.cursor === null) this.change({ window: this.host.window() });
    if (this.cursor === null || this.cursor >= end) {
      const from = Math.max(this.settings.window?.[0] ?? start, start);
      this.cursor = from < end ? from : start;
    }
    this.running = true;
    this.lastFrame = null;
    this.show(true);
    this.changed();
    this.host.requestFrame();
  }

  pause(): void {
    if (!this.running) return;
    this.running = false;
    this.show(true);
    this.changed();
  }

  stop(): void {
    if (this.cursor !== null) this.leave(this.settings.window ?? this.host.period());
  }

  /** Ends playback mode with this time window. */
  leave(window: Window): void {
    if (this.cursor === null) return;
    this.cursor = null;
    this.running = false;
    this.host.show(window, null, true);
    this.change({ window: null });
    this.changed();
  }

  /** Somebody else moved the cursor, for example in the timeline. */
  seek(cursor: number): void {
    if (this.cursor === null && !this.settings.window) this.change({ window: this.host.window() });
    this.cursor = cursor;
    this.show(true);
    this.changed();
  }

  /** The settings of a saved view, or of another dataset. */
  configure(settings: PlaybackSettings): void {
    this.change(settings);
  }

  onTick(listener: (cursor: number) => void): () => void {
    this.tickListeners.add(listener);
    return () => void this.tickListeners.delete(listener);
  }

  onChange(listener: () => void): () => void {
    this.changeListeners.add(listener);
    return () => void this.changeListeners.delete(listener);
  }

  /** Moves on by the time since the last frame. */
  advance(now: number): void {
    if (!this.running) return;
    const step = this.lastFrame === null ? 0 : Math.min(now - this.lastFrame, LONGEST_STEP_MS);
    this.lastFrame = now;
    const end = this.host.period()[1];
    this.cursor = Math.min(this.cursor! + (step / 1000) * this.speed, end);
    if (this.cursor >= end) {
      this.pause();
      return;
    }
    const settled = now - this.lastSettled >= SETTLE_MS;
    if (settled) this.lastSettled = now;
    this.show(settled);
    this.host.requestFrame();
  }

  /** Without playback, for another dataset. */
  reset(): void {
    this.cursor = null;
    this.running = false;
    this.change({ window: null });
  }

  private change(patch: Partial<PlaybackSettings>): void {
    const settings = { ...this.settings, ...patch };
    if (equal(settings, this.settings)) return;
    this.settings = settings;
    this.host.onSettings(settings);
    this.changed();
  }

  private show(settled: boolean): void {
    const cursor = this.cursor!;
    const start = Math.min(Math.max(cursor - this.trail, this.host.period()[0]), cursor);
    this.host.show([start, cursor], cursor, settled);
    for (const listener of [...this.tickListeners]) listener(cursor);
  }

  private changed(): void {
    for (const listener of [...this.changeListeners]) listener();
  }
}
