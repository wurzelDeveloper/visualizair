import type { Viewport } from '@deck.gl/core';
import type { Device, Texture } from '@luma.gl/core';
import { RASTER } from './shapes.ts';

/** The world is this wide in the units that deck.gl calls "common". */
export const WORLD = 512;
export const RASTER_STEP = WORLD / RASTER;
/** A metre at the equator in those units. */
export const METRE = WORLD / 40_075_016.68;
/** Volumes in each row of the textures. */
const TEXTURE_WIDTH = 512;
/** Steps in which the width of a line is stored, per pixel. */
export const WIDTH_STEPS = 16;
/** Bytes per volume in `AirspaceLooks.texels`. */
export const LOOK_BYTES = 8;

/** How each volume looks, by its row in the table. The only thing that changes with a filter or a colour. */
export interface AirspaceLooks {
  /**
   * Red, green, blue and opacity of the lines, where 0 means that the volume is not shown at all; then the width of the
   * lines, dashes, band, and the opacity of band, area and walls.
   */
  texels: Uint8Array;
  /** Bottom and top in metres. If they are equal, the volume is drawn flat. */
  heights: Float32Array;
}

const uniforms = /* glsl */ `\
layout(std140) uniform airspaceUniforms {
  highp mat4 matrix;
  highp vec4 casingColor;
  highp vec2 screen;
  highp ivec2 anchor;
  highp int part;
  highp int isTop;
  highp float altitudeScale;
  highp float focus;
  highp float pixelRatio;
  highp float pixelsPerUnit;
  highp float opacity;
  highp float lineScale;
  highp float bandWidth;
  highp float bandOpacity;
  highp float casing;
  highp float arrow;
} airspace;
`;

const functions = /* glsl */ `\
uniform highp sampler2D lookTexture;
uniform highp sampler2D heightTexture;

struct Look {
  vec3 color;
  float opacity;
  /** Pixels. */
  float width;
  int dash;
  int band;
  float fill;
  vec2 heights;
};

Look airspace_look(int row) {
  ivec2 place = ivec2(row % ${TEXTURE_WIDTH}, row / ${TEXTURE_WIDTH});
  vec4 line = texelFetch(lookTexture, ivec2(2 * place.x, place.y), 0);
  ivec4 rest = ivec4(texelFetch(lookTexture, ivec2(2 * place.x + 1, place.y), 0) * 255.0 + 0.5);
  return Look(
    line.rgb,
    line.a * airspace.opacity,
    float(rest.x) / ${WIDTH_STEPS}.0,
    rest.y,
    rest.z,
    float(rest.w) / 255.0 * airspace.opacity,
    texelFetch(heightTexture, place, 0).xy
  );
}

`;

const clip = /* glsl */ `\
/** Whole numbers up to the difference to the middle of the picture, which 32 bits hold exactly. */
vec4 airspace_clip(ivec2 corner, float metres) {
  vec2 place = vec2(corner - airspace.anchor) * ${RASTER_STEP.toExponential()};
  // The map grows towards the poles, and heights with it.
  float north = (float(corner.y) * ${RASTER_STEP.toExponential()} / ${WORLD}.0 - 0.5) * 6.283185307;
  float height = metres * airspace.altitudeScale * ${METRE.toExponential()} * cosh(north);
  return airspace.matrix * vec4(place, height, 1.0);
}
`;

/** Places on the raster, for any layer with corners. */
export const rasterModule = {
  name: 'airspace',
  vs: uniforms + clip,
  fs: uniforms,
  uniformTypes: {
    matrix: 'mat4x4<f32>',
    casingColor: 'vec4<f32>',
    screen: 'vec2<f32>',
    anchor: 'vec2<i32>',
    part: 'i32',
    isTop: 'i32',
    altitudeScale: 'f32',
    focus: 'f32',
    pixelRatio: 'f32',
    pixelsPerUnit: 'f32',
    opacity: 'f32',
    lineScale: 'f32',
    bandWidth: 'f32',
    bandOpacity: 'f32',
    casing: 'f32',
    arrow: 'f32',
  },
} as const;

export const airspaceModule = { ...rasterModule, vs: uniforms + functions + clip } as const;

/** What the camera decides, the same for all layers on the raster. */
export function cameraUniforms(viewport: Viewport, pixelRatio: number, altitudeScale: number) {
  const anchor = [
    Math.round(viewport.center[0]! / RASTER_STEP),
    Math.round(viewport.center[1]! / RASTER_STEP),
  ] as const;
  return {
    matrix: movedTo(viewport.viewProjectionMatrix, anchor[0] * RASTER_STEP, anchor[1] * RASTER_STEP),
    anchor,
    altitudeScale,
    pixelRatio,
    screen: [viewport.width * pixelRatio, viewport.height * pixelRatio] as const,
    /** How far away the middle of the map is. */
    focus: viewport.focalDistance,
    // In steps, so that dashes keep their place on the ground while the map is zoomed a little.
    pixelsPerUnit: pixelRatio * 2 ** (Math.floor(2 * viewport.zoom) / 2),
  };
}

/** The matrix for positions that count from (x, y). Calculated with 64 bits, which the graphics card does not have. */
function movedTo(matrix: readonly number[], x: number, y: number): number[] {
  const moved = [...matrix];
  for (let row = 0; row < 4; row++) moved[12 + row]! += matrix[row]! * x + matrix[4 + row]! * y;
  return moved;
}

/** The looks on the graphics card. */
export class LookTextures {
  private readonly device: Device;
  private looks: Texture | null = null;
  private heights: Texture | null = null;
  private rows = 0;

  constructor(device: Device) {
    this.device = device;
  }

  get bindings(): { lookTexture: Texture; heightTexture: Texture } | null {
    const { looks, heights } = this;
    return looks && heights && { lookTexture: looks, heightTexture: heights };
  }

  update({ texels, heights }: AirspaceLooks): void {
    const rows = Math.ceil(heights.length / 2 / TEXTURE_WIDTH);
    if (rows !== this.rows) {
      this.destroy();
      this.rows = rows;
      if (rows === 0) return;
      const common = { height: rows, sampler: { minFilter: 'nearest', magFilter: 'nearest' } } as const;
      this.looks = this.device.createTexture({ ...common, width: 2 * TEXTURE_WIDTH, format: 'rgba8unorm' });
      this.heights = this.device.createTexture({ ...common, width: TEXTURE_WIDTH, format: 'rg32float' });
    }
    this.looks?.writeData(filled(texels, 2 * TEXTURE_WIDTH * rows * 4));
    this.heights?.writeData(filled(heights, TEXTURE_WIDTH * rows * 2));
  }

  destroy(): void {
    this.looks?.destroy();
    this.heights?.destroy();
    this.looks = this.heights = null;
    this.rows = 0;
  }
}

/** With zeros at the end, because a texture has only whole rows. */
function filled<T extends Uint8Array | Float32Array>(values: T, length: number): T {
  if (values.length === length) return values;
  const all = new (values.constructor as new (length: number) => T)(length);
  all.set(values as never);
  return all;
}
