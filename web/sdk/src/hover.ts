/** Finds the flight under the pointer, seldom enough that nobody notices the cost. */
export interface HoverOptions {
  /** Index of the flight at a point, or null. */
  pick(x: number, y: number): number | null;
  /** True while the map draws anyway and has no time for this. */
  isBusy(): boolean;
  onHover(hover: { index: number; x: number; y: number } | null): void;
}

/** A pick takes about as long as one frame. This many times as long passes until the next one. */
const PAUSE = 4;
const SHORTEST_PAUSE_MS = 40;
/** During movement and playback the pointer has to rest for so long. */
const REST_MS = 200;

export class Hover {
  private readonly options: HoverOptions;
  private pointer: { x: number; y: number } | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private nextPick = 0;
  private shown = false;

  constructor(options: HoverOptions) {
    this.options = options;
  }

  move(x: number, y: number): void {
    this.pointer = { x, y };
    if (this.options.isBusy()) {
      // Every movement starts the time of rest anew.
      clearTimeout(this.timer);
      this.timer = undefined;
    }
    this.schedule();
  }

  leave(): void {
    this.pointer = null;
    clearTimeout(this.timer);
    this.timer = undefined;
    if (!this.shown) return;
    this.shown = false;
    this.options.onHover(null);
  }

  private schedule(): void {
    if (this.timer !== undefined) return;
    const wait = this.options.isBusy() ? REST_MS : Math.max(0, this.nextPick - performance.now());
    this.timer = setTimeout(() => this.pick(), wait);
  }

  private pick(): void {
    this.timer = undefined;
    if (!this.pointer) return;
    const { x, y } = this.pointer;
    const begin = performance.now();
    const index = this.options.pick(x, y);
    const end = performance.now();
    this.nextPick = end + Math.max(SHORTEST_PAUSE_MS, PAUSE * (end - begin));
    if (index === null && !this.shown) return;
    this.shown = index !== null;
    this.options.onHover(index === null ? null : { index, x, y });
  }
}
