import type { DeckProps, Layer, LayersList, PickingInfo } from '@deck.gl/core';
import { MapLibreOverlay } from '@deck.gl/maplibre';
import * as maplibregl from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';
import { type AreaColors, AreaTool } from './areaTool.ts';
import { basemapStyle } from './basemap.ts';
import { pinchAsWheel } from './pinch.ts';
import { PixelRatio } from './pixelRatio.ts';
import { boxAround, cameraAround, type Insets, type Place } from './fit.ts';
import { type Box, cameraFor, isInSight } from './state.ts';
import type { Camera, ResolvedStyle } from './types.ts';

maplibregl.setWorkerUrl(workerUrl);

export interface StageOptions {
  container: HTMLElement;
  style: ResolvedStyle;
  /** Address of the server that brings the bundled map; empty for the server of the page. */
  server: string;
  /** Address of another MapLibre style, or null for the bundled map. */
  foreignStyle: string | null;
  camera: Camera;
  /** The camera moved, by whatever cause. */
  onCamera(camera: Camera): void;
  onPointer(x: number, y: number): void;
  onPointerLeave(): void;
  onClick(x: number, y: number, addToSelection: boolean): void;
  /** Not when the right button turned the map. */
  onRightClick(x: number, y: number): void;
  /** The map can take layers now. */
  onReady(): void;
  /** The other map could not be loaded, and the bundled one has taken its place. */
  onFallback(): void;
  onTooFewCorners(corners: number): void;
  onContextLost(): void;
  /** `detail` is for those who look for the cause. */
  onError(message: string, detail: string): void;
  /** Error of one layer. True if somebody has dealt with it. */
  onLayerError(error: Error, layer: Layer): boolean;
}

const MAX_PITCH = 75;
const CAMERA_MS = 700;
/** A box with less pixels than `smallest` is too small to be seen. The map then goes so many zoom levels less near than it could. */
export interface Nearness {
  smallest: number;
  farther: number;
}
const USUAL: Nearness = { smallest: 10, farther: 3 };
/** A background map that has not even answered after this time does not come any more. */
const MAP_TIMEOUT_MS = 15_000;
/** Pixels of the picture per pixel of the screen, and the longest side that graphics cards are sure to manage. */
const PICTURE_SCALE = 2;
const LARGEST_CANVAS = 8192;

const areaColors = ({ page, basemap }: ResolvedStyle): AreaColors => ({
  line: String(page.text),
  casing: String(basemap.label_halo),
});

/** The map element: background map, camera and the place of the deck.gl layers in it. */
export class Stage {
  private readonly area: AreaTool;
  private readonly map: maplibregl.Map;
  private readonly overlay: MapLibreOverlay;
  private device: Parameters<NonNullable<DeckProps['onDeviceInitialized']>>[0] | null = null;
  private readonly pixelRatio: PixelRatio;
  private readonly options: StageOptions;
  /** The user chose another background map, and it is there or still expected. */
  private foreign: boolean;
  private readonly server: string;
  private readonly source = new maplibregl.AttributionControl({ compact: true });
  private waiting: ReturnType<typeof setTimeout> | undefined;
  private style: ResolvedStyle;
  private cursor = '';
  /** The area of the filter. */
  private shownArea: [number, number][] | null = null;
  private ready = false;

  constructor(options: StageOptions) {
    const { container, style, server, foreignStyle, camera } = options;
    this.options = options;
    this.style = style;
    this.foreign = foreignStyle !== null;
    // MapLibre wants complete addresses for fonts.
    this.server = server || location.origin;
    this.map = new maplibregl.Map({
      container,
      style: foreignStyle ?? basemapStyle(style, this.server),
      center: [camera.longitude, camera.latitude],
      zoom: camera.zoom,
      pitch: camera.pitch,
      bearing: camera.bearing,
      maxPitch: MAX_PITCH,
      pixelRatio: PixelRatio.finest(),
      // Without this, each label that appears would keep the map drawing for a while.
      fadeDuration: 0,
      attributionControl: false,
      maxCanvasSize: [LARGEST_CANVAS, LARGEST_CANVAS],
      canvasContextAttributes: { antialias: false, powerPreference: 'high-performance' },
    });
    const { map } = this;
    // The bundled map is in the public domain. Others have to be named, in the corner that the page leaves free.
    if (this.foreign) {
      map.addControl(this.source, 'top-left');
      this.waiting = setTimeout(() => this.fallBack('It did not answer in time'), MAP_TIMEOUT_MS);
    }
    this.area = new AreaTool(map, areaColors(style), options.onTooFewCorners);
    this.overlay = new MapLibreOverlay({
      interleaved: true,
      layers: [],
      // deck.gl would look for the flight under the pointer on every move and mouse button. `pick` decides that.
      _pickable: false,
      getCursor: () => this.cursor,
      // The graphics context belongs to the map. With this said, `destroy` below may end the device.
      // A shader of a plugin that does not compile is one of its problems; luma.gl would cover the page with a report.
      deviceProps: { ownsHandle: false, debugShaders: 'never' },
      onDeviceInitialized: (device) => {
        this.device = device;
      },
      onError: (error, layer) => {
        if (layer && options.onLayerError(error, layer)) return;
        options.onError('The tracks could not be drawn', error.message);
      },
    });
    this.pixelRatio = new PixelRatio(map);
    pinchAsWheel(map.getCanvasContainer());

    map.on('move', () => options.onCamera(this.camera));
    map.on('mousemove', ({ point }) => options.onPointer(point.x, point.y));
    map.on('mouseout', () => options.onPointerLeave());
    map.on('movestart', () => options.onPointerLeave());
    map.on('click', ({ point, originalEvent }) => {
      if (this.area.isDrawing) return;
      const add = originalEvent.shiftKey || originalEvent.ctrlKey || originalEvent.metaKey;
      options.onClick(point.x, point.y, add);
    });
    map.on('contextmenu', ({ point }) => {
      if (!this.area.isDrawing) options.onRightClick(point.x, point.y);
    });
    map.on('webglcontextlost', () => options.onContextLost());
    map.on('error', ({ error }) => {
      // Before it is ready, an error means that the whole description of the map is missing or wrong.
      if (this.foreign && !this.ready) this.fallBack(error.message);
      else options.onError('A part of the background map is missing', error.message);
    });
    map.once('style.load', () => {
      clearTimeout(this.waiting);
      map.addControl(this.overlay);
      this.ready = true;
      this.applyStyle(this.style);
      this.area.show(this.shownArea);
      options.onReady();
    });
  }

  /** Without a background map there would be no tracks either. */
  private fallBack(reason: string): void {
    clearTimeout(this.waiting);
    this.foreign = false;
    this.map.removeControl(this.source);
    this.map.setStyle(basemapStyle(this.style, this.server), { diff: false });
    this.options.onError('The background map could not be loaded. The bundled one is shown instead', reason);
    this.options.onFallback();
  }

  /** What the other background map says about its source, null for the bundled one. */
  get foreignMap(): string | null {
    if (!this.foreign) return null;
    return this.map.getContainer().querySelector('.maplibregl-ctrl-attrib-inner')?.textContent ?? '';
  }

  get camera(): Camera {
    const { lng, lat } = this.map.getCenter().wrap();
    return {
      longitude: lng,
      latitude: lat,
      zoom: this.map.getZoom(),
      pitch: this.map.getPitch(),
      bearing: this.map.getBearing(),
    };
  }

  get isMoving(): boolean {
    return this.map.isMoving();
  }

  get size(): [width: number, height: number] {
    const { clientWidth, clientHeight } = this.map.getContainer();
    return [clientWidth, clientHeight];
  }

  /** Name of the map layer that the tracks go below: the first one with labels. */
  get labelLayer(): string | undefined {
    if (!this.foreign) return 'labels';
    return this.ready ? this.map.getStyle().layers.find((layer) => layer.type === 'symbol')?.id : undefined;
  }

  setLayers(layers: LayersList): void {
    if (this.ready) this.overlay.setProps({ layers });
  }

  /** Changes only the colours, so nothing is loaded again and the tracks stay. */
  applyStyle(style: ResolvedStyle): void {
    this.style = style;
    if (!this.ready) return;
    this.area.setColors(areaColors(style));
    if (this.foreign) return;
    const { map } = this;
    for (const layer of basemapStyle(style, this.server).layers) {
      for (const [name, value] of Object.entries(layer.paint ?? {}))
        map.setPaintProperty(layer.id, name as 'line-color', value);
      if (layer.type === 'symbol') map.setLayoutProperty(layer.id, 'text-size', layer.layout?.['text-size']);
    }
  }

  jumpTo(camera: Camera): void {
    this.map.jumpTo({ center: [camera.longitude, camera.latitude], ...camera });
  }

  easeTo(camera: Partial<Camera>, duration = CAMERA_MS): void {
    const { longitude, latitude, ...rest } = camera;
    const center = longitude !== undefined &&
      latitude !== undefined && { center: { lng: longitude, lat: latitude } };
    this.map.easeTo({ ...rest, ...center, duration });
  }

  /** Shows a box in the middle of what is not covered. With `places`, these are seen, and there is room for their names. */
  flyTo(box: Box, insets: Insets, places: readonly Place[] = []): void {
    const { pitch, bearing } = this.camera;
    const [width, height] = this.size;
    const { top, right, bottom, left } = insets;
    if (places.length > 0) {
      const to = cameraAround(box, places, { pitch, bearing }, [width, height], insets);
      this.map.flyTo({ ...to, center: [to.longitude, to.latitude], maxDuration: 2000 });
      return;
    }
    const { longitude, latitude, zoom } = cameraFor(box, width - left - right, height - top - bottom);
    // Not `padding`: the map would keep that, and the camera in the state would no longer be the middle of the map.
    const offset: [number, number] = [(left - right) / 2, (top - bottom) / 2];
    this.map.flyTo({ center: [longitude, latitude], zoom, pitch, bearing, offset, maxDuration: 2000 });
  }

  /** Whether something of the box is on the map, and not too small to be found. */
  shows(box: Box): boolean {
    const [[west, south], [east, north]] = this.map.getBounds().toArray();
    return isInSight(box, [west, south, east, north], this.map.getZoom());
  }

  /** Moves the map only if the middle of the box cannot be seen, or if the box is too small or too large for the picture. */
  reveal(box: Box, insets: Insets, { smallest, farther } = USUAL): void {
    const [west, south, east, north] = box;
    const [width, height] = this.size;
    const { top, right, bottom, left } = insets;
    const { longitude, latitude, zoom: whole } = cameraFor(box, width - left - right, height - top - bottom);
    // The nearest copy of the world.
    const turns = Math.round((this.map.getCenter().lng - longitude) / 360);
    const { x, y } = this.map.project([longitude + 360 * turns, latitude]);
    const [from, to] = [this.map.project([west, south]), this.map.project([east, north])];
    const extent = Math.max(Math.abs(from.x - to.x), Math.abs(from.y - to.y));
    // A place without an extent has the same size on the screen at each zoom.
    const isTiny = extent > 0 && extent < smallest;
    const isLarge = extent > Math.max(width, height);
    const isSeen = x > left && x < width - right && y > top && y < height - bottom;
    if (isSeen && !isTiny && !isLarge) return;
    this.map.easeTo({
      center: [longitude, latitude],
      // A small box with its surroundings, so that one still knows where it is.
      ...(isTiny && { zoom: Math.max(this.camera.zoom, whole - farther) }),
      ...(isLarge && { zoom: whole }),
      offset: [(left - right) / 2, (top - bottom) / 2],
      duration: CAMERA_MS,
    });
  }

  /** In 2D the mouse cannot tilt or turn the map. */
  allowTilt(allowed: boolean): void {
    const { dragRotate, touchPitch, touchZoomRotate, keyboard } = this.map;
    if (allowed) {
      dragRotate.enable();
      touchPitch.enable();
      touchZoomRotate.enableRotation();
      keyboard.enableRotation();
    } else {
      dragRotate.disable();
      touchPitch.disable();
      touchZoomRotate.disableRotation();
      keyboard.disableRotation();
    }
  }

  setCursor(cursor: string): void {
    this.cursor = cursor;
  }

  /** What the layers have at a point of the map, or null. Draws them once more, so it takes about one frame. */
  pick(x: number, y: number): PickingInfo | null {
    if (!this.ready || this.area.isDrawing) return null;
    this.overlay.setProps({ _pickable: true });
    try {
      const found = this.overlay.pickObject({ x, y, radius: 5 });
      return found && found.index >= 0 ? found : null;
    } finally {
      this.overlay.setProps({ _pickable: false });
    }
  }

  /** The place on the ground at a point of the map; null while the user draws an area. */
  placeAt(x: number, y: number): [longitude: number, latitude: number] | null {
    if (this.area.isDrawing) return null;
    const { lng, lat } = this.map.unproject([x, y]).wrap();
    return [lng, lat];
  }

  /** The ground in a rectangle of the map, given as left, top, right and bottom in pixels. */
  boxOf([left, top, right, bottom]: readonly [number, number, number, number]): Box | null {
    if (this.area.isDrawing) return null;
    // Seen from the side, the ground goes on to the horizon. What is three times as far away as the middle is too small to
    // be meant.
    const pitch = (this.map.getPitch() * Math.PI) / 180;
    const half = this.map.getContainer().clientHeight / 2;
    const away = half / Math.tan((this.map.getVerticalFieldOfView() * Math.PI) / 360);
    const farthest = Math.max(top, half - away * Math.tan(Math.acos(Math.cos(pitch) / 3) - pitch));
    const corners = [
      [left, farthest],
      [right, farthest],
      [left, bottom],
      [right, bottom],
    ] as const;
    return boxAround(
      corners.map(([x, y]) => {
        const { lng, lat } = this.map.unproject([x, y]);
        return [lng, lat] as const;
      }),
    );
  }

  showArea(polygon: [number, number][] | null): void {
    this.shownArea = polygon;
    if (this.ready) this.area.show(polygon);
  }

  /** Resolves with the corners that the user sets, or null after a cancel. */
  async drawArea(): Promise<[number, number][] | null> {
    if (!this.ready) return null;
    this.cursor = 'crosshair';
    const corners = await this.area.draw();
    if (!this.area.isDrawing) this.cursor = '';
    return corners;
  }

  cancelDrawing(): void {
    this.area.cancel();
  }

  /** The picture that is on the map now, without the panels of the page. */
  async screenshot(): Promise<Blob> {
    this.pixelRatio.enlarge(PICTURE_SCALE);
    try {
      return await new Promise((resolve, reject) => {
        // The browser may clear the canvas after each frame, so the picture is taken right after drawing one.
        this.map.once('render', () => {
          this.map.getCanvas().toBlob((blob) => {
            if (blob) resolve(blob);
            else reject(new Error('The browser could not make a picture of the map'));
          }, 'image/png');
        });
        this.map.triggerRepaint();
      });
    } finally {
      this.pixelRatio.restore();
    }
  }

  destroy(): void {
    clearTimeout(this.waiting);
    this.area.cancel();
    this.pixelRatio.destroy();
    // Also removes the overlay with its layers and gives the graphics context back.
    this.map.remove();
    // The overlay leaves this to others, and the device would go on listening to the window.
    this.device?.destroy();
  }
}
