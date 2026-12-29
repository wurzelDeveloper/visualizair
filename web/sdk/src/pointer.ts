import type { Layer, PickingInfo } from '@deck.gl/core';
import type { Analyses } from './plugin/analyses.ts';
import { pickedRow, type ResultLayerView } from './plugin/layers.ts';
import { isPartOf, type Plugins } from './plugin/plugins.ts';
import type { ResultHover } from './plugin/types.ts';
import type { Procedure } from './aero/types.ts';
import type { Stage } from './stage.ts';

/** What is under the pointer. */
export type Hit =
  /** With the published procedures that lie there, too. */
  | { kind: 'flight'; index: number; procedures: Procedure[] }
  /** A row of a result; `info` if a layer of deck.gl found it. */
  | { kind: 'row'; view: ResultLayerView; row: number; info: PickingInfo | null }
  /** Published procedures, the nearest first. */
  | { kind: 'procedures'; procedures: Procedure[] }
  /** Something that a plugin has put on the map by itself, or a part of its layer that is no row. */
  | { kind: 'other'; info: PickingInfo };

interface PointerParts {
  stage(): Stage | null;
  analyses: Analyses;
  plugins: Plugins;
  proceduresAt(x: number, y: number): Procedure[];
}

const FLIGHT_LAYERS = ['tracks', 'selected'];

/** Finds what is under the pointer and passes it on to the layers of plugins that want to know. */
export class Pointer {
  private readonly parts: PointerParts;
  private hovered: PickingInfo | null = null;

  constructor(parts: PointerParts) {
    this.parts = parts;
  }

  /**
   * Tracks, points and lines of results first, then procedures. Areas of results lie below them. To find procedures and
   * areas costs no picture.
   */
  at(x: number, y: number): Hit | null {
    const { plugins } = this.parts;
    const stage = this.parts.stage();
    if (!stage) return null;
    let info: PickingInfo | null = null;
    try {
      info = stage.pick(x, y);
    } catch (error) {
      if (!plugins.onPickError(error)) throw error;
    }
    if (!info?.layer) {
      const procedures = this.parts.proceduresAt(x, y);
      return procedures.length > 0 ? { kind: 'procedures', procedures } : this.areaAt(stage, x, y);
    }
    if (FLIGHT_LAYERS.includes(info.layer.id))
      return { kind: 'flight', index: info.index, procedures: this.parts.proceduresAt(x, y) };
    const view = this.ownerOf(info.layer.id);
    const row = view && pickedRow(info, view.table);
    return view && row !== null ? { kind: 'row', view, row: row!, info } : { kind: 'other', info };
  }

  /** The layer of a result that a layer of deck.gl belongs to. */
  ownerOf(layerId: string): ResultLayerView | null {
    let owner: ResultLayerView | null = null;
    for (const { layer } of this.parts.analyses.views()) {
      if (isPartOf(layerId, layer.id) && layer.id.length > (owner?.id.length ?? 0)) owner = layer;
    }
    return owner;
  }

  private areaAt(stage: Stage, x: number, y: number): Hit | null {
    const views = [...this.parts.analyses.views()].filter(
      ({ layer, visible }) => visible && layer.place === 'below',
    );
    const place = views.length > 0 ? stage.placeAt(x, y) : null;
    if (!place) return null;
    for (const { layer } of views.toReversed()) {
      const row = this.parts.plugins.layerError(layer.id) === null ? layer.rowAt(...place) : null;
      if (row !== null) return { kind: 'row', view: layer, row, info: null };
    }
    return null;
  }

  /** What the page shows for a row. */
  describe({ view, row }: Extract<Hit, { kind: 'row' }>, x: number, y: number): ResultHover {
    const { spec, table } = view;
    return {
      ...{ analysis: view.analysis, title: spec.title, rows: view.tooltip(row) },
      ...{ clickable: table.info.flights !== null, x, y },
    };
  }

  /** The function `onHover` that a plugin gave its layer, also with index -1 when the pointer has left. */
  hover(hit: Hit | null): void {
    const info = infoOf(hit);
    const old = this.hovered;
    this.hovered = info;
    if (old && old.layer?.id !== info?.layer?.id) this.tell('onHover', { ...old, index: -1, picked: false });
    if (info) this.tell('onHover', info);
  }

  /** The function `onClick` that a plugin gave its layer. True if there is one. */
  click(hit: Hit | null): boolean {
    const info = infoOf(hit);
    return info !== null && this.tell('onClick', info);
  }

  /** For the shape of the pointer. */
  isClickable(hit: Hit): boolean {
    return hit.kind === 'procedures' || Boolean(infoOf(hit)?.layer?.props.onClick);
  }

  private tell(name: 'onHover' | 'onClick', info: PickingInfo): boolean {
    const layer = info.layer as Layer | null;
    if (!layer?.props[name]) return false;
    try {
      layer[name](info, {});
    } catch (error) {
      if (!this.parts.plugins.reportCall(error, layer.id)) throw error;
    }
    return true;
  }
}

/** What deck.gl found, if it did. */
const infoOf = (hit: Hit | null): PickingInfo | null => (hit && 'info' in hit ? hit.info : null);
