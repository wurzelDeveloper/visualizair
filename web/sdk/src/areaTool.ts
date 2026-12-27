import type { FilterSpecification, GeoJSONSource, Map as MapLibreMap, MapMouseEvent } from 'maplibre-gl';

type Corner = [longitude: number, latitude: number];

const SOURCE = 'vz-area';
const FILL = 'vz-area-fill';
const CASING = 'vz-area-casing';
const LINE = 'vz-area-line';
const CORNERS = 'vz-area-corners';
/** A click this near to the first corner closes the area. */
const CLOSE_PIXELS = 12;
/** The server searches no area with more. */
const MOST_CORNERS = 200;

/** Colour of the area, and of the edge that sets it off from the tracks below. */
export interface AreaColors {
  line: string;
  casing: string;
}

/** Shows the area of the filter on the map and lets the user draw a new one. */
export class AreaTool {
  private readonly map: MapLibreMap;
  private readonly onTooFew: (corners: number) => void;
  private colors: AreaColors;
  private shown: Corner[] | null = null;
  private drawing: { corners: Corner[]; pointer: Corner | null; end(result: Corner[] | null): void } | null =
    null;

  constructor(map: MapLibreMap, colors: AreaColors, onTooFew: (corners: number) => void) {
    this.map = map;
    this.onTooFew = onTooFew;
    this.colors = colors;
  }

  get isDrawing(): boolean {
    return this.drawing !== null;
  }

  /** The area of the filter, or null. */
  show(polygon: Corner[] | null): void {
    this.shown = polygon;
    this.update();
  }

  setColors(colors: AreaColors): void {
    this.colors = colors;
    if (!this.map.getSource(SOURCE)) return;
    this.map.setPaintProperty(FILL, 'fill-color', colors.line);
    this.map.setPaintProperty(CASING, 'line-color', colors.casing);
    this.map.setPaintProperty(LINE, 'line-color', colors.line);
    this.map.setPaintProperty(CORNERS, 'circle-color', colors.line);
    this.map.setPaintProperty(CORNERS, 'circle-stroke-color', colors.casing);
  }

  /**
   * Each click sets a corner; a double click, Enter or a click on the first corner ends, Backspace takes the last
   * corner back, Escape cancels. The map can still be moved and zoomed.
   */
  draw(): Promise<Corner[] | null> {
    this.cancel();
    return new Promise((resolve) => {
      const { map } = this;
      const zoomedByDoubleClick = map.doubleClickZoom.isEnabled();
      map.doubleClickZoom.disable();
      map.on('click', this.onClick);
      map.on('dblclick', this.onDoubleClick);
      map.on('mousemove', this.onMove);
      window.addEventListener('keydown', this.onKey, true);
      this.drawing = {
        corners: [],
        pointer: null,
        end: (result) => {
          map.off('click', this.onClick);
          map.off('dblclick', this.onDoubleClick);
          map.off('mousemove', this.onMove);
          window.removeEventListener('keydown', this.onKey, true);
          if (zoomedByDoubleClick) map.doubleClickZoom.enable();
          this.drawing = null;
          this.update();
          resolve(result);
        },
      };
      this.update();
    });
  }

  cancel(): void {
    this.drawing?.end(null);
  }

  private finish(): void {
    const { corners, end } = this.drawing!;
    if (corners.length >= 3) end(corners);
    // There is no area yet, and drawing goes on.
    else this.onTooFew(corners.length);
  }

  private readonly onClick = (event: MapMouseEvent): void => {
    const { corners } = this.drawing!;
    const near = (corner: Corner | undefined): boolean =>
      corner !== undefined && this.map.project(corner).dist(event.point) <= CLOSE_PIXELS;
    if (corners.length >= 3 && near(corners[0])) {
      this.finish();
      return;
    }
    // The second click of a double click comes here too and sets no corner of its own.
    if (event.originalEvent.detail > 1 && near(corners.at(-1))) return;
    if (corners.length >= MOST_CORNERS) return;
    corners.push([event.lngLat.lng, event.lngLat.lat]);
    this.update();
  };

  private readonly onDoubleClick = (event: MapMouseEvent): void => {
    event.preventDefault();
    this.finish();
  };

  private readonly onMove = (event: MapMouseEvent): void => {
    this.drawing!.pointer = [event.lngLat.lng, event.lngLat.lat];
    if (this.drawing!.corners.length > 0) this.update();
  };

  private readonly onKey = (event: KeyboardEvent): void => {
    if (event.target instanceof HTMLElement && event.target.closest('input, textarea, select')) return;
    if (event.key === 'Escape') this.cancel();
    else if (event.key === 'Enter') this.finish();
    else if (event.key === 'Backspace') this.drawing!.corners.pop();
    else return;
    event.preventDefault();
    event.stopPropagation();
    this.update();
  };

  private update(): void {
    const { drawing, map } = this;
    const corners = drawing?.corners ?? this.shown ?? [];
    const outline = drawing?.pointer && corners.length > 0 ? [...corners, drawing.pointer] : corners;
    const closed = [...outline, ...outline.slice(0, 1)];
    const features: GeoJSON.Feature[] = [];
    const add = (geometry: GeoJSON.Geometry): void =>
      void features.push({ type: 'Feature', properties: {}, geometry });
    if (outline.length >= 3) add({ type: 'Polygon', coordinates: [closed] });
    if (outline.length >= 2) add({ type: 'LineString', coordinates: drawing ? outline : closed });
    if (drawing) add({ type: 'MultiPoint', coordinates: corners });
    const data: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features };
    const source = map.getSource<GeoJSONSource>(SOURCE);
    if (source) void source.setData(data);
    // Added with the first area, so that a map without one has nothing to do for it.
    else if (features.length > 0) this.addLayers(data);
  }

  private addLayers(data: GeoJSON.FeatureCollection): void {
    const { map } = this;
    const { line, casing } = this.colors;
    const isLine = ['==', ['geometry-type'], 'LineString'] as FilterSpecification;
    map.addSource(SOURCE, { type: 'geojson', data });
    map.addLayer({
      id: FILL,
      type: 'fill',
      source: SOURCE,
      filter: ['==', ['geometry-type'], 'Polygon'],
      paint: { 'fill-color': line, 'fill-opacity': 0.08 },
    });
    map.addLayer({
      id: CASING,
      type: 'line',
      source: SOURCE,
      filter: isLine,
      paint: { 'line-color': casing, 'line-width': 5 },
    });
    map.addLayer({
      id: LINE,
      type: 'line',
      source: SOURCE,
      filter: isLine,
      paint: { 'line-color': line, 'line-width': 2, 'line-dasharray': [3, 2] },
    });
    map.addLayer({
      id: CORNERS,
      type: 'circle',
      source: SOURCE,
      filter: ['==', ['geometry-type'], 'Point'],
      paint: {
        'circle-color': line,
        'circle-radius': 4,
        'circle-stroke-color': casing,
        'circle-stroke-width': 1.5,
      },
    });
  }
}
