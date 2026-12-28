import {
  type DefaultProps,
  Layer,
  type LayerContext,
  type LayerDrawOptions,
  type LayerProps,
  type UpdateParameters,
} from '@deck.gl/core';
import { Buffer } from '@luma.gl/core';
import { Model } from '@luma.gl/engine';
import type { Rgb } from '../types.ts';
import { BANDS, DASHES } from './kinds.ts';
import { type AirspaceLooks, airspaceModule, cameraUniforms, LookTextures } from './looks.ts';
import { EDGE, type Outlines, ROW_SHIFT, UPRIGHT } from './shapes.ts';

/** What of an outline is drawn. */
const PARTS = { lines: 0, bands: 1, walls: 2, uprights: 3 } as const;

interface OwnProps {
  outlines?: Outlines;
  looks?: AirspaceLooks;
  /**
   * `lines`: the borders, in 3D at the bottom and the top with upright edges. `bands`: the coloured strip inside of
   * them, on the ground. `walls`: translucent sides, for a chosen airspace in 3D.
   */
  part?: 'lines' | 'bands' | 'walls';
  /** 0 is flat; otherwise heights are drawn this many times too high. */
  altitudeScale?: number;
  /** At the edge; a soft band ends in nothing. */
  bandOpacity?: number;
  /** Pixels on each side of a line that set it off from what is below. */
  casingWidth?: number;
  casingColor?: Rgb;
  casingOpacity?: number;
}
export type OutlineLayerProps = OwnProps & LayerProps;

/** Lines far away, as a part of the width in the middle of the map. */
const THINNEST = 0.45;

const vertexShader = /* glsl */ `#version 300 es
#define SHADER_NAME airspace-outline-vertex
precision highp float;
precision highp int;

// The corner before the edge and its start, then its end and the corner after it.
in ivec4 before;
in ivec4 after;
in uint mark;
in vec2 distances;

out vec4 vColor;
/** Across the edge and along it, in pixels, and for a wall its height from 0 to 1. */
out vec3 vPlace;
out float vHalfWidth;
flat out int vPattern;

vec2 onScreen(vec4 clip, vec2 halfScreen) { return clip.xy / clip.w * halfScreen; }

vec2 direction(vec2 from, vec2 to, vec2 otherwise) {
  vec2 way = to - from;
  float reach = length(way);
  return reach > 1.0e-3 ? way / reach : otherwise;
}

/** From a corner to the side of the line where two edges meet, for a line that reaches one pixel far. */
vec2 joint(vec2 one, vec2 other, vec2 own) {
  vec2 sum = one + other;
  vec2 normal = vec2(-own.y, own.x);
  if (dot(sum, sum) < 0.1) return normal;
  sum = normalize(sum);
  vec2 bisector = vec2(-sum.y, sum.x);
  return bisector / max(dot(bisector, normal), 0.4);
}

void main(void) {
  gl_Position = vec4(2.0, 2.0, 2.0, 1.0); // outside the view: nothing is drawn
  vColor = vec4(0.0);
  vPlace = vec3(0.0);
  vHalfWidth = 0.0;
  vPattern = 0;

  bool isUpright = airspace.part == ${PARTS.uprights};
  if ((mark & (isUpright ? ${UPRIGHT}u : ${EDGE}u)) == 0u) return;
  Look look = airspace_look(int(mark >> ${ROW_SHIFT}u));
  if (look.opacity == 0.0) return;
  bool isFlat = airspace.altitudeScale == 0.0 || look.heights.x == look.heights.y;
  if (isFlat && (isUpright || airspace.part == ${PARTS.walls} || airspace.isTop == 1)) return;

  bool atEnd = gl_VertexID > 1;
  bool atSide = (gl_VertexID & 1) == 1;

  if (airspace.part == ${PARTS.walls}) {
    gl_Position = airspace_clip(atEnd ? after.xy : before.zw, atSide ? look.heights.y : look.heights.x);
    vColor = vec4(look.color, look.fill);
    vPlace = vec3(0.0, 0.0, atSide ? 1.0 : 0.0);
    return;
  }

  float height = airspace.isTop == 1 ? look.heights.y : look.heights.x;
  if (airspace.part == ${PARTS.bands}) height = 0.0;
  vec4 clipA = airspace_clip(before.zw, height);
  vec4 clipB = isUpright ? airspace_clip(before.zw, look.heights.y) : airspace_clip(after.xy, height);

  // Behind the camera, positions on the screen are upside down.
  float nearest = 0.01 * airspace.focus;
  if (clipA.w < nearest && clipB.w < nearest) return;
  if (clipA.w < nearest) clipA = mix(clipA, clipB, (nearest - clipA.w) / (clipB.w - clipA.w));
  if (clipB.w < nearest) clipB = mix(clipB, clipA, (nearest - clipB.w) / (clipA.w - clipB.w));

  vec2 halfScreen = airspace.screen * 0.5;
  vec2 a = onScreen(clipA, halfScreen);
  vec2 b = onScreen(clipB, halfScreen);
  vec2 along = direction(a, b, vec2(1.0, 0.0));
  vec2 offset = vec2(-along.y, along.x);
  if (!isUpright) {
    vec4 clipOther = airspace_clip(atEnd ? after.zw : before.xy, height);
    if (clipOther.w >= nearest) {
      vec2 other = onScreen(clipOther, halfScreen);
      vec2 next = atEnd ? direction(b, other, along) : direction(other, a, along);
      offset = joint(along, next, along);
    }
  }

  float across;
  if (airspace.part == ${PARTS.bands}) {
    if (look.band == ${BANDS.none}) return;
    // The inside is on the left. The band begins below the line.
    vHalfWidth = airspace.bandWidth;
    across = atSide ? vHalfWidth : 0.0;
    vPattern = look.band;
    vColor = vec4(look.color, airspace.bandOpacity * look.opacity);
  } else {
    // Far away lines are thinner, so that one sees which ones are in front.
    float depth = clamp(airspace.focus / (atEnd ? clipB.w : clipA.w), ${THINNEST}, 1.0);
    float width = look.width * airspace.lineScale * (isUpright ? 0.6 : 1.0);
    vHalfWidth = depth * (0.5 * width + airspace.casing);
    across = (atSide ? 1.0 : -1.0) * (vHalfWidth + 0.5); // half a pixel more for the smooth edge
    // The edge below a dashed line is not dashed, or it would look like two lines.
    vPattern = airspace.casing > 0.0 || isUpright ? ${DASHES.solid} : look.dash;
    vColor = airspace.casing > 0.0 ? airspace.casingColor : vec4(look.color, 1.0);
    vColor.a *= look.opacity * (isUpright ? 0.6 : 1.0);
  }
  vPlace = vec3(across, (atEnd ? distances.y : distances.x) * airspace.pixelsPerUnit, 0.0);
  vec4 clip = atEnd ? clipB : clipA;
  gl_Position = clip + vec4(offset * across / halfScreen * clip.w, 0.0, 0.0);
}`;

const fragmentShader = /* glsl */ `#version 300 es
#define SHADER_NAME airspace-outline-fragment
precision highp float;
precision highp int;

in vec4 vColor;
in vec3 vPlace;
in float vHalfWidth;
flat in int vPattern;
out vec4 fragColor;

/** 1 in the first \`length\` pixels of every \`period\`, with smooth ends. */
float dashes(float place, float period, float length) {
  float at = abs(mod(place, period) - 0.5 * length);
  at = min(at, period - at);
  return clamp(0.5 * length - at + 0.5, 0.0, 1.0);
}

void main(void) {
  float ratio = airspace.pixelRatio;
  float covered = 1.0;
  if (airspace.part == ${PARTS.walls}) {
    covered = 0.55 + 0.45 * vPlace.z;
  } else if (airspace.part == ${PARTS.bands}) {
    float inward = clamp(vPlace.x / vHalfWidth, 0.0, 1.0);
    covered = vPattern == ${BANDS.soft}
      ? (1.0 - inward) * (1.0 - inward)
      : dashes((vPlace.x + vPlace.y) * 0.7071, 5.0 * ratio, 1.2 * ratio);
  } else {
    covered = clamp(vHalfWidth + 0.5 - abs(vPlace.x), 0.0, min(1.0, 2.0 * vHalfWidth));
    if (vPattern == ${DASHES.dashed}) covered *= dashes(vPlace.y, 9.0 * ratio, 5.5 * ratio);
    if (vPattern == ${DASHES.dotted}) covered *= dashes(vPlace.y, 4.5 * ratio, 1.6 * ratio);
  }
  fragColor = vec4(vColor.rgb, vColor.a * covered);
  if (fragColor.a == 0.0) discard;
}`;

type State = {
  model: Model;
  corners: Buffer | null;
  distances: Buffer | null;
  marks: Buffer | null;
  textures: LookTextures;
};

/** Borders of airspaces. Which of them are shown, and how, is in a small texture; the corners stay as they are. */
export class AirspaceOutlineLayer extends Layer<Required<OwnProps>> {
  static override layerName = 'AirspaceOutlineLayer';
  static override defaultProps: DefaultProps<OutlineLayerProps> = {
    outlines: {
      type: 'object',
      value: { corners: new Int32Array(), distances: new Float32Array(), marks: new Uint32Array() },
      compare: false,
    },
    looks: {
      type: 'object',
      value: { texels: new Uint8Array(), heights: new Float32Array() },
      compare: false,
    },
    part: 'lines',
    altitudeScale: 0,
    bandOpacity: 0.4,
    casingWidth: 0,
    casingColor: { type: 'object', value: [0, 0, 0], compare: true },
    casingOpacity: 1,
  };

  declare state: State;

  override initializeState(): void {
    const { device } = this.context;
    const model = new Model(device, {
      ...super.getShaders({ vs: vertexShader, fs: fragmentShader, modules: [airspaceModule] }),
      id: this.props.id,
      topology: 'triangle-strip',
      vertexCount: 4,
      isInstanced: true,
      // Each edge reads the corners before and after it too, so nothing is stored twice.
      bufferLayout: [
        {
          name: 'corners',
          byteStride: 8,
          stepMode: 'instance',
          attributes: [
            { attribute: 'before', format: 'sint32x4', byteOffset: 0 },
            { attribute: 'after', format: 'sint32x4', byteOffset: 16 },
          ],
        },
        {
          name: 'distances',
          byteStride: 4,
          stepMode: 'instance',
          attributes: [{ attribute: 'distances', format: 'float32x2', byteOffset: 4 }],
        },
        {
          name: 'marks',
          byteStride: 4,
          stepMode: 'instance',
          attributes: [{ attribute: 'mark', format: 'uint32', byteOffset: 4 }],
        },
      ],
    });
    this.state = { model, corners: null, distances: null, marks: null, textures: new LookTextures(device) };
  }

  override updateState({ props, oldProps }: UpdateParameters<this>): void {
    const { state } = this;
    if (props.outlines !== oldProps.outlines) {
      for (const name of ['corners', 'distances', 'marks'] as const) {
        state[name]?.destroy();
        const data = props.outlines[name];
        state[name] =
          data.length > 0 ? this.context.device.createBuffer({ data, usage: Buffer.VERTEX }) : null;
        if (state[name]) state.model.setAttributes({ [name]: state[name] });
      }
    }
    if (props.looks !== oldProps.looks) state.textures.update(props.looks);
  }

  override finalizeState(context: LayerContext): void {
    super.finalizeState(context);
    const { corners, distances, marks, textures } = this.state;
    for (const buffer of [corners, distances, marks]) buffer?.destroy();
    textures.destroy();
  }

  override draw(options: LayerDrawOptions): void {
    const { part, altitudeScale, bandOpacity, casingWidth, casingColor, casingOpacity, opacity } = this.props;
    const { project } = options.shaderModuleProps;
    const { zoom } = project.viewport;
    const ratio = project.devicePixelRatio;
    const { bindings } = this.state.textures;
    if (!bindings) return;
    const common = {
      ...cameraUniforms(project.viewport, ratio, altitudeScale),
      ...bindings,
      ...{ opacity, bandOpacity },
      lineScale: ratio * lineScale(zoom),
      bandWidth: ratio * bandWidth(zoom),
    };
    const draw = (own: object) => this.drawPart(options, { ...common, ...own });
    if (part !== 'lines') return draw({ part: PARTS[part] });
    const inSpace = altitudeScale > 0;
    const pass = (own: object) => {
      draw({ ...own, part: PARTS.lines, isTop: 0 });
      if (!inSpace) return;
      draw({ ...own, part: PARTS.uprights });
      draw({ ...own, part: PARTS.lines, isTop: 1 });
    };
    if (casingWidth > 0) {
      const color = [...casingColor.map((value) => value / 255), casingOpacity];
      pass({ casing: casingWidth * ratio, casingColor: color });
    }
    pass({ casing: 0 });
  }

  private drawPart(options: LayerDrawOptions, uniforms: object): void {
    const { model } = this.state;
    const instances = this.props.outlines.marks.length - 3;
    if (instances <= 0) return;
    model.shaderInputs.setProps({ airspace: { ...NOTHING_SPECIAL, ...uniforms } });
    model.setInstanceCount(instances);
    const drawOptions = this.getModelDrawOptions(model, options);
    model.draw(options.renderPass, {
      ...drawOptions,
      pipelineParameters: {
        ...drawOptions?.pipelineParameters,
        ...{ depthCompare: 'always', depthWriteEnabled: false },
      },
    });
  }
}

const NOTHING_SPECIAL = { casing: 0, casingColor: [0, 0, 0, 0], isTop: 0 };

/** From far away many airspaces share little room, so their lines are thinner. */
function lineScale(zoom: number): number {
  return Math.min(1, Math.max(0.6, 0.6 + 0.4 * ((zoom - 5) / 3)));
}

/** Pixels. */
function bandWidth(zoom: number): number {
  return Math.min(11, Math.max(2.5, 2.5 + 8.5 * ((zoom - 5) / 6)));
}
