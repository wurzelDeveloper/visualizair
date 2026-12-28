import { isAbort } from './api.ts';
import { type Plan, type PlanInput, planLoading } from './plan.ts';
import type { ChunkInfo, Level, LoadProgress, TrackChunk } from './types.ts';

export const DEFAULT_BUDGET = 10_000_000;
const PARALLEL = 6;
/** The plan follows a moving window this often. */
const PLAN_INTERVAL_MS = 200;
const FAILURES_UNTIL_MESSAGE = 3;

export interface LoaderOptions {
  chunks: readonly ChunkInfo[];
  budget: number;
  fetch(key: string, level: Level, signal: AbortSignal): Promise<TrackChunk>;
  /** The chunks for the map, in order of time. A chunk that did not change is the same object as before. */
  onChunks(chunks: TrackChunk[]): void;
  onProgress(progress: LoadProgress): void;
}

interface Request {
  key: string;
  level: Level;
  controller: AbortController;
}

const idOf = (key: string, level: Level): string => `${key} ${level}`;

/** Brings the chunks of the plan to the map. A chunk is replaced only when its successor is there. */
export class Loader {
  private readonly options: LoaderOptions;
  private readonly infos: ReadonlyMap<string, ChunkInfo>;
  private budget: number;
  private view: Pick<PlanInput, 'window' | 'focus' | 'periods'> | null = null;
  private plan: Plan | null = null;
  private plannedAt = -Infinity;
  private planTimer: ReturnType<typeof setTimeout> | undefined;

  private readonly onMap = new Map<string, TrackChunk>();
  /** The 30 s level stays in memory while a finer one is on the map, so that going back needs no request. */
  private readonly coarse = new Map<string, TrackChunk>();
  private readonly running = new Map<string, Request>();
  private readonly failed = new Map<string, { times: number; message: string; waiting: boolean }>();
  private readonly retries = new Set<ReturnType<typeof setTimeout>>();
  private destroyed = false;

  constructor(options: LoaderOptions) {
    this.options = options;
    this.budget = options.budget;
    this.infos = new Map(options.chunks.map((info) => [info.key, info]));
  }

  /** Tells what is looked at. Cheap enough for every frame. */
  update(window: readonly [number, number], focus: number, periods: Float64Array | null = null): void {
    this.view = { window, focus, periods };
    if (this.planTimer !== undefined) return;
    const wait = this.plannedAt + PLAN_INTERVAL_MS - performance.now();
    if (wait <= 0) this.replan();
    else this.planTimer = setTimeout(() => this.replan(), wait);
  }

  setBudget(budget: number): void {
    this.budget = budget;
    if (this.view) this.replan();
  }

  destroy(): void {
    this.destroyed = true;
    clearTimeout(this.planTimer);
    for (const timer of this.retries) clearTimeout(timer);
    for (const { controller } of this.running.values()) controller.abort();
    this.running.clear();
    this.onMap.clear();
    this.coarse.clear();
  }

  private replan(): void {
    clearTimeout(this.planTimer);
    this.planTimer = undefined;
    this.plannedAt = performance.now();
    this.plan = planLoading({
      chunks: this.options.chunks,
      ...this.view!,
      budget: this.budget,
      previous: this.plan,
      loaded: new Map([...this.onMap].map(([key, chunk]) => [key, chunk.level])),
    });
    this.removeUnwanted(this.plan);
    this.work();
  }

  /** What the plan no longer contains goes at once, because it makes room. */
  private removeUnwanted({ levels }: Plan): void {
    for (const key of this.coarse.keys()) if (!levels.has(key)) this.coarse.delete(key);
    let changed = false;
    for (const [key, chunk] of this.onMap) {
      const level = levels.get(key);
      const coarse = this.coarse.get(key);
      if (level === undefined) {
        this.onMap.delete(key);
        changed = true;
      } else if (level === '30s' && coarse && chunk !== coarse) {
        this.onMap.set(key, coarse);
        changed = true;
      }
    }
    for (const [id, { key, level, controller }] of this.running) {
      if (levels.get(key) === level || (level === '30s' && levels.has(key) && !this.onMap.has(key))) continue;
      this.running.delete(id);
      controller.abort();
    }
    if (changed) this.show();
  }

  /** Starts as many downloads as allowed and reports the progress. */
  private work(): void {
    for (const { key, level } of this.missing()) {
      if (this.running.size >= PARALLEL) break;
      const id = idOf(key, level);
      if (!this.running.has(id) && !this.failed.get(id)?.waiting) void this.download(key, level);
    }
    this.report();
  }

  /**
   * What has to be downloaded, the most important first: chunks that take less room than now, the window coarse, the
   * window in detail, the others coarse, the others in detail.
   */
  private missing(): { key: string; level: Level }[] {
    const { levels, inWindow } = this.plan!;
    const smaller: { key: string; level: Level }[] = [];
    const steps: { key: string; level: Level }[][] = [[], [], [], []];
    let room = this.budget - this.reserved();
    let index = 0;
    for (const [key, level] of levels) {
      const first = index++ < inWindow ? 0 : 2;
      const there = this.onMap.get(key)?.level;
      const { points } = this.infos.get(key)!;
      if (there === undefined) {
        steps[first]!.push({ key, level: '30s' });
      } else if (points[there] > points[level]) {
        smaller.push({ key, level });
      } else if (points[there] < points[level]) {
        const extra = points[level] - points[there];
        // Waits until others have become smaller. The plan as a whole fits, so its turn comes.
        if (this.running.has(idOf(key, level)) || extra <= room) {
          steps[first + 1]!.push({ key, level });
          if (!this.running.has(idOf(key, level))) room -= extra;
        }
      }
    }
    return [...smaller, ...steps.flat()];
  }

  /** Points on the map, with every running download as if it had arrived. */
  private reserved(): number {
    const reserved = new Map<string, number>();
    for (const [key, chunk] of this.onMap) reserved.set(key, this.infos.get(key)!.points[chunk.level]);
    for (const { key, level } of this.running.values()) {
      reserved.set(key, Math.max(reserved.get(key) ?? 0, this.infos.get(key)!.points[level]));
    }
    return [...reserved.values()].reduce((sum, points) => sum + points, 0);
  }

  private async download(key: string, level: Level): Promise<void> {
    const id = idOf(key, level);
    const controller = new AbortController();
    const request = { key, level, controller };
    this.running.set(id, request);
    try {
      const chunk = await this.options.fetch(key, level, controller.signal);
      // The plan may have changed while the answer was on its way.
      if (this.running.get(id) !== request) return;
      this.running.delete(id);
      this.failed.delete(id);
      if (level === '30s') this.coarse.set(key, chunk);
      this.onMap.set(key, chunk);
      this.show();
    } catch (error) {
      if (this.running.get(id) !== request) return;
      this.running.delete(id);
      if (isAbort(error)) return;
      this.retryLater(id, error instanceof Error ? error.message : String(error));
    }
    this.work();
  }

  private retryLater(id: string, message: string): void {
    const times = (this.failed.get(id)?.times ?? 0) + 1;
    const failure = { times, message, waiting: true };
    this.failed.set(id, failure);
    const timer = setTimeout(
      () => {
        this.retries.delete(timer);
        failure.waiting = false;
        this.work();
      },
      Math.min(1000 * 2 ** (times - 1), 30_000),
    );
    this.retries.add(timer);
  }

  private show(): void {
    const { chunks, onChunks } = this.options;
    onChunks(chunks.flatMap(({ key }) => this.onMap.get(key) ?? []));
  }

  private report(): void {
    if (this.destroyed) return;
    const { levels, limited } = this.plan!;
    const loaded: Record<Level, number> = { '30s': 0, '5s': 0, raw: 0 };
    let points = 0;
    for (const chunk of this.onMap.values()) {
      loaded[chunk.level] += 1;
      points += chunk.length;
    }
    let done = 0;
    let wanted = 0;
    for (const [key, level] of levels) {
      const { points: size } = this.infos.get(key)!;
      const there = this.onMap.get(key)?.level;
      wanted += size[level];
      if (there) done += Math.min(size[there], size[level]);
    }
    const errors = [...this.failed]
      .filter(([id, { times }]) => times >= FAILURES_UNTIL_MESSAGE && this.isWanted(id))
      .map(([, { message }]) => message);
    this.options.onProgress({
      loaded,
      points,
      fraction: wanted === 0 ? 1 : done / wanted,
      limited,
      error: errors[0] ?? null,
    });
  }

  private isWanted(id: string): boolean {
    const separator = id.lastIndexOf(' ');
    const key = id.slice(0, separator);
    const level = this.plan!.levels.get(key);
    return level !== undefined && this.onMap.get(key)?.level !== level;
  }
}
