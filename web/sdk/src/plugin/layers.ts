import type { Layer, PickingInfo } from '@deck.gl/core';
import { LineLayer, PathLayer, ScatterplotLayer, SolidPolygonLayer, TextLayer } from '@deck.gl/layers';
import type { Box } from '../state.ts';
import { packedColor, paletteColor } from '../style/color.ts';
import type { FlightTable, ResolvedStyle, Rgb } from '../types.ts';
import { valueWithUnit } from './format.ts';
import { centreAt, HexagonIndex, hexagonBox, rasterCentres } from './hexagonGrid.ts';
import { HexagonLayer } from './hexagonLayer.ts';
import { chooseLabels } from './labels.ts';
import { PolygonIndex } from './polygonIndex.ts';
import { colorBytes, layerLegend, rowColors } from './resultColors.ts';
import type { ArrowResultTable } from './resultTable.ts';
import type { ColorSpec, LayerLegend, LayerSpec, ResultHover } from './types.ts';

type SpecOf<K extends LayerSpec['kind']> = Extract<LayerSpec, { kind: K }>;

/** What decides how a layer looks at one moment. As long as nothing in it changes, the same layer objects are used. */
export interface LayerView {
  style: ResolvedStyle;
  opacity: number;
  visible: boolean;
  beforeId: string | undefined;
  /** Row under the pointer, or the one that was chosen in the table. */
  highlighted: number | null;
  zoom: number;
}

/** Areas lie below the tracks, places and lines above them. `tint` gives colours to the tracks themselves. */
export type LayerPlace = 'below' | 'above' | 'tint';

/** Without `opacity` in the specification. */
const OPACITY: Record<LayerSpec['kind'], number> = {
  hexagons: 0.75,
  polygons: 0.4,
  points: 0.85,
  lines: 0.85,
  flights: 1,
  custom: 1,
};

export const defaultOpacity = (spec: LayerSpec): number => spec.opacity ?? OPACITY[spec.kind];

/** deck.gl draws an opacity stronger than it is asked for. This takes it back, so that the slider means what it says. */
const plainOpacity = (opacity: number): number => opacity ** 2.2;

/** Letters for a size of about 12 pixels: drawn from much larger ones they would have holes. */
const LABEL_FONT = { sdf: true, fontSize: 32, buffer: 10, radius: 10, smoothing: 0.2 };

const colorAttribute = (colors: Uint32Array) => ({ value: colorBytes(colors), size: 4, normalized: true });

const rgb = (hex: string): Rgb => {
  const color = packedColor(hex);
  return [color >> 16, (color >> 8) & 255, color & 255];
};

/** Around flat lists of longitude and latitude; null if a number is missing. */
function boxOf(lists: ArrayLike<number>[]): Box | null {
  const box: Box = [Infinity, Infinity, -Infinity, -Infinity];
  for (const list of lists)
    for (let i = 0; i < list.length; i++) {
      const side = i % 2;
      box[side] = Math.min(box[side]!, list[i]!);
      box[side + 2] = Math.max(box[side + 2]!, list[i]!);
    }
  return box.every(Number.isFinite) ? box : null;
}

/** One layer of a result: turns its table into buffers, once, and into layers of deck.gl whenever its look changes. */
export abstract class ResultLayerView<Spec extends LayerSpec = LayerSpec> {
  abstract readonly place: LayerPlace;
  readonly analysis: string;
  /** Unique on the map. Every layer of deck.gl in it has an id that starts with this one. */
  readonly id: string;
  readonly spec: Spec;
  readonly table: ArrowResultTable;
  private built: { view: LayerView; layers: Layer[] } | null = null;
  private legends: { style: ResolvedStyle; legend: LayerLegend | null } | null = null;

  constructor(analysis: string, spec: Spec, table: ArrowResultTable) {
    this.analysis = analysis;
    this.id = `result:${analysis}:${spec.id}`;
    this.spec = spec;
    this.table = table;
  }

  protected abstract draw(view: LayerView): Layer[];

  /** The colour of the layer, for the legend. */
  protected abstract get color(): ColorSpec | null;

  /** The column that gives the area of the circles, for the legend. */
  protected get sizeBy(): string | null {
    return null;
  }

  /** Whether another zoom needs other layers. */
  protected zoomStep(_zoom: number): number {
    return 0;
  }

  layers(view: LayerView): Layer[] {
    const wanted = { ...view, zoom: this.zoomStep(view.zoom) };
    const old = this.built?.view;
    const isSame =
      old && (Object.keys(wanted) as (keyof LayerView)[]).every((key) => old[key] === wanted[key]);
    if (!isSame) this.built = { view: wanted, layers: this.draw(wanted) };
    return this.built!.layers;
  }

  /** The next call of `layers` makes new ones: the map was made anew and has thrown the old ones away. */
  forget(): void {
    this.built = null;
  }

  legend(style: ResolvedStyle): LayerLegend | null {
    if (this.legends?.style !== style) {
      const { color, table, spec, sizeBy } = this;
      this.legends = { style, legend: color && layerLegend(style, color, table, spec.title, sizeBy) };
    }
    return this.legends!.legend;
  }

  /** The row at a place on the ground, for areas; the graphics card finds the rows of other layers. */
  rowAt(_longitude: number, _latitude: number): number | null {
    return null;
  }

  /** Whether each row is something at a place on the map. */
  get hasPlaces(): boolean {
    return this.place !== 'tint' && this.spec.kind !== 'custom';
  }

  /** Where a row is, or null if it has no position. */
  placeOf(_row: number): Box | null {
    return null;
  }

  tooltip(row: number): ResultHover['rows'] {
    return this.spec.tooltip.flatMap((name) => {
      const column = this.table.info.columns.find((entry) => entry.name === name);
      return column ? [{ label: column.title, text: valueWithUnit(this.table.get(name, row), column) }] : [];
    });
  }
}

/** Makes something from a style once, and again only for another style. */
class PerStyle<T> {
  private style: ResolvedStyle | null = null;
  private value: T | undefined;

  constructor(private readonly make: (style: ResolvedStyle) => T) {}

  of(style: ResolvedStyle): T {
    if (style !== this.style) {
      this.value = this.make(style);
      this.style = style;
    }
    return this.value!;
  }
}

class Hexagons extends ResultLayerView<SpecOf<'hexagons'>> {
  readonly place = 'below';
  private readonly centres = rasterCentres(this.table.numbers(this.spec.cell), this.spec.level);
  private readonly colors = new PerStyle((style) => colorBytes(rowColors(style, this.spec.fill, this.table)));
  private index: HexagonIndex | null = null;

  protected get color(): ColorSpec {
    return this.spec.fill;
  }

  protected draw({ style, highlighted, ...common }: LayerView): Layer[] {
    const { centres } = this;
    return [
      new HexagonLayer({
        ...common,
        id: this.id,
        centres,
        level: this.spec.level,
        colors: this.colors.of(style),
        highlighted: highlighted === null ? null : [centres[2 * highlighted]!, centres[2 * highlighted + 1]!],
        highlightColors: [rgb(String(style.page.text)), rgb(String(style.page.background))],
      }),
    ];
  }

  override rowAt(longitude: number, latitude: number): number | null {
    this.index ??= new HexagonIndex(this.centres, this.spec.level);
    return this.index.rowAt(...centreAt(longitude, latitude, this.spec.level));
  }

  override placeOf(row: number): Box | null {
    const { cell, level } = this.spec;
    const isCell = this.table.get(cell, row) !== null;
    return isCell ? hexagonBox(this.centres[2 * row]!, this.centres[2 * row + 1]!, level) : null;
  }
}

class Points extends ResultLayerView<SpecOf<'points'>> {
  readonly place = 'above';
  private readonly positions = this.table.positions(this.spec.longitude, this.spec.latitude);
  private readonly radii = this.spec.radius instanceof Object ? this.radiiOf(this.spec.radius) : null;
  private readonly data = new PerStyle((style) => ({
    length: this.table.numRows,
    attributes: {
      getPosition: { value: this.positions, size: 2 },
      getFillColor: colorAttribute(rowColors(style, this.spec.fill, this.table)),
      ...(this.radii && { getRadius: { value: this.radii, size: 1 } }),
    },
  }));

  protected get color(): ColorSpec {
    return this.spec.fill;
  }

  protected override get sizeBy(): string | null {
    const { radius } = this.spec;
    return radius instanceof Object ? radius.by : null;
  }

  override placeOf(row: number): Box | null {
    return boxOf([this.positions.subarray(2 * row, 2 * row + 2)]);
  }

  /** The area of a circle grows with the value, as the eye compares areas and not widths. */
  private radiiOf({
    by,
    max,
    range: [smallest, largest],
  }: {
    by: string;
    max: number;
    range: [number, number];
  }) {
    return Float32Array.from(this.table.numbers(by), (value) =>
      value > 0 && max > 0 ? Math.max(smallest, largest * Math.sqrt(Math.min(1, value / max))) : smallest,
    );
  }

  protected override zoomStep(zoom: number): number {
    return this.spec.label === null ? 0 : Math.floor(zoom * 2) / 2;
  }

  protected draw({ style, opacity, visible, highlighted, zoom, ...common }: LayerView): Layer[] {
    const { spec, radii } = this;
    const paper = rgb(String(style.basemap.label_halo));
    const circles = new ScatterplotLayer({
      ...common,
      id: this.id,
      visible,
      opacity: plainOpacity(opacity),
      data: this.data.of(style),
      ...(!radii && { getRadius: spec.radius as number }),
      radiusUnits: 'pixels',
      stroked: true,
      getLineColor: [...paper, 255],
      getLineWidth: 1,
      lineWidthUnits: 'pixels',
      billboard: true,
      pickable: true,
      highlightedObjectIndex: highlighted ?? -1,
      highlightColor: [...rgb(String(style.page.text)), 160],
      parameters: { depthCompare: 'always', depthWriteEnabled: false },
    });
    if (spec.label === null) return [circles];
    const rows = chooseLabels(this.positions, radii, (row) => this.labelOf(row), zoom);
    const labels = new TextLayer<number>({
      ...common,
      id: `${this.id}-labels`,
      visible,
      data: rows,
      getPosition: (row) => [this.positions[2 * row]!, this.positions[2 * row + 1]!],
      getText: (row) => this.labelOf(row),
      getPixelOffset: (row) => [0, -(radii ? radii[row]! : (spec.radius as number)) - 3],
      getAlignmentBaseline: 'bottom',
      getSize: Number(style.basemap.label_size),
      getColor: rgb(String(style.page.text)),
      fontFamily: String(style.page.font),
      fontWeight: 600,
      characterSet: 'auto',
      fontSettings: LABEL_FONT,
      outlineWidth: LABEL_FONT.radius * 0.7,
      outlineColor: paper,
      parameters: { depthCompare: 'always', depthWriteEnabled: false },
    });
    return [circles, labels];
  }

  private labelOf(row: number): string {
    const value = this.table.get(this.spec.label!, row);
    return value === null ? '' : String(value);
  }
}

class Lines extends ResultLayerView<SpecOf<'lines'>> {
  readonly place = 'above';
  private readonly starts = this.table.positions(...this.spec.start);
  private readonly ends = this.table.positions(...this.spec.end);

  override placeOf(row: number): Box | null {
    return boxOf([this.starts, this.ends].map((side) => side.subarray(2 * row, 2 * row + 2)));
  }

  private readonly data = new PerStyle((style) => ({
    length: this.table.numRows,
    attributes: {
      getSourcePosition: { value: this.starts, size: 2 },
      getTargetPosition: { value: this.ends, size: 2 },
      getColor: colorAttribute(rowColors(style, this.spec.color, this.table)),
    },
  }));

  protected get color(): ColorSpec {
    return this.spec.color;
  }

  protected draw({ style, opacity, highlighted, visible, beforeId }: LayerView): Layer[] {
    return [
      new LineLayer({
        ...({ beforeId } as object),
        id: this.id,
        visible,
        opacity: plainOpacity(opacity),
        data: this.data.of(style),
        getWidth: this.spec.width,
        widthUnits: 'pixels',
        antialiasing: true,
        // The short way round the earth, as for the tracks.
        wrapLongitude: true,
        pickable: true,
        highlightedObjectIndex: highlighted ?? -1,
        highlightColor: [...rgb(String(style.page.text)), 255],
        parameters: { depthCompare: 'always', depthWriteEnabled: false },
      }),
    ];
  }
}

class Polygons extends ResultLayerView<SpecOf<'polygons'>> {
  readonly place = 'below';
  private readonly rings = Array.from({ length: this.table.numRows }, (_, row) =>
    this.table.ring(this.spec.ring, row),
  );
  private readonly colors = new PerStyle((style) => colorBytes(rowColors(style, this.spec.fill, this.table)));
  private index: PolygonIndex | null = null;

  protected get color(): ColorSpec {
    return this.spec.fill;
  }

  protected draw({ style, opacity, visible, highlighted, beforeId }: LayerView): Layer[] {
    const { spec, rings } = this;
    const colors = this.colors.of(style);
    const common = {
      ...({ beforeId } as object),
      visible,
      data: rings,
      parameters: { depthCompare: 'always', depthWriteEnabled: false },
    } as const;
    const area = new SolidPolygonLayer<number[]>({
      ...common,
      id: this.id,
      opacity: plainOpacity(opacity),
      getPolygon: (ring) => ring,
      positionFormat: 'XY',
      getFillColor: (_, { index }) =>
        colors.subarray(4 * index, 4 * index + 4) as unknown as [number, number, number],
      updateTriggers: { getFillColor: colors },
    });
    if (spec.line === null && highlighted === null) return [area];
    const line = spec.line === null ? null : rgb(paletteColor(style, spec.line));
    const edge = new PathLayer<number[]>({
      ...common,
      id: `${this.id}-edge`,
      data: line ? rings : [rings[highlighted!]!],
      getPath: (ring) => [...ring, ...ring.slice(0, 2)] as never,
      positionFormat: 'XY',
      getColor: line ?? rgb(String(style.page.text)),
      getWidth: line ? 1.5 : 2.5,
      widthUnits: 'pixels',
    });
    return [area, edge];
  }

  override rowAt(longitude: number, latitude: number): number | null {
    this.index ??= new PolygonIndex(this.rings);
    return this.index.rowAt(longitude, latitude);
  }

  override placeOf(row: number): Box | null {
    return boxOf([this.rings[row]!]);
  }
}

/** Colours for the tracks, in the texture that they have anyway. */
export class FlightTint extends ResultLayerView<SpecOf<'flights'>> {
  readonly place = 'tint';
  private readonly colors = new PerStyle((style) => rowColors(style, this.spec.color, this.table));
  private known: { style: ResolvedStyle; flights: FlightTable; colors: Int32Array } | null = null;

  protected get color(): ColorSpec {
    return this.spec.color;
  }

  protected draw(): Layer[] {
    return [];
  }

  /** 0xrrggbb by flight index, -1 for flights that are not in the table. */
  flightColors(style: ResolvedStyle, flights: FlightTable): Int32Array {
    if (this.known?.style !== style || this.known.flights !== flights) {
      const colors = new Int32Array(flights.length).fill(-1);
      const ids = this.table.numbers(this.spec.flight);
      const byRow = this.colors.of(style);
      for (let row = 0; row < ids.length; row++) {
        const index = flights.indexOf(ids[row]!);
        if (index >= 0) colors[index] = byRow[row]!;
      }
      this.known = { style, flights, colors };
    }
    return this.known!.colors;
  }
}

export type CustomView = ResultLayerView<SpecOf<'custom'>>;

/** The part of the plugins that draws layers of kind `custom`. */
export interface CustomDrawer {
  /** Nothing until the module of the plugin is there, and after a mistake in it. */
  draw(layer: CustomView, view: LayerView): Layer[];
  /** Any layer of a result goes for good. */
  end(layer: ResultLayerView): void;
}

class Custom extends ResultLayerView<SpecOf<'custom'>> {
  readonly place = 'above';
  protected readonly color = null;
  private readonly drawer: CustomDrawer;

  constructor(analysis: string, spec: SpecOf<'custom'>, table: ArrowResultTable, drawer: CustomDrawer) {
    super(analysis, spec, table);
    this.drawer = drawer;
  }

  /** The plugin does not learn about the row under the pointer, or it would have to draw anew for each. */
  override layers(view: LayerView): Layer[] {
    return super.layers({ ...view, highlighted: null });
  }

  protected draw(view: LayerView): Layer[] {
    return this.drawer.draw(this, view);
  }
}

export function resultLayer(
  analysis: string,
  spec: LayerSpec,
  table: ArrowResultTable,
  custom: CustomDrawer,
): ResultLayerView {
  switch (spec.kind) {
    case 'hexagons':
      return new Hexagons(analysis, spec, table);
    case 'points':
      return new Points(analysis, spec, table);
    case 'lines':
      return new Lines(analysis, spec, table);
    case 'polygons':
      return new Polygons(analysis, spec, table);
    case 'flights':
      return new FlightTint(analysis, spec, table);
    case 'custom':
      return new Custom(analysis, spec, table, custom);
  }
}

/** The row that a layer of deck.gl found, or null. */
export const pickedRow = ({ index }: PickingInfo, table: ArrowResultTable): number | null =>
  index >= 0 && index < table.numRows ? index : null;
