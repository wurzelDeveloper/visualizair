import { type Airborne, isInPeriods, type OpenDataset, type ViewerApi } from '@visualizair/sdk';
import { count } from '../format';
import { clock, DAY, dateTime, dayName, HOUR } from '../time';
import { density } from './density';
import { axisTop, histogramInterval, timeTicks } from './ticks';
import { chosenWindow, isInGap, WINDOW_KEYS } from './window';

export interface TimelineElements {
  /** Takes the pointer and gives the size. */
  plot: HTMLElement;
  canvas: HTMLCanvasElement;
  before: HTMLElement;
  after: HTMLElement;
  body: HTMLElement;
  start: HTMLElement;
  end: HTMLElement;
  /** What is visible of the flights during playback, behind the cursor. */
  trail: HTMLElement;
  cursor: HTMLElement;
  readout: HTMLElement;
  /** Labels for the highest value and half of it. */
  scale: HTMLElement[];
}

type Drag =
  | { kind: 'start' | 'end' }
  | { kind: 'move'; grabbed: number; window: [number, number] }
  | { kind: 'new'; anchor: number; clicked: boolean }
  | { kind: 'pan'; x: number; view: [number, number] }
  | { kind: 'seek' };

const AXIS_HEIGHT = 18;
/** Room above the highest value, for its label. */
const TOP = 4;
/** Half the visible width of a handle. */
const HANDLE = 4;
/** In seconds. Closer than this the histogram would only show single flights as blocks. */
const SHORTEST_VIEW = 120;
/** How much of the histogram the times that are left out keep. Beside the time window it is the same, by CSS. */
const LEFT_OUT = 0.68;
const SHORTEST_WINDOW = 1;
/** Pixels per line, for browsers that count the wheel in lines. One notch is 3 lines or 120 pixels. */
const LINE = 40;
/** One notch makes the visible part half as long again. */
const ZOOM_PER_PIXEL = 0.0035;

/**
 * The histogram and the time window on it. It works on the page directly instead of through React, because during
 * playback the window moves with every frame. The histogram is drawn again only if the data, the zoom or the size
 * change; the window is a few elements that only get a new `transform`.
 */
export class TimelineView {
  private readonly stops: (() => void)[] = [];
  private view: [number, number] = [0, 1];
  private current: OpenDataset | null = null;
  private width = 0;
  private height = 0;
  private interval = 1;
  /** Beginning of the first interval. */
  private origin = 0;
  private all: Float32Array = new Float32Array(0);
  private filtered: Float32Array = new Float32Array(0);
  private drag: Drag | null = null;
  private frame = 0;
  private outdated = true;

  constructor(
    private readonly viewer: ViewerApi,
    private readonly elements: TimelineElements,
    /** The visible part differs from the whole period, or does so no longer. */
    private readonly onZoomed: (zoomed: boolean) => void,
  ) {
    const { plot, start, end } = elements;
    const observer = new ResizeObserver(() => this.resize());
    observer.observe(plot);
    this.stops.push(() => observer.disconnect());
    const listen = <K extends keyof HTMLElementEventMap>(
      target: HTMLElement,
      type: K,
      listener: (event: HTMLElementEventMap[K]) => void,
      options?: AddEventListenerOptions,
    ) => {
      target.addEventListener(type, listener, options);
      this.stops.push(() => target.removeEventListener(type, listener, options));
    };
    listen(plot, 'pointerdown', (event) => this.pointerDown(event));
    listen(plot, 'pointermove', (event) => this.pointerMove(event));
    listen(plot, 'pointerup', () => this.pointerUp());
    listen(plot, 'pointercancel', () => this.pointerUp());
    listen(plot, 'pointerleave', () => this.showReadout(null));
    listen(plot, 'dblclick', () => this.viewer.store.set({ timeWindow: this.period() }));
    listen(plot, 'wheel', (event) => this.wheel(event), { passive: false });
    listen(start, 'keydown', (event) => this.key(event, 'start'));
    listen(end, 'keydown', (event) => this.key(event, 'end'));
    this.stops.push(viewer.store.subscribe(WINDOW_KEYS, () => this.placeWindow()));
    this.stops.push(viewer.store.subscribe(['recurring'], () => this.redraw()));
    this.stops.push(viewer.store.subscribe(['cursor', 'playback'], ({ cursor }) => this.placeCursor(cursor)));
    // While playing, the state follows only a few times per second.
    this.stops.push(viewer.playback.onTick((cursor) => this.placeCursor(cursor)));
  }

  destroy(): void {
    cancelAnimationFrame(this.frame);
    for (const stop of this.stops) stop();
  }

  setData(current: OpenDataset | null): void {
    const other = current?.detail.id !== this.current?.detail.id;
    this.current = current;
    if (other) this.setView(...this.period());
    this.redraw();
    this.place();
  }

  /** Colours, data or size changed. */
  redraw(): void {
    this.outdated = true;
    this.frame ||= requestAnimationFrame(() => {
      this.frame = 0;
      if (this.outdated) this.draw();
      this.outdated = false;
    });
  }

  showAll(): void {
    this.setView(...this.period());
  }

  /** Brings the time window into the visible part, for example after a click on "Day". */
  reveal(): void {
    const [from, to] = this.window();
    const [a, b] = this.view;
    const length = to - from;
    // Too narrow to grab, or outside: show it with some surroundings.
    if (length / (b - a) < 0.02) {
      const around = Math.max(length * 7, SHORTEST_VIEW);
      const middle = (from + to) / 2;
      this.setView(middle - around / 2, middle + around / 2);
    } else if (from < a || to > b) {
      const size = Math.max(b - a, length * 1.5);
      const middle = (from + to) / 2;
      this.setView(middle - size / 2, middle + size / 2);
    }
  }

  private period(): [number, number] {
    return this.current ? [this.current.detail.start, this.current.detail.end] : [0, 1];
  }

  private window(): [number, number] {
    return chosenWindow(this.viewer.store.get());
  }

  private setView(from: number, to: number): void {
    const [start, end] = this.period();
    const size = Math.min(end - start, Math.max(SHORTEST_VIEW, to - from));
    const first = Math.min(Math.max(from, start), end - size);
    this.view = [first, first + size];
    this.onZoomed(size < (end - start) * 0.9999);
    this.redraw();
    this.place();
  }

  private toX(time: number): number {
    const [from, to] = this.view;
    return ((time - from) / (to - from)) * this.width;
  }

  private toTime(event: PointerEvent | WheelEvent): number {
    const [from, to] = this.view;
    const x = event.clientX - this.elements.plot.getBoundingClientRect().left;
    return from + (Math.min(Math.max(x, 0), this.width) / this.width) * (to - from);
  }

  private resize(): void {
    const { plot, canvas } = this.elements;
    this.width = plot.clientWidth;
    this.height = plot.clientHeight;
    const scale = devicePixelRatio;
    canvas.width = Math.round(this.width * scale);
    canvas.height = Math.round(this.height * scale);
    // At once and not in the next frame: a new size empties the canvas.
    this.draw();
    this.place();
  }

  // ---------------------------------------------------------------- window

  private place(): void {
    this.placeWindow();
    this.placeCursor(this.viewer.store.get().cursor);
  }

  /** Places outside the plot end up just beyond its edge. */
  private clampedX(time: number): number {
    return Math.min(Math.max(this.toX(time), -20), this.width + 20);
  }

  private placeWindow(): void {
    if (this.width === 0) return;
    const { before, after, body, start, end } = this.elements;
    const timeWindow = this.window();
    const a = this.clampedX(timeWindow[0]);
    const b = this.clampedX(timeWindow[1]);
    before.style.transform = `scaleX(${Math.max(0, a)})`;
    after.style.transform = `translateX(${b}px) scaleX(${Math.max(0, this.width - b)})`;
    body.style.transform = `translateX(${a}px) scaleX(${Math.max(1, b - a)})`;
    // At the edges the handles stay whole.
    const inside = (x: number) => Math.min(Math.max(x, HANDLE), this.width - HANDLE);
    start.style.transform = `translateX(${a < 0 ? a : inside(a)}px)`;
    end.style.transform = `translateX(${b > this.width ? b : inside(b)}px)`;
    this.describe(timeWindow);
  }

  private placeCursor(moment: number | null): void {
    const { trail, cursor } = this.elements;
    trail.hidden = cursor.hidden = moment === null;
    if (moment === null || this.width === 0) return;
    const x = this.clampedX(moment);
    const tail = this.clampedX(Math.max(this.period()[0], moment - this.viewer.playback.trail));
    cursor.style.transform = `translateX(${x}px)`;
    trail.style.transform = `translateX(${tail}px) scaleX(${Math.max(1, x - tail)})`;
  }

  /** For screen readers. */
  private describe(timeWindow: [number, number]): void {
    const [from, to] = this.period();
    for (const [element, time] of [
      [this.elements.start, timeWindow[0]],
      [this.elements.end, timeWindow[1]],
    ] as const) {
      element.setAttribute('aria-valuemin', String(Math.round(from)));
      element.setAttribute('aria-valuemax', String(Math.round(to)));
      element.setAttribute('aria-valuenow', String(Math.round(time)));
      element.setAttribute('aria-valuetext', `${dateTime(time)} UTC`);
    }
  }

  private setWindow(from: number, to: number): void {
    const [start, end] = this.period();
    this.viewer.store.set({
      timeWindow: [Math.max(start, Math.min(from, to)), Math.min(end, Math.max(from, to))],
    });
  }

  private pointerDown(event: PointerEvent): void {
    if (event.button !== 0 && event.button !== 1) return;
    const { plot, start, end } = this.elements;
    const time = this.toTime(event);
    const { cursor } = this.viewer.store.get();
    const timeWindow = this.window();
    const [periodStart, periodEnd] = this.period();
    const target = event.target as Node;
    const y = event.clientY - plot.getBoundingClientRect().top;
    if (event.button === 1 || y > this.height - AXIS_HEIGHT) {
      this.drag = { kind: 'pan', x: event.clientX, view: this.view };
      event.preventDefault();
    } else if (start.contains(target)) this.drag = { kind: 'start' };
    else if (end.contains(target)) this.drag = { kind: 'end' };
    else if (cursor !== null) {
      this.drag = { kind: 'seek' };
      this.seek(time);
    } else {
      const inside = time >= timeWindow[0] && time <= timeWindow[1];
      const whole = timeWindow[0] <= periodStart && timeWindow[1] >= periodEnd;
      this.drag =
        inside && !whole
          ? { kind: 'move', grabbed: time, window: timeWindow }
          : { kind: 'new', anchor: time, clicked: true };
    }
    plot.setPointerCapture(event.pointerId);
    plot.dataset.drag = this.drag.kind;
  }

  private pointerMove(event: PointerEvent): void {
    const time = this.toTime(event);
    this.showReadout(event);
    const { drag } = this;
    if (!drag) return;
    const timeWindow = this.window();
    const [periodStart, periodEnd] = this.period();
    switch (drag.kind) {
      case 'start':
        return this.setWindow(Math.min(time, timeWindow[1] - SHORTEST_WINDOW), timeWindow[1]);
      case 'end':
        return this.setWindow(timeWindow[0], Math.max(time, timeWindow[0] + SHORTEST_WINDOW));
      case 'move': {
        const [from, to] = drag.window;
        const by = Math.min(Math.max(time - drag.grabbed, periodStart - from), periodEnd - to);
        return this.setWindow(from + by, to + by);
      }
      case 'new': {
        const far = Math.abs(this.toX(time) - this.toX(drag.anchor)) > 3;
        if (drag.clicked && !far) return;
        drag.clicked = false;
        return this.setWindow(drag.anchor, time);
      }
      case 'pan': {
        const [from, to] = drag.view;
        const by = ((drag.x - event.clientX) / this.width) * (to - from);
        return this.setView(from + by, to + by);
      }
      case 'seek':
        return this.seek(time);
    }
  }

  private pointerUp(): void {
    const { drag } = this;
    this.drag = null;
    delete this.elements.plot.dataset.drag;
    if (drag?.kind !== 'new' || !drag.clicked) return;
    // A click beside the window brings it there, with the same length.
    const [from, to] = this.window();
    const [start, end] = this.period();
    const half = (to - from) / 2;
    if (half * 2 >= end - start) return;
    const middle = Math.min(Math.max(drag.anchor, start + half), end - half);
    this.setWindow(middle - half, middle + half);
  }

  private seek(cursor: number): void {
    this.viewer.store.set({ cursor });
  }

  private wheel(event: WheelEvent): void {
    event.preventDefault();
    const [from, to] = this.view;
    const size = to - from;
    const unit = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? LINE : 1;
    const sideways = event.shiftKey ? event.deltaY || event.deltaX : event.deltaX;
    if (event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
      const by = (sideways * unit * size) / this.width;
      this.setView(from + by, to + by);
      return;
    }
    const factor = Math.exp(event.deltaY * unit * ZOOM_PER_PIXEL);
    const at = this.toTime(event);
    const [start, end] = this.period();
    const next = Math.min(end - start, Math.max(SHORTEST_VIEW, size * factor));
    const first = at - ((at - from) / size) * next;
    this.setView(first, first + next);
    this.showReadout(event);
  }

  private key(event: KeyboardEvent, side: 'start' | 'end'): void {
    const [from, to] = this.window();
    const [start, end] = this.period();
    const direction = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
    const time = side === 'start' ? from : to;
    let next: number;
    if (direction) next = time + direction * this.interval * (event.shiftKey ? 10 : 1);
    else if (event.key === 'Home') next = start;
    else if (event.key === 'End') next = end;
    else return;
    event.preventDefault();
    event.stopPropagation();
    if (side === 'start') this.setWindow(Math.min(next, to - SHORTEST_WINDOW), to);
    else this.setWindow(from, Math.max(next, from + SHORTEST_WINDOW));
  }

  // ---------------------------------------------------------------- histogram

  private showReadout(event: PointerEvent | WheelEvent | null): void {
    const { readout } = this.elements;
    readout.hidden = event === null || this.current === null;
    if (event === null || this.current === null) return;
    const time = this.toTime(event);
    const [from, to] = this.view;
    const moment =
      this.interval >= DAY
        ? dayName(time, true)
        : `${to - from > DAY || this.isLong() ? `${dayName(time)} ` : ''}${clock(time, to - from < 6 * HOUR)}`;
    readout.textContent = `${moment}  ·  ${this.figures(time)}`;
    const x = this.toX(time);
    readout.style.transform = `translateX(${x}px) translateX(${x > this.width / 2 ? 'calc(-100% - 10px)' : '10px'})`;
  }

  private figures(time: number): string {
    // As in the drawing: shorter gaps are part of an average.
    if (isInGap(this.current!, time, this.interval)) return 'no data received';
    const { periods } = this.viewer;
    if (periods && this.interval < DAY && !isInPeriods(periods, time, time)) return 'left out';
    if (!this.current!.airborne) return 'aircraft are being counted';
    const at = Math.floor((time - this.origin) / this.interval);
    const all = this.all[at] ?? 0;
    const filtered = this.filtered[at] ?? 0;
    const amount = (value: number) => (value < 10 && value % 1 !== 0 ? value.toFixed(1) : count(value));
    const isFiltered = this.current!.visibleCount < this.current!.flights.length;
    const average = this.interval >= DAY ? ' on average' : '';
    return `${isFiltered ? `${amount(filtered)} of ` : ''}${amount(all)} in the air${average}`;
  }

  private isLong(): boolean {
    const [start, end] = this.period();
    return end - start > DAY;
  }

  private draw(): void {
    const { canvas, plot } = this.elements;
    const context = canvas.getContext('2d');
    if (!context || this.width === 0) return;
    const { width, height } = this;
    const style = getComputedStyle(plot);
    const color = (name: string) => style.getPropertyValue(name).trim();
    context.setTransform(canvas.width / width, 0, 0, canvas.height / height, 0, 0);
    context.clearRect(0, 0, width, height);
    const [from, to] = this.view;
    const bottom = height - AXIS_HEIGHT;
    context.font = `11px ${style.fontFamily}`;
    context.textBaseline = 'middle';

    if (this.current) {
      this.chooseIntervals(from, to);
      const { airborne } = this.current;
      if (airborne) this.count(airborne, to);
      else this.all = this.filtered = new Float32Array(0);
      const top = axisTop(this.all.reduce((a, b) => Math.max(a, b), 0));
      const y = (value: number) => bottom - (value / top) * (bottom - TOP);
      context.fillStyle = color('--plot-all');
      this.area(context, this.all, y, bottom);
      context.fillStyle = color('--plot-filtered');
      this.area(context, this.filtered, y, bottom);
      this.drawGaps(context, color('--plot-gap'), bottom);
      this.dimLeftOut(context, color('--surface'), bottom);
      if (airborne) this.showScale(context, top, color('--grid'), y);
      else for (const label of this.elements.scale) label.hidden = true;
    }

    context.fillStyle = color('--line');
    context.fillRect(0, bottom, width, 1);
    context.textAlign = 'left';
    for (const tick of timeTicks(from, to, width / 84)) {
      const x = Math.max(0, Math.round(this.toX(tick.time)));
      context.fillStyle = color('--line-strong');
      context.fillRect(x, bottom, 1, tick.major ? AXIS_HEIGHT : 5);
      const label = context.measureText(tick.label).width;
      if (x + 5 + label > width - 4) continue;
      context.fillStyle = color(tick.major ? '--text' : '--text-muted');
      context.fillText(tick.label, x + 5, bottom + AXIS_HEIGHT / 2 + 1.5);
    }
  }

  private chooseIntervals(from: number, to: number): void {
    this.interval = histogramInterval(((to - from) / this.width) * 2);
    this.origin = Math.floor(from / this.interval) * this.interval;
  }

  private count(airborne: Airborne, to: number): void {
    const { flights, visible, visibleCount } = this.current!;
    const intervals = Math.ceil((to - this.origin) / this.interval);
    const count = (which: Uint8Array | null) =>
      density(airborne, which, this.origin, this.interval, intervals);
    this.all = count(null);
    this.filtered = visibleCount === flights.length ? this.all : count(visible);
  }

  private area(
    context: CanvasRenderingContext2D,
    levels: Float32Array,
    y: (value: number) => number,
    bottom: number,
  ): void {
    // Single rectangles on whole pixels. One path with all of them would keep the graphics card busy for longer than
    // the whole map, and this runs with every key of a search.
    const scale = devicePixelRatio;
    const snapped = (value: number) => Math.round(value * scale) / scale;
    for (let i = 0; i < levels.length; i++) {
      if (levels[i] === 0) continue;
      const left = snapped(this.toX(this.origin + i * this.interval));
      const right = snapped(this.toX(this.origin + (i + 1) * this.interval));
      // Wide columns are single intervals and get a hairline between them.
      const seam = right - left > 5 ? 1 : 0;
      const top = snapped(Math.min(y(levels[i]!), bottom - 1));
      context.fillRect(left, top, right - left - seam, bottom - top);
    }
  }

  /** Weekdays and hours that do not count look like what lies beside the time window. */
  private dimLeftOut(context: CanvasRenderingContext2D, color: string, bottom: number): void {
    const { periods } = this.viewer;
    if (!periods) return;
    context.save();
    context.globalAlpha = LEFT_OUT;
    context.fillStyle = color;
    let left = 0;
    // One more turn after the last span, for the rest of the plot.
    for (let i = 0; i <= periods.length && left < this.width; i += 2) {
      const right = i < periods.length ? Math.min(this.width, this.toX(periods[i]!)) : this.width;
      if (right > left) context.fillRect(left, 0, right - left, bottom);
      if (i < periods.length) left = Math.max(left, this.toX(periods[i + 1]!));
    }
    context.restore();
  }

  private drawGaps(context: CanvasRenderingContext2D, color: string, bottom: number): void {
    context.save();
    context.beginPath();
    for (const [from, to] of this.current!.detail.gaps) {
      // Inside one interval it is part of an average. Around an airport without night flights, a whole year would
      // otherwise be hatched.
      if (to - from < this.interval) continue;
      const left = this.toX(from);
      const right = this.toX(to);
      if (right < 0 || left > this.width) continue;
      context.rect(left, 0, Math.max(1.5, right - left), bottom);
    }
    context.clip();
    context.strokeStyle = color;
    context.lineWidth = 1;
    context.beginPath();
    for (let x = -bottom; x < this.width; x += 6) {
      context.moveTo(x, bottom);
      context.lineTo(x + bottom, 0);
    }
    context.stroke();
    context.restore();
  }

  /**
   * The highest and the middle value, because the page has no room for an axis beside the plot. The labels are
   * elements: on the canvas they would fade with everything outside the time window.
   */
  private showScale(
    context: CanvasRenderingContext2D,
    top: number,
    color: string,
    y: (value: number) => number,
  ): void {
    this.elements.scale.forEach((label, i) => {
      const value = top / (i + 1);
      const at = Math.round(y(value));
      label.hidden = i > 0 && (this.height < 60 || top < 2);
      label.textContent = value % 1 ? value.toFixed(1) : count(value);
      label.style.transform = `translateY(${at}px)`;
      if (label.hidden) return;
      context.fillStyle = color;
      context.fillRect(0, at, this.width, 1);
    });
  }
}
