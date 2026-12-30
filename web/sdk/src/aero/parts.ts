import type { Layer } from '@deck.gl/core';
import type { Api } from '../api.ts';
import type { Box } from '../state.ts';
import type { ResolvedStyle, Store, ViewerState } from '../types.ts';

/** What the viewer gives to the aeronautical data. */
export interface AeroParts {
  api: Api;
  store: Store<ViewerState>;
  style(): ResolvedStyle;
  /** `places` have heights in metres. In the tilted view they are seen, too, and there is room for names beside them. */
  flyTo(box: Box, places?: readonly [longitude: number, latitude: number, metres: number][]): void;
  /** Moves the map only if this box cannot be seen well. */
  reveal(box: Box): void;
  /** Downloads are on the map now. Their box is that of all of them together. */
  arrived(box: Box): void;
  /** The map needs a new picture. */
  redraw(): void;
  /** Something changed that the page shows. */
  onChange(): void;
  onError(error: unknown, summary?: string): void;
}

/** What decides how the aeronautical data looks in one picture. */
export interface AeroScene {
  style: ResolvedStyle;
  zoom: number;
  /** Width and height of the map in pixels. */
  size: readonly [number, number];
  /** 0 in 2D; the same number as for the tracks, also in the middle of the switch to 3D. */
  altitudeScale: number;
  /** The map layer that fills and lines go below. */
  beforeId: string | undefined;
}

/** In the order in which they are drawn: fills below the tracks, lines above them, labels above everything. */
export interface AeroLayers {
  fills: Layer[];
  lines: Layer[];
  labels: Layer[];
}

export const NO_LAYERS: AeroLayers = { fills: [], lines: [], labels: [] };
