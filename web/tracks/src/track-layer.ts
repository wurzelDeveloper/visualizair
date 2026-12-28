import {
  Layer,
  picking,
  project32,
  type DefaultProps,
  type LayerContext,
  type LayerDrawOptions,
  type LayerProps,
  type UpdateParameters,
} from '@deck.gl/core';
import { Buffer, type Texture } from '@luma.gl/core';
import { Model } from '@luma.gl/engine';
import type { TrackChunk } from './chunk.ts';
import { CHUNK_LAYOUT, GpuChunk } from './gpu-chunk.ts';
import { ALTITUDE_SLACK, MARKER_BYTES, Markers, TIME_SLACK } from './markers.ts';
import { spansIn } from './spans.ts';
import {
  lineFragmentShader,
  lineVertexShader,
  markerFragmentShader,
  markerVertexShader,
  RAMP_BY,
  RAMP_COLORS,
  TEXTURE_WIDTH,
  trackModule,
  type TrackUniforms,
} from './shaders.ts';

type Rgb = [number, number, number];

/** A scale of 256 colours for a value along the track. */
export interface TrackRamp {
  by: keyof typeof RAMP_BY;
  /** 256 RGBA colours. */
  colors: Uint8Array;
  /** Metres, metres per second, or seconds since 1970. */
  domain: [number, number];
  log: boolean;
  missing: Rgb;
}

interface OwnProps {
  chunks?: TrackChunk[];
  flightColors?: Uint8Array | null;
  color?: Rgb | null;
  ramp?: TrackRamp | null;
  timeWindow?: [start: number, end: number] | null;
  periods?: Float64Array | null;
  altitude?: [min: number | null, max: number | null];
  width?: number;
  altitudeScale?: number;
  cursor?: number | null;
  markerSize?: number;
  markerColor?: Rgb | null;
  markerOutline?: Rgb;
  markerOpacity?: number;
  casingWidth?: number;
  casingColor?: Rgb;
}
export type TrackLayerProps = OwnProps & LayerProps;

const EVERYTHING: [number, number] = [-Infinity, Infinity];
/** Larger than every value, but still far from the limits of 32 bits. */
const HUGE = 1e12;

type State = {
  lines: Model;
  chunks: Map<TrackChunk, GpuChunk>;
  arrows: Model;
  arrowBuffer: Buffer | null;
  markers: Markers;
  flightTexture: Texture;
  rampTexture: Texture;
  reportLoss: () => void;
};

type Uniforms = TrackUniforms & Pick<State, 'flightTexture' | 'rampTexture'>;

export class TrackLayer extends Layer<Required<OwnProps>> {
  static override layerName = 'TrackLayer';
  static override defaultProps: DefaultProps<TrackLayerProps> = {
    chunks: { type: 'array', value: [], compare: false },
    flightColors: { type: 'object', value: null, compare: false },
    color: { type: 'object', value: null, compare: true },
    ramp: { type: 'object', value: null, compare: false },
    timeWindow: { type: 'object', value: null, compare: true },
    periods: { type: 'object', value: null, compare: false },
    altitude: { type: 'object', value: [null, null], compare: true },
    width: 1.5,
    altitudeScale: 0,
    cursor: { type: 'object', value: null, compare: false },
    markerSize: 14,
    markerColor: { type: 'object', value: null, compare: true },
    markerOutline: { type: 'object', value: [0, 0, 0], compare: true },
    markerOpacity: 1,
    casingWidth: 0,
    casingColor: { type: 'object', value: [0, 0, 0], compare: true },
  };

  declare state: State;

  override initializeState(): void {
    const modules = [project32, picking, trackModule];
    const common = { topology: 'triangle-strip', vertexCount: 4, isInstanced: true } as const;
    const lines = new Model(this.context.device, {
      ...super.getShaders({
        vs: lineVertexShader,
        fs: lineFragmentShader,
        modules,
      }),
      ...common,
      id: `${this.props.id}-lines`,
      bufferLayout: CHUNK_LAYOUT,
    });
    const arrows = new Model(this.context.device, {
      ...super.getShaders({ vs: markerVertexShader, fs: markerFragmentShader, modules }),
      ...common,
      id: `${this.props.id}-arrows`,
      bufferLayout: [
        {
          name: 'markers',
          byteStride: MARKER_BYTES,
          stepMode: 'instance',
          attributes: [
            { attribute: 'position', format: 'float32x2', byteOffset: 0 },
            { attribute: 'altitude', format: 'float32', byteOffset: 8 },
            { attribute: 'heading', format: 'float32', byteOffset: 12 },
            { attribute: 'value', format: 'float32', byteOffset: 16 },
            { attribute: 'flight', format: 'uint32', byteOffset: 20 },
          ],
        },
      ],
    });
    this.state = {
      lines,
      chunks: new Map(),
      arrows,
      arrowBuffer: null,
      markers: new Markers(),
      flightTexture: this.createTexture(TEXTURE_WIDTH, new Uint8Array(4 * TEXTURE_WIDTH)),
      rampTexture: this.createTexture(RAMP_COLORS, new Uint8Array(4 * RAMP_COLORS)),
      // After a crash of the graphics driver the buffers are gone, and only a new map can bring the picture back.
      // `device.lost` of luma.gl would say so too, but not when the canvas belongs to MapLibre.
      reportLoss: () => this.getCurrentLayer()?.raiseError(new Error('WebGL context lost'), 'drawing tracks'),
    };
    this.context.device
      .getDefaultCanvasContext()
      .canvas.addEventListener('webglcontextlost', this.state.reportLoss);
  }

  override updateState({ props, oldProps }: UpdateParameters<this>): void {
    const { state } = this;
    if (props.chunks !== oldProps.chunks) this.updateChunks(props.chunks);
    if (props.flightColors && props.flightColors !== oldProps.flightColors) {
      state.flightTexture = this.updateTexture(state.flightTexture, props.flightColors);
    }
    if (props.ramp && props.ramp.colors !== oldProps.ramp?.colors) {
      state.rampTexture = this.updateTexture(state.rampTexture, props.ramp.colors);
    }
    const changed = (
      ['chunks', 'flightColors', 'color', 'ramp', 'altitude', 'cursor', 'periods'] as const
    ).some((name) => props[name] !== oldProps[name]);
    if (changed) this.updateMarkers();
  }

  override finalizeState(context: LayerContext): void {
    super.finalizeState(context);
    context.device
      .getDefaultCanvasContext()
      .canvas.removeEventListener('webglcontextlost', this.state.reportLoss);
    for (const chunk of this.state.chunks.values()) chunk.destroy();
    this.state.arrowBuffer?.destroy();
    this.state.flightTexture.destroy();
    this.state.rampTexture.destroy();
  }

  override getModels(): Model[] {
    return this.state.lines ? [this.state.lines, this.state.arrows] : [];
  }

  override draw(options: LayerDrawOptions): void {
    const { props } = this;
    const { project } = options.shaderModuleProps;
    // deck.gl calls this for one copy of the world after the other. The first call draws all of them, because a flight
    // goes on in the next copy at the 180th meridian, where the casing of one would cover the line of the other.
    const copies = this.context.viewport.subViewports ?? [project.viewport];
    if (project.viewport !== copies[0]) return;
    const inEveryCopy = (draw: () => void) => {
      for (const viewport of copies) {
        this.setShaderModuleProps({ project: { ...project, viewport } });
        draw();
      }
    };
    const uniforms = this.uniforms(project.devicePixelRatio);
    if (props.casingWidth > 0) {
      const width = uniforms.width * (1 + (2 * props.casingWidth) / props.width);
      // Without a common colour the table of flight colours still decides which flights there are.
      const fixedColor = shaderColor(props.casingColor, props.color ? 1 : 0.5);
      inEveryCopy(() => this.drawLines(options, { ...uniforms, width, fixedColor }));
    }
    inEveryCopy(() => this.drawLines(options, uniforms));
    inEveryCopy(() => this.drawMarkers(options, uniforms));
  }

  private drawLines(options: LayerDrawOptions, uniforms: Uniforms): void {
    const { lines, chunks } = this.state;
    const { timeWindow, periods, ramp } = this.props;
    const wanted = timeWindow ?? EVERYTHING;
    const drawOptions = this.drawOptions(lines, options);
    const own = lines.vertexArray;
    lines.shaderInputs.setProps({ track: uniforms });
    for (const { chunk, vertexArray } of chunks.values()) {
      const first = chunk.epoch + chunk.timeMin - TIME_SLACK;
      const last = chunk.epoch + chunk.timeMax + TIME_SLACK;
      const timeOrigin = ramp?.by === 'time' ? ramp.domain[0] - chunk.epoch : 0;
      // Usually one: the time window. With recurring times the chunk is drawn once for each span that it touches, so each
      // line is cut at every limit, however many there are, and without them the shader has nothing more to do.
      for (const [start, end] of spansIn(wanted, periods, first, last)) {
        // Each chunk counts from its own epoch, because 32 bits are too few for seconds since 1970.
        const chunkWindow = [
          Math.max(start - chunk.epoch - TIME_SLACK, -HUGE),
          Math.min(end - chunk.epoch + TIME_SLACK, HUGE),
        ] as const;
        lines.shaderInputs.setProps({ track: { timeWindow: chunkWindow, timeOrigin } });
        lines.vertexArray = vertexArray;
        lines.setInstanceCount(chunk.length);
        lines.draw(options.renderPass, drawOptions);
      }
    }
    lines.vertexArray = own;
  }

  private drawMarkers(options: LayerDrawOptions, uniforms: Uniforms): void {
    const { arrows, markers } = this.state;
    if (this.props.cursor === null || markers.count === 0) return;
    arrows.shaderInputs.setProps({ track: uniforms });
    arrows.setInstanceCount(markers.count);
    arrows.draw(options.renderPass, this.drawOptions(arrows, options));
  }

  /** Depth settings of the caller win; without them, lines are drawn in the order of the data. */
  private drawOptions(model: Model, options: LayerDrawOptions) {
    const drawOptions = this.getModelDrawOptions(model, options);
    const { depthCompare = 'always', depthWriteEnabled = false } = this.props.parameters;
    return {
      ...drawOptions,
      pipelineParameters: { ...drawOptions?.pipelineParameters, depthCompare, depthWriteEnabled },
    };
  }

  private uniforms(pixelRatio: number): Uniforms {
    const { props, state } = this;
    const { ramp } = props;
    const [low, high] = props.altitude;
    const [from, to] = (ramp?.domain ?? [0, 1]).map((value) => (ramp?.log ? Math.log(value) : value)) as [
      number,
      number,
    ];
    return {
      timeWindow: [0, 0],
      altitudes: [(low ?? -HUGE) - ALTITUDE_SLACK, (high ?? HUGE) + ALTITUDE_SLACK],
      ramp: [ramp?.by === 'time' ? 0 : from, 1 / (to - from), ramp?.log ? 1 : 0, 0],
      missingColor: shaderColor(ramp?.missing ?? [0, 0, 0]),
      fixedColor: shaderColor(props.color),
      markerColor: shaderColor(props.markerColor),
      outlineColor: shaderColor(props.markerOutline),
      timeOrigin: 0,
      width: props.width * pixelRatio,
      opacity: props.opacity,
      altitudeScale: props.altitudeScale,
      altitudeLimited: low === null && high === null ? 0 : 1,
      rampBy: ramp ? RAMP_BY[ramp.by] : 0,
      markerSize: props.markerSize * pixelRatio,
      markerOpacity: props.markerOpacity,
      // Gaps in the joints only show in a wide line on a casing.
      rounded: props.casingWidth > 0 ? 1 : 0,
      flightTexture: state.flightTexture,
      rampTexture: state.rampTexture,
    };
  }

  private updateMarkers(): void {
    const { markers, arrows, arrowBuffer } = this.state;
    const { cursor, periods, chunks, altitude, ramp, color, flightColors } = this.props;
    if (cursor === null) return;
    const isLeftOut = periods !== null && spansIn([cursor, cursor], periods, cursor, cursor).length === 0;
    markers.update(isLeftOut ? [] : chunks, {
      cursor,
      altitude,
      colorBy: ramp?.by ?? null,
      timeOrigin: ramp?.domain[0] ?? 0,
      isVisible: (flight) => color !== null || (flightColors?.[4 * flight + 3] ?? 0) > 0,
    });
    const { data } = markers;
    if (data.length === 0) return;
    if (arrowBuffer && arrowBuffer.byteLength >= data.byteLength) return arrowBuffer.write(data);
    arrowBuffer?.destroy();
    const buffer = this.context.device.createBuffer({
      byteLength: 2 * data.byteLength,
      usage: Buffer.VERTEX | Buffer.COPY_DST,
    });
    buffer.write(data);
    arrows.setAttributes({ markers: buffer });
    this.state.arrowBuffer = buffer;
  }

  private updateChunks(chunks: TrackChunk[]): void {
    const { lines, chunks: old } = this.state;
    const current = new Map<TrackChunk, GpuChunk>();
    for (const chunk of chunks) {
      if (chunk.length === 0 || current.has(chunk)) continue;
      current.set(chunk, old.get(chunk) ?? new GpuChunk(this.context.device, lines, chunk));
    }
    for (const [chunk, onCard] of old) if (!current.has(chunk)) onCard.destroy();
    this.state.chunks = current;
  }

  /** Writes RGBA colours. The number of rows of a texture is fixed, so more flights need a new one. */
  private updateTexture(texture: Texture, colors: Uint8Array): Texture {
    if (colors.length === 4 * texture.width * texture.height) {
      texture.writeData(colors);
      return texture;
    }
    texture.destroy();
    return this.createTexture(texture.width, colors);
  }

  private createTexture(width: number, colors: Uint8Array): Texture {
    return this.context.device.createTexture({
      width,
      height: colors.length / (4 * width),
      format: 'rgba8unorm',
      data: colors,
      sampler: { minFilter: 'linear', magFilter: 'linear', addressModeU: 'clamp-to-edge' },
    });
  }
}

/** Alpha 0 stands for "no colour given". */
function shaderColor(color: Rgb | null, alpha = 1): number[] {
  return color ? [color[0] / 255, color[1] / 255, color[2] / 255, alpha] : [0, 0, 0, 0];
}
