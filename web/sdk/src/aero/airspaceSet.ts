import type { Layer } from '@deck.gl/core';
import type { Box } from '../state.ts';
import type { ResolvedStyle } from '../types.ts';
import { AirspaceAreaLayer } from './areaLayer.ts';
import { type Areas, areasOf } from './areas.ts';
import type { AirspaceTable } from './airspaceTable.ts';
import { type Choice, chosenVolumes } from './choice.ts';
import { BANDS, DASHES, type KindLook, kindLook } from './kinds.ts';
import { byImportance, rgb } from './labels.ts';
import { type AirspaceLooks, LOOK_BYTES, WIDTH_STEPS } from './looks.ts';
import { AirspaceOutlineLayer } from './outlineLayer.ts';
import type { AeroScene } from './parts.ts';
import { extentOf, PlaceIndex } from './placeIndex.ts';
import type { Airspace } from './types.ts';
import { type Outlines, outlinesOf, RASTER, toRaster } from './shapes.ts';

/** Where an unlimited airspace ends in the picture: flight level 660, the highest limit that is usual. */
const CEILING = 660 * 30.48;
/** An airspace whose limits are not published is drawn this much fainter. */
const FAINT = 0.6;

/** Extent in degrees of latitude: 30 km are filled as the style says, 110 km not at all. */
const FILLED = [0.27, 1] as const;
/** The upper airspace of a whole country is there, but the border of a country is not what one looks for. */
const STRONG = [2.5, 6] as const;
const WEAKEST = 0.45;

/** Corners nearer to each other than this many pixels are drawn as one. */
const CELL = 0.5;
/** Zoom levels that share outlines, and the level from which on every corner is drawn. */
const LEVELS = 2;
const FINEST = 12;

/** Up to this zoom level the outlines for a picture are right. Seen from the side, what is in front is larger than the zoom says. */
export function outlineLevel({ zoom, altitudeScale }: Pick<AeroScene, 'zoom' | 'altitudeScale'>): number {
  const nearest = altitudeScale > 0 ? zoom + 1 : zoom;
  return Math.min(FINEST, Math.max(0, LEVELS * Math.ceil(nearest / LEVELS)));
}

/** `filter`: only flights through it are shown. */
export type Emphasis = 'filter' | 'selected' | 'highlighted';

export interface Drawn {
  /** Below the tracks. */
  fills: Layer[];
  /** Above them. */
  lines: Layer[];
}

/** An airspace that stands out from the others. */
interface Chosen {
  airspace: number;
  rows: Uint32Array;
  outlines: Outlines;
  areas: Areas | null;
  looks: { style: ResolvedStyle; looks: AirspaceLooks } | null;
}

/** The airspaces of one set on the map. */
export class AirspaceSet {
  readonly table: AirspaceTable;
  readonly index: PlaceIndex;
  /** One flag per volume. */
  passes: Uint8Array;
  private choice: Choice | null = null;
  private readonly id: string;
  private readonly redraw: () => void;
  /** Volumes in the order in which they are drawn. */
  private readonly order: Uint32Array;
  private readonly raster: Int32Array;
  /** Of the shown volumes, by level. Every pass over the lines costs time for each corner, also of those not shown. */
  private outlines: { passes: Uint8Array; levels: Map<number, Outlines> } | null = null;
  private readonly heights: Float32Array;
  private areas: Areas | null = null;
  /** Volumes that `areas` has, or will have when it is ready. */
  private readonly inAreas: Set<number> = new Set();
  /** Ends when the set is not needed any more. */
  private readonly signal: AbortSignal;
  private looks: { style: ResolvedStyle; passes: Uint8Array; looks: AirspaceLooks } | null = null;
  private readonly chosen = new Map<Emphasis, Chosen>();
  /** Designator, name and kind of each airspace without spaces and hyphens. */
  private searched: string[][] | null = null;
  private labelOrder: { passes: Uint8Array; rows: number[] } | null = null;

  constructor(table: AirspaceTable, signal: AbortSignal, redraw: () => void) {
    this.table = table;
    this.signal = signal;
    this.id = `airspaces:${table.set}`;
    this.redraw = redraw;
    this.index = new PlaceIndex(table);
    this.passes = new Uint8Array(table.rows);
    const ranks = table.kinds.map(
      (kind, row) => kindLook(kind, table.groups[row]!, table.classes[row]!).rank,
    );
    this.order = Uint32Array.from({ length: table.rows }, (_, row) => row).sort(
      (a, b) => ranks[a]! - ranks[b]! || a - b,
    );
    this.raster = toRaster(table.corners);
    this.heights = heightsOf(table);
  }

  choose(choice: Choice): void {
    if (choice === this.choice) return;
    this.choice = choice;
    this.passes = chosenVolumes(this.table, choice);
    void this.fillAreas();
  }

  get shownCount(): number {
    const { table, passes } = this;
    let count = 0;
    for (let i = 0; i < table.length; i++)
      if (passes.subarray(table.firstRow[i], table.firstRow[i + 1]).includes(1)) count++;
    return count;
  }

  boxOf(airspace: number): Box | null {
    return this.index.box(this.table.firstRow[airspace]!, this.table.firstRow[airspace + 1]!);
  }

  rowsOf(airspace: number): number[] {
    const { firstRow } = this.table;
    const from = firstRow[airspace]!;
    return Array.from({ length: firstRow[airspace + 1]! - from }, (_, i) => from + i);
  }

  /** The shown airspaces at a place, each with those of its volumes that are there. */
  at(longitude: number, latitude: number): Airspace[] {
    const { table } = this;
    const found = new Map<number, Airspace>();
    for (const row of this.index.at(longitude, latitude, this.passes)) {
      const number = table.airspaceOf[row]!;
      const whole = table.airspace(number);
      const airspace = found.get(number) ?? { ...whole, volumes: [] };
      airspace.volumes.push(whole.volumes[row - table.firstRow[number]!]!);
      found.set(number, airspace);
    }
    return [...found.values()];
  }

  /**
   * Airspaces with all words in name, designator or kind. A lower `quality` fits better: first those that are called exactly
   * so. `name` is the one that fits.
   */
  find(text: string): { airspace: number; quality: number; name: string }[] {
    const { table } = this;
    const whole = plain(text);
    const words = text.split(/\s+/).map(plain).filter(Boolean);
    if (whole === '') return [];
    this.searched ??= Array.from({ length: table.length }, (_, i) => {
      const row = table.firstRow[i]!;
      return [table.column('designator')[row], table.column('name')[row], table.kinds[row]].map(plain);
    });
    return this.searched.flatMap((texts, airspace) => {
      const has = (part: string): boolean => texts.some((entry) => entry.includes(part));
      if (!has(whole) && !words.every(has)) return [];
      const names = texts.slice(0, 2);
      const begins = names.find((name) => name.startsWith(whole));
      const quality = names.includes(whole)
        ? 0
        : begins
          ? 1
          : names.some((name) => name.startsWith(words[0]!))
            ? 2
            : 3;
      return [{ airspace, quality, name: quality === 0 ? whole : (begins ?? texts[1]!) }];
    });
  }

  /** Volumes on the map, those that get a label first in front. */
  labelRows(): number[] {
    if (this.labelOrder?.passes !== this.passes) {
      const rows = Array.from(this.order).filter((row) => this.passes[row]);
      this.labelOrder = { passes: this.passes, rows: byImportance(this.table, this.index, rows) };
    }
    return this.labelOrder.rows;
  }

  layers(scene: AeroScene): Drawn {
    const { style, altitudeScale, beforeId } = scene;
    if (!this.passes.includes(1)) return { fills: [], lines: [] };
    const outlines = this.outlinesFor(scene);
    if (this.looks?.style !== style || this.looks.passes !== this.passes)
      this.looks = { style, passes: this.passes, looks: this.looksOf(style, this.shownRows()) };
    const common = { ...({ beforeId } as object), looks: this.looks.looks, altitudeScale };
    const fills: Layer[] = [];
    // In space the ground below would be coloured, far away from the airspace.
    if (altitudeScale === 0) {
      if (this.areas)
        fills.push(new AirspaceAreaLayer({ ...common, id: `${this.id}-areas`, areas: this.areas }));
      fills.push(new AirspaceOutlineLayer({ ...common, id: `${this.id}-bands`, outlines, part: 'bands' }));
    }
    const lines = new AirspaceOutlineLayer({
      ...common,
      id: `${this.id}-lines`,
      outlines,
      casingWidth: 1.25,
      casingColor: rgb(String(style.basemap.label_halo)),
      casingOpacity: 0.6,
    });
    return { fills, lines: [lines] };
  }

  private outlinesFor(scene: AeroScene): Outlines {
    if (this.outlines?.passes !== this.passes) this.outlines = { passes: this.passes, levels: new Map() };
    const { levels } = this.outlines;
    const level = outlineLevel(scene);
    let outlines = levels.get(level);
    if (!outlines) {
      const cell = level < FINEST ? (CELL * RASTER) / (512 * 2 ** level) : 0;
      levels.set(level, (outlines = outlinesOf(this.table, this.raster, this.shownRows(), cell)));
    }
    return outlines;
  }

  /** One airspace that stands out, also if the filter hides it. */
  emphasized(airspace: number, emphasis: Emphasis, scene: AeroScene): Drawn {
    let chosen = this.chosen.get(emphasis);
    if (chosen?.airspace !== airspace) {
      const rows = Uint32Array.from(this.rowsOf(airspace));
      const made: Chosen = {
        ...{ airspace, rows, areas: null, looks: null },
        outlines: outlinesOf(this.table, this.raster, rows),
      };
      this.chosen.set(emphasis, (chosen = made));
      void areasOf(this.table, this.raster, rows, this.signal).then((areas) => {
        made.areas = areas;
        this.redraw();
      });
    }
    const { style, altitudeScale, beforeId } = scene;
    if (chosen.looks?.style !== style)
      chosen.looks = { style, looks: this.looksOf(style, chosen.rows, true) };
    const { outlines, areas } = chosen;
    const id = `${this.id}-${emphasis}`;
    const common = { ...({ beforeId } as object), looks: chosen.looks.looks, altitudeScale };
    const isFlat = altitudeScale === 0;
    return {
      fills: [
        ...(areas ? [new AirspaceAreaLayer({ ...common, id: `${id}-areas`, areas })] : []),
        new AirspaceOutlineLayer({
          ...common,
          id: `${id}-sides`,
          outlines,
          part: isFlat ? 'bands' : 'walls',
        }),
      ],
      lines: [
        new AirspaceOutlineLayer({
          ...{ ...common, id: `${id}-lines`, outlines },
          ...{ casingWidth: 2, casingColor: rgb(String(style.basemap.label_halo)), casingOpacity: 0.9 },
        }),
      ],
    };
  }

  /** Triangles only for what is filled, as soon as it is shown for the first time. */
  private async fillAreas(): Promise<void> {
    const { table, inAreas, passes } = this;
    const isNew = (row: number): boolean => passes[row] === 1 && !inAreas.has(row);
    const isFilled = (row: number): boolean => this.looksLike(row).filled && this.share(row, FILLED) > 0;
    const added = this.order.filter((row) => isNew(row) && isFilled(row));
    if (added.length === 0) return;
    for (const row of added) inAreas.add(row);
    const wanted = this.order.filter((row) => inAreas.has(row));
    const areas = await areasOf(table, this.raster, wanted, this.signal);
    // Meanwhile another call may have asked for more.
    if (!areas || wanted.length < inAreas.size) return;
    this.areas = areas;
    this.redraw();
  }

  private looksOf(style: ResolvedStyle, rows: Uint32Array, isChosen = false): AirspaceLooks {
    const { table, heights } = this;
    const { groups, line_width, fill_opacity } = style.airspaces;
    const texels = new Uint8Array(LOOK_BYTES * table.rows);
    const colors = new Map<string, number[]>();
    for (const row of rows) {
      const group = table.groups[row]!;
      let color = colors.get(group);
      if (!color) colors.set(group, (color = rgb(groups[group] ?? groups.other!)));
      const look = this.looksLike(row);
      // An area of the user has no heights, which hides nothing, and is meant to be seen, however large it is.
      const isOwn = table.isPlain(row);
      const isUnclear = isMissing(table, row) && !isOwn;
      const strength = isOwn ? 1 : WEAKEST + (1 - WEAKEST) * this.share(row, STRONG);
      const width = line_width * look.width * (isChosen ? 2 : strength);
      const dash = isChosen ? 'solid' : isUnclear ? 'dotted' : look.dash;
      const area = fill_opacity * (isChosen ? 2 : this.share(row, FILLED));
      texels.set(color, LOOK_BYTES * row);
      texels.set(
        [
          255 * (isChosen ? 1 : look.opacity * strength * (isUnclear ? FAINT : 1)),
          Math.min(255, WIDTH_STEPS * width),
          ...[DASHES[dash], BANDS[look.band]],
          255 * Math.min(1, area),
        ],
        LOOK_BYTES * row + 3,
      );
    }
    return { texels, heights };
  }

  private looksLike(row: number): KindLook {
    const { kinds, groups, classes } = this.table;
    return kindLook(kinds[row]!, groups[row]!, classes[row]!);
  }

  /** 1 for airspaces up to the first extent, 0 from the second one on. */
  private share(row: number, [full, none]: readonly [number, number]): number {
    const box = this.index.box(row, row + 1);
    if (!box) return 0;
    const [across, along] = extentOf(box);
    const degrees = Math.max(along, 0.6 * across);
    return Math.min(1, Math.max(0, (none - degrees) / (none - full)));
  }

  private shownRows(): Uint32Array {
    return this.order.filter((row) => this.passes[row]);
  }
}

/** "ED-R 107" is the same as "EDR107": files, charts and people write it in different ways. */
export const plain = (text: string | null | undefined): string =>
  (text ?? '').toLowerCase().replace(/[\s\-‐–_./]+/g, '');

const isMissing = (table: AirspaceTable, row: number): boolean =>
  table.column('lower_basis')[row] === 'missing' || table.column('upper_basis')[row] === 'missing';

/** Bottom and top in the picture. A volume is flat if one of its limits is not published: nobody knows how high it is. */
function heightsOf(table: AirspaceTable): Float32Array {
  const heights = new Float32Array(2 * table.rows);
  const inside = (metres: number): number => Math.min(CEILING, Math.max(0, metres));
  for (let row = 0; row < table.rows; row++) {
    const [lower, upper] = [table.lower[row]!, table.upper[row]!];
    const isLowerKnown = !Number.isNaN(lower);
    const bottom = isLowerKnown ? inside(lower) : Number.isNaN(upper) ? 0 : inside(upper);
    heights[2 * row] = bottom;
    heights[2 * row + 1] = isMissing(table, row) ? bottom : Number.isNaN(upper) ? CEILING : inside(upper);
  }
  return heights;
}
