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
import type { Areas } from './areas.ts';
import { type AirspaceLooks, airspaceModule, cameraUniforms, LookTextures } from './looks.ts';

interface OwnProps {
  areas?: Areas;
  looks?: AirspaceLooks;
  altitudeScale?: number;
}
export type AreaLayerProps = OwnProps & LayerProps;

const vertexShader = /* glsl */ `#version 300 es
#define SHADER_NAME airspace-area-vertex
precision highp float;
precision highp int;

in ivec2 corner;
in uint row;
out vec4 vColor;

void main(void) {
  Look look = airspace_look(int(row));
  vColor = vec4(look.color, look.fill);
  gl_Position = look.opacity * look.fill == 0.0
    ? vec4(2.0, 2.0, 2.0, 1.0)
    : airspace_clip(corner, look.heights.x);
}`;

const fragmentShader = /* glsl */ `#version 300 es
#define SHADER_NAME airspace-area-fragment
precision highp float;

in vec4 vColor;
out vec4 fragColor;

void main(void) {
  fragColor = vColor;
}`;

type State = {
  model: Model;
  corners: Buffer | null;
  rows: Buffer | null;
  triangles: Buffer | null;
  textures: LookTextures;
};

/** The areas of airspaces, at their lower limit. */
export class AirspaceAreaLayer extends Layer<Required<OwnProps>> {
  static override layerName = 'AirspaceAreaLayer';
  static override defaultProps: DefaultProps<AreaLayerProps> = {
    areas: {
      type: 'object',
      value: { corners: new Int32Array(), rows: new Uint32Array(), triangles: new Uint32Array() },
      compare: false,
    },
    looks: {
      type: 'object',
      value: { texels: new Uint8Array(), heights: new Float32Array() },
      compare: false,
    },
    altitudeScale: 0,
  };

  declare state: State;

  override initializeState(): void {
    const { device } = this.context;
    const model = new Model(device, {
      ...super.getShaders({ vs: vertexShader, fs: fragmentShader, modules: [airspaceModule] }),
      id: this.props.id,
      topology: 'triangle-list',
      bufferLayout: [
        { name: 'corner', format: 'sint32x2' },
        { name: 'row', format: 'uint32' },
      ],
    });
    const textures = new LookTextures(device);
    this.state = { model, corners: null, rows: null, triangles: null, textures };
  }

  override updateState({ props, oldProps }: UpdateParameters<this>): void {
    const { state } = this;
    if (props.areas !== oldProps.areas) this.upload(props.areas);
    if (props.looks !== oldProps.looks) state.textures.update(props.looks);
  }

  override finalizeState(context: LayerContext): void {
    super.finalizeState(context);
    this.release();
    this.state.textures.destroy();
  }

  override draw(options: LayerDrawOptions): void {
    const { model, textures } = this.state;
    const { areas, altitudeScale, opacity } = this.props;
    const { project } = options.shaderModuleProps;
    const { bindings } = textures;
    if (areas.triangles.length === 0 || !bindings) return;
    model.shaderInputs.setProps({
      airspace: {
        ...cameraUniforms(project.viewport, project.devicePixelRatio, altitudeScale),
        ...bindings,
        opacity,
      },
    });
    const drawOptions = this.getModelDrawOptions(model, options);
    model.draw(options.renderPass, {
      ...drawOptions,
      pipelineParameters: {
        ...drawOptions?.pipelineParameters,
        ...{ depthCompare: 'always', depthWriteEnabled: false },
      },
    });
  }

  private upload({ corners, rows, triangles }: Areas): void {
    this.release();
    if (triangles.length === 0) return;
    const { state } = this;
    const { device } = this.context;
    state.corners = device.createBuffer({ data: corners, usage: Buffer.VERTEX });
    state.rows = device.createBuffer({ data: rows, usage: Buffer.VERTEX });
    state.triangles = device.createBuffer({ data: triangles, usage: Buffer.INDEX, indexType: 'uint32' });
    state.model.setAttributes({ corner: state.corners, row: state.rows });
    state.model.setIndexBuffer(state.triangles);
    state.model.setVertexCount(triangles.length);
  }

  private release(): void {
    const { state } = this;
    for (const name of ['corners', 'rows', 'triangles'] as const) {
      state[name]?.destroy();
      state[name] = null;
    }
  }
}
