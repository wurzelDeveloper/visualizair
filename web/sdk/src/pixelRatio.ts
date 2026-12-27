import type { Map as MapLibreMap } from 'maplibre-gl';

/** More than two device pixels per CSS pixel costs much and shows little. */
const FINEST = 2;
/** Below this, names and thin lines fall apart. */
const COARSEST = 0.5;
/** Mean time between frames in ms that is too slow for a moving map, and the one that leaves room for more pixels. */
const SLOW_MS = 40;
const FAST_MS = 20;
/** So many frames are judged together. Fewer would also catch a graphics card that is only waking up. */
const FRAMES = 20;
/** So long after the last frame the movement is over, and the map is drawn finely again. */
const REST_MS = 300;

/**
 * Keeps the map sharp while it rests, and draws it with fewer pixels while it moves too slowly. That helps where many
 * lines lie on top of each other, such as a whole year around one airport.
 */
export class PixelRatio {
  private readonly map: MapLibreMap;
  /** Share of the finest resolution that the next movement uses. It is remembered, so only the first one is slow. */
  private share = 1;
  /** Beginning of the last frame of this movement, null while the map rests. */
  private lastFrame: number | null = null;
  private times: number[] = [];
  private resting: ReturnType<typeof setTimeout> | undefined;
  private changing: ReturnType<typeof setTimeout> | undefined;

  constructor(map: MapLibreMap) {
    this.map = map;
    map.on('render', this.onRender);
    window.addEventListener('resize', this.restore);
  }

  static finest(): number {
    return Math.min(window.devicePixelRatio, FINEST);
  }

  /** The full resolution at once, for example for a picture. */
  readonly restore = (): void => {
    this.lastFrame = null;
    this.set(PixelRatio.finest());
  };

  /** So many times the pixels of the screen, for a picture, until `restore`. */
  enlarge(scale: number): void {
    this.lastFrame = null;
    this.set(scale * PixelRatio.finest());
  }

  destroy(): void {
    clearTimeout(this.resting);
    clearTimeout(this.changing);
    window.removeEventListener('resize', this.restore);
  }

  private readonly onRender = (): void => {
    // Without a movement the time between two frames says nothing: perhaps there was nothing to draw.
    if (!this.map.isMoving()) return;
    clearTimeout(this.resting);
    this.resting = setTimeout(this.restore, REST_MS);
    const now = performance.now();
    if (this.lastFrame === null) {
      this.times = [];
      this.follow();
    } else {
      this.times.push(now - this.lastFrame);
    }
    this.lastFrame = now;
    if (this.times.length < FRAMES) return;
    const mean = this.times.reduce((sum, time) => sum + time, 0) / FRAMES;
    this.times = [];
    if (mean > SLOW_MS) {
      this.share = Math.max(this.share / 2, COARSEST / PixelRatio.finest());
      this.follow();
    } else if (mean < FAST_MS) {
      // For the next movement. A change back in the middle of this one would be seen.
      this.share = Math.min(this.share * 2, 1);
    }
  };

  /** Not now, in the middle of drawing. */
  private follow(): void {
    clearTimeout(this.changing);
    this.changing = setTimeout(() => this.set(this.share * PixelRatio.finest()));
  }

  private set(ratio: number): void {
    clearTimeout(this.changing);
    if (ratio === this.map.getPixelRatio()) return;
    this.map.setPixelRatio(ratio);
    // A new size clears the canvas. Drawing in the same moment avoids an empty frame.
    this.map.redraw();
  }
}
