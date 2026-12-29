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
import { cameraUniforms, rasterModule, THINNEST } from './looks.ts';
import {
  COLOR_SHIFT,
  NO_WAYS,
  WAY_ARROWS,
  WAY_DASHED,
  WAY_DOTTED,
  WAY_EDGE,
  WAY_MIDDLE_ARROW,
  type Ways,
} from './ways.ts';

interface OwnProps {
  ways?: Ways;
  /** Pixels. */
  width?: number;
  /** 0 is flat; otherwise heights are drawn this many times too high. */
  altitudeScale?: number;
  /** How far the colours go towards that of the casing, from 0 to 1. */
  pale?: number;
  /** From this zoom level on, arrows show in which direction it is flown. */
  arrowsFrom?: number;
  /** Pixels on each side of a line that set it off from what is below. */
  casingWidth?: number;
  casingColor?: Rgb;
  casingOpacity?: number;
}
export type WayLayerProps = OwnProps & LayerProps;

/**
 * Dashed lines are wider, and their dashes and gaps are so many pixels long: many airspaces have dashed edges too, some of
 * nearly the same colour.
 */
const DASHED_WIDTH = 1.35;
const DASH = 16;
const GAP = 6;
/** Dots are as large as their line is wide, and stand so many times the width of the line apart. */
const DOT = 1;
const DOT_STEP = 2.2;
const SMALLEST_DOT_STEP = 5;
/** An arrow is so many times as wide as its line, but at least so many pixels. */
const ARROW = 4;
const SMALLEST_ARROW = 8;
/** Pixels from one arrow to the next. */
const ARROW_STEP = 180;
/** An arrow in the middle of an edge needs an edge that is so many times as long as the arrow. */
const ROOM_FOR_ONE = 2.5;
/** Either of them. */
const ANY_ARROW = WAY_ARROWS | WAY_MIDDLE_ARROW;

const vertexShader = /* glsl */ `#version 300 es
#define SHADER_NAME way-vertex
precision highp float;
precision highp int;

// The corner before the edge and its start, then its end and the corner after it.
in ivec4 before;
in ivec4 after;
in vec4 heights;
in vec2 distances;
in uint mark;

out vec4 vColor;
/** Across the line and along it, in pixels. */
out vec2 vPlace;
out float vHalfWidth;
flat out int vMark;
/** Pixels on the screen for each pixel along the line. In 3D there are fewer, and between two zoom levels more. */
flat out float vStretch;
/** Where the edge begins and ends along the line. */
flat out vec2 vEdge;

void main(void) {
  gl_Position = vec4(2.0, 2.0, 2.0, 1.0); // outside the view: nothing is drawn
  vColor = vec4(0.0);
  vPlace = vec2(0.0);
  vHalfWidth = 0.0;
  vStretch = 1.0;
  vEdge = vec2(0.0);
  vMark = int(mark & 255u);
  if ((vMark & ${WAY_EDGE}) == 0) return;

  bool atEnd = gl_VertexID > 1;
  float side = (gl_VertexID & 1) == 1 ? 1.0 : -1.0;
  vec4 clipA = airspace_clip(before.zw, heights.y);
  vec4 clipB = airspace_clip(after.xy, heights.z);

  if (!atCamera(clipA, clipB)) return;
  vec2 halfScreen = airspace.screen * 0.5;
  vec2 a = onScreen(clipA, halfScreen);
  vec2 b = onScreen(clipB, halfScreen);
  vec4 clipOther = airspace_clip(atEnd ? after.zw : before.xy, atEnd ? heights.w : heights.x);
  vec2 offset = sideways(a, b, atEnd, clipOther, halfScreen);

  // Far away lines are thinner, so that one sees which ones are in front.
  float depth = clamp(airspace.focus / (atEnd ? clipB.w : clipA.w), ${THINNEST}, 1.0);
  float share = (vMark & ${WAY_DASHED}) != 0 ? float(${DASHED_WIDTH}) : (vMark & ${WAY_DOTTED}) != 0 ? ${DOT.toFixed(2)} : 1.0;
  vStretch = max(length(b - a) / max((distances.y - distances.x) * airspace.pixelsPerUnit, 1.0e-6), 1.0e-3);
  vHalfWidth = depth * (0.5 * share * airspace.lineScale + airspace.casing);
  bool hasArrows = airspace.arrow > 0.0 && (vMark & ${ANY_ARROW}) != 0;
  if (!hasArrows) vMark &= ~${ANY_ARROW};
  float reach = hasArrows ? max(vHalfWidth, depth * 0.5 * airspace.arrow) : vHalfWidth;
  float across = side * (reach + 0.5); // half a pixel more for the smooth edge
  uint rgb = mark >> ${COLOR_SHIFT}u;
  vec3 color = vec3(float(rgb >> 16u), float((rgb >> 8u) & 255u), float(rgb & 255u)) / 255.0;
  vColor = airspace.casing > 0.0 ? airspace.casingColor : vec4(mix(color, airspace.casingColor.rgb, airspace.pale), 1.0);
  vColor.a *= airspace.opacity;
  // At a joint, one side of the line ends before the corner and the other one after it. Dots and arrows would be bent.
  float beyond = dot(offset * across, direction(a, b, vec2(1.0, 0.0))) / vStretch;
  vEdge = distances * airspace.pixelsPerUnit;
  vPlace = vec2(across, (atEnd ? vEdge.y : vEdge.x) + beyond);
  vec4 clip = atEnd ? clipB : clipA;
  gl_Position = clip + vec4(offset * across / halfScreen * clip.w, 0.0, 0.0);
}`;

const fragmentShader = /* glsl */ `#version 300 es
#define SHADER_NAME way-fragment
precision highp float;
precision highp int;

in vec4 vColor;
in vec2 vPlace;
in float vHalfWidth;
flat in int vMark;
flat in float vStretch;
flat in vec2 vEdge;
out vec4 fragColor;

void main(void) {
  float ratio = airspace.pixelRatio;
  float away = abs(vPlace.x);
  if ((vMark & ${WAY_DOTTED}) != 0) {
    // Where a line is seen from its end, every second dot is left out, or two of them, or four: they must not touch.
    float period = airspace.dotStep * exp2(max(0.0, ceil(-log2(vStretch) - 0.3)));
    float along = abs(mod(vPlace.y + 0.5 * period, period) - 0.5 * period) * vStretch;
    away = length(vec2(vPlace.x, along));
  }
  float covered = clamp(vHalfWidth + 0.5 - away, 0.0, min(1.0, 2.0 * vHalfWidth));
  if ((vMark & ${WAY_DASHED}) != 0 && airspace.casing == 0.0) covered *= dashes(vPlace.y, float(${DASH + GAP}) * ratio, float(${DASH}) * ratio);
  if ((vMark & ${ANY_ARROW}) != 0) {
    // A triangle with its tip in the direction of flight. It is moved until all of it lies on one straight edge, and left
    // out where the edge is too short, as in a drawn curve.
    float length = 1.3 * airspace.arrow;
    float middle = (floor(vPlace.y / (${ARROW_STEP}.0 * ratio)) + 0.5) * (${ARROW_STEP}.0 * ratio);
    vec2 room = vec2(vEdge.x + 0.5 * (length + airspace.arrow), vEdge.y - 0.5 * length);
    if ((vMark & ${WAY_MIDDLE_ARROW}) != 0) {
      middle = 0.5 * (vEdge.x + vEdge.y);
      room = vec2(middle, vEdge.y - vEdge.x < ${ROOM_FOR_ONE.toFixed(1)} * length ? -1.0 : middle);
    }
    if (middle >= vEdge.x && middle < vEdge.y && room.x <= room.y) {
      float at = vPlace.y - clamp(middle, room.x, room.y);
      float half_ = 0.5 * airspace.arrow * (0.5 - at / length);
      float tail = clamp(at + 0.5 * length + 0.5, 0.0, 1.0);
      covered = max(covered, tail * clamp(half_ - away + 0.5, 0.0, 1.0));
    }
  }
  fragColor = vec4(vColor.rgb, vColor.a * covered);
  if (fragColor.a == 0.0) discard;
}`;

/** The buffers, one number or place per corner. Each edge reads the corners before and after it too. */
const LAYOUT = {
  corners: {
    byteStride: 8,
    attributes: [
      { attribute: 'before', format: 'sint32x4', byteOffset: 0 },
      { attribute: 'after', format: 'sint32x4', byteOffset: 16 },
    ],
  },
  heights: { byteStride: 4, attributes: [{ attribute: 'heights', format: 'float32x4', byteOffset: 0 }] },
  distances: { byteStride: 4, attributes: [{ attribute: 'distances', format: 'float32x2', byteOffset: 4 }] },
  marks: { byteStride: 4, attributes: [{ attribute: 'mark', format: 'uint32', byteOffset: 4 }] },
} as const;
type BufferName = keyof typeof LAYOUT;
const BUFFERS = Object.keys(LAYOUT) as BufferName[];

type State = { model: Model; buffers: Partial<Record<BufferName, Buffer>> };

/** Published ways of flying as lines at their heights. */
export class WayLayer extends Layer<Required<OwnProps>> {
  static override layerName = 'WayLayer';
  static override defaultProps: DefaultProps<WayLayerProps> = {
    ways: { type: 'object', value: NO_WAYS, compare: false },
    width: 2,
    altitudeScale: 0,
    pale: 0,
    arrowsFrom: 9.5,
    casingWidth: 0,
    casingColor: { type: 'object', value: [0, 0, 0], compare: true },
    casingOpacity: 1,
  };

  declare state: State;

  override initializeState(): void {
    const model = new Model(this.context.device, {
      ...super.getShaders({ vs: vertexShader, fs: fragmentShader, modules: [rasterModule] }),
      id: this.props.id,
      topology: 'triangle-strip',
      vertexCount: 4,
      isInstanced: true,
      bufferLayout: BUFFERS.map((name) => ({
        ...{ name, stepMode: 'instance', byteStride: LAYOUT[name].byteStride },
        attributes: [...LAYOUT[name].attributes],
      })),
    });
    this.state = { model, buffers: {} };
  }

  override updateState({ props, oldProps }: UpdateParameters<this>): void {
    if (props.ways === oldProps.ways) return;
    this.release();
    const { model, buffers } = this.state;
    if (props.ways.marks.length === 0) return;
    for (const name of BUFFERS)
      buffers[name] = this.context.device.createBuffer({ data: props.ways[name], usage: Buffer.VERTEX });
    model.setAttributes(buffers as Record<BufferName, Buffer>);
  }

  override finalizeState(context: LayerContext): void {
    super.finalizeState(context);
    this.release();
  }

  override draw(options: LayerDrawOptions): void {
    const { ways, altitudeScale, width, pale, arrowsFrom, opacity } = this.props;
    const { casingWidth, casingColor, casingOpacity } = this.props;
    const { project } = options.shaderModuleProps;
    const { zoom } = project.viewport;
    const ratio = project.devicePixelRatio;
    const { model } = this.state;
    const edges = ways.marks.length - 3;
    if (edges <= 0) return;
    const common = {
      ...cameraUniforms(project.viewport, ratio, altitudeScale),
      ...{ opacity, pale },
      dotStep: ratio * Math.max(SMALLEST_DOT_STEP, DOT_STEP * width),
      lineScale: ratio * width * widthShare(zoom),
      ...{ casingColor: [...casingColor.map((value) => value / 255), casingOpacity] },
    };
    const arrow = zoom >= arrowsFrom ? ratio * Math.max(SMALLEST_ARROW, ARROW * width) : 0;
    model.setInstanceCount(edges);
    const drawOptions = this.getModelDrawOptions(model, options);
    const pass = (own: { casing: number; arrow: number }): void => {
      model.shaderInputs.setProps({ airspace: { ...common, ...own } });
      model.draw(options.renderPass, {
        ...drawOptions,
        pipelineParameters: {
          ...drawOptions?.pipelineParameters,
          ...{ depthCompare: 'always', depthWriteEnabled: false },
        },
      });
    };
    if (casingWidth > 0) pass({ casing: casingWidth * ratio * widthShare(zoom), arrow: 0 });
    pass({ casing: 0, arrow });
  }

  private release(): void {
    const { buffers } = this.state;
    for (const name of BUFFERS) buffers[name]?.destroy();
    this.state.buffers = {};
  }
}

/** From far away many procedures share little room, so their lines are thinner. */
function widthShare(zoom: number): number {
  return Math.min(1, Math.max(0.4, 0.4 + 0.6 * ((zoom - 5.5) / 4)));
}
