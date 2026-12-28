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
import { CORNERS, rasterStep, WORLD } from './hexagonGrid.ts';

type Rgb = [number, number, number];

interface OwnProps {
  /** x and y of each centre on the raster of the grid, see hexagonGrid.ts. */
  centres?: Int32Array;
  level?: number;
  /** RGBA for each hexagon. */
  colors?: Uint8Array;
  /** Centre of the hexagon under the pointer, or of the chosen one. */
  highlighted?: [x: number, y: number] | null;
  /** Its frame, and a second one inside: one of the two stands out from every colour, and the colour stays visible. */
  highlightColors?: [outer: Rgb, inner: Rgb];
}
export type HexagonLayerProps = OwnProps & LayerProps;

/** Reaches no hexagon. */
const NOWHERE = 2 ** 30;

const uniformBlock = /* glsl */ `\
layout(std140) uniform hexagonsUniforms {
  highp mat4 matrix;
  highp vec4 outerColor;
  highp vec4 innerColor;
  highp vec2 rasterStep;
  highp ivec2 anchor;
  highp ivec2 highlighted;
  highp float opacity;
} hexagons;
`;

const hexagonsModule = {
  name: 'hexagons',
  vs: uniformBlock,
  fs: uniformBlock,
  uniformTypes: {
    matrix: 'mat4x4<f32>',
    outerColor: 'vec4<f32>',
    innerColor: 'vec4<f32>',
    rasterStep: 'vec2<f32>',
    anchor: 'vec2<i32>',
    highlighted: 'vec2<i32>',
    opacity: 'f32',
  },
} as const;

const vertexShader = /* glsl */ `#version 300 es
#define SHADER_NAME hexagon-layer-vertex
precision highp float;
precision highp int;

in ivec2 centre;
in vec4 color;
out vec4 vColor;
out vec2 vPlace;
flat out int vIsHighlighted;

const ivec2 CORNERS[${CORNERS.length}] = ivec2[](${CORNERS.map(([x, y]) => `ivec2(${x}, ${y})`).join(', ')});

void main(void) {
  // Whole numbers up to here, so hexagons side by side share exactly the same corners.
  vec2 corner = vec2(centre - hexagons.anchor + CORNERS[gl_VertexID]);
  gl_Position = hexagons.matrix * vec4(corner * hexagons.rasterStep, 0.0, 1.0);
  vColor = vec4(color.rgb, color.a * hexagons.opacity);
  vPlace = vec2(CORNERS[gl_VertexID]);
  vIsHighlighted = int(centre == hexagons.highlighted);
}`;

const fragmentShader = /* glsl */ `#version 300 es
#define SHADER_NAME hexagon-layer-fragment
precision highp float;

in vec4 vColor;
in vec2 vPlace;
flat in int vIsHighlighted;
out vec4 fragColor;

void main(void) {
  // 0 in the centre, 1 at all six sides.
  vec2 place = abs(vPlace);
  float side = max(place.x, (place.x + place.y) / 2.0);
  // A share of the hexagon, but at least two pixels.
  float frame = max(0.1, 2.0 * fwidth(side));
  fragColor = vColor;
  if (vIsHighlighted == 1 && side > 1.0 - 2.0 * frame) {
    fragColor = side > 1.0 - frame ? hexagons.outerColor : hexagons.innerColor;
  }
}`;

type State = { model: Model; centres: Buffer | null; colors: Buffer | null };

/**
 * The cells of a result. It does not project centres and sizes as the layers of deck.gl do: whoever rounds each hexagon
 * for itself gets thin gaps and seams. The graphics card is not asked for the hexagon under the pointer either,
 * `HexagonIndex` calculates it.
 */
export class HexagonLayer extends Layer<Required<OwnProps>> {
  static override layerName = 'HexagonLayer';
  static override defaultProps: DefaultProps<HexagonLayerProps> = {
    centres: { type: 'object', value: new Int32Array(), compare: false },
    level: 0,
    colors: { type: 'object', value: new Uint8Array(), compare: false },
    highlighted: { type: 'object', value: null, compare: true },
    highlightColors: {
      type: 'object',
      value: [
        [255, 255, 255],
        [0, 0, 0],
      ],
      compare: 2,
    },
  };

  declare state: State;

  override initializeState(): void {
    const model = new Model(this.context.device, {
      ...super.getShaders({ vs: vertexShader, fs: fragmentShader, modules: [hexagonsModule] }),
      id: this.props.id,
      topology: 'triangle-strip',
      vertexCount: CORNERS.length,
      isInstanced: true,
      bufferLayout: [
        { name: 'centre', format: 'sint32x2', stepMode: 'instance' },
        { name: 'color', format: 'unorm8x4', stepMode: 'instance' },
      ],
    });
    this.state = { model, centres: null, colors: null };
  }

  override updateState({ props, oldProps }: UpdateParameters<this>): void {
    if (props.centres !== oldProps.centres) this.upload('centres', 'centre', props.centres);
    if (props.colors !== oldProps.colors) this.upload('colors', 'color', props.colors);
  }

  override finalizeState(context: LayerContext): void {
    super.finalizeState(context);
    this.state.centres?.destroy();
    this.state.colors?.destroy();
  }

  override draw(options: LayerDrawOptions): void {
    const { model } = this.state;
    const { centres, level, opacity, highlighted, highlightColors } = this.props;
    const [outerColor, innerColor] = highlightColors.map((color) => [
      ...color.map((value) => value / 255),
      1,
    ]);
    if (centres.length === 0) return;
    // Positions count from a place in the middle of the map, because 32 bits are too few for the whole world.
    const { viewport } = options.shaderModuleProps.project;
    const [stepX, stepY] = rasterStep(level);
    const anchor = [
      Math.round(viewport.center[0]! / stepX),
      Math.round((viewport.center[1]! - WORLD / 2) / stepY),
    ] as const;
    model.shaderInputs.setProps({
      hexagons: {
        matrix: movedTo(viewport.viewProjectionMatrix, anchor[0] * stepX, anchor[1] * stepY + WORLD / 2),
        outerColor,
        innerColor,
        rasterStep: [stepX, stepY],
        anchor,
        highlighted: highlighted ?? [NOWHERE, NOWHERE],
        opacity,
      },
    });
    model.setInstanceCount(centres.length / 2);
    const drawOptions = this.getModelDrawOptions(model, options);
    model.draw(options.renderPass, {
      ...drawOptions,
      // They lie on the ground, in the order of the layers.
      pipelineParameters: {
        ...drawOptions?.pipelineParameters,
        ...{ depthCompare: 'always', depthWriteEnabled: false },
      },
    });
  }

  private upload(name: 'centres' | 'colors', attribute: string, data: Int32Array | Uint8Array): void {
    const { state } = this;
    const old = state[name];
    if (old && old.byteLength === data.byteLength) return old.write(data);
    old?.destroy();
    state[name] = null;
    if (data.length === 0) return;
    const buffer = this.context.device.createBuffer({ data, usage: Buffer.VERTEX | Buffer.COPY_DST });
    state.model.setAttributes({ [attribute]: buffer });
    state[name] = buffer;
  }
}

/** The matrix for positions that count from (x, y). Calculated with 64 bits, which the graphics card does not have. */
function movedTo(matrix: readonly number[], x: number, y: number): number[] {
  const moved = [...matrix];
  for (let row = 0; row < 4; row++) moved[12 + row]! += matrix[row]! * x + matrix[4 + row]! * y;
  return moved;
}
