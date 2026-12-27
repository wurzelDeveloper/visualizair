// Custom deck.gl layer: one 4-vertex quad per segment, fed by raw per-vertex buffers (no attribute generation).
// v2: the day is split into chunks (flights grouped by start time) and only chunks that overlap the time window are drawn;
// a small texture holds colour and visibility per flight (alpha 0 = hidden); zScale 0 = flat 2D, >0 = 3D with exaggeration.
// Per vertex: position 3xf32 (lon, lat, alt m), time f32, altitude f32 (ft), meta u32 = flightId<<8 | last<<7 | category.
const {Layer, project32, picking} = globalThis.deck;
const {Model, Geometry} = globalThis.luma;
const ubo = `layout(std140) uniform trackUniforms {
  vec4 filterRange;
  vec4 color;
  float widthPixels;
  float zScale;
  highp int catMask;
} track;
`;
const tex = 'uniform highp sampler2D flightTexture;\n';
const trackUniforms = {name: 'track', vs: ubo + tex, fs: ubo,
  uniformTypes: {filterRange: 'vec4<f32>', color: 'vec4<f32>', widthPixels: 'f32', zScale: 'f32', catMask: 'i32'}};
const vs = `#version 300 es
#define SHADER_NAME track-layer-vertex
in vec3 positions;
in vec3 p0;
in vec3 p1;
in float t0;
in float t1;
in float alt0;
in float alt1;
in uint meta;
out vec4 vColor;
bool keep(float t, float a) { return t >= track.filterRange.x && t <= track.filterRange.y && a >= track.filterRange.z && a <= track.filterRange.w; }
void main(void) {
  uint cat = meta & 127u;
  if ((meta & 128u) != 0u || ((uint(track.catMask) >> cat) & 1u) == 0u || !keep(t0, alt0) || !keep(t1, alt1)) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return;
  }
  uint fid = meta >> 8u;
  vec4 style = texelFetch(flightTexture, ivec2(int(fid & 1023u), int(fid >> 10u)), 0);
  if (style.a == 0.0) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  geometry.worldPosition = p0;
  geometry.worldPositionAlt = p1;
  geometry.pickingColor = picking_getPickingColorFromIndex(meta >> 8u);
  vec4 a = project_position_to_clipspace(vec3(p0.xy, p0.z * track.zScale), vec3(0.0), vec3(0.0));
  vec4 b = project_position_to_clipspace(vec3(p1.xy, p1.z * track.zScale), vec3(0.0), vec3(0.0));
  vec2 d = (b.xy / b.w - a.xy / a.w) * project.viewportSize;
  float l = length(d);
  vec2 n = l > 1e-6 ? vec2(-d.y, d.x) / l : vec2(0.0, 1.0);
  vec4 p = positions.x < 0.5 ? a : b;
  DECKGL_FILTER_GL_POSITION(p, geometry);
  gl_Position = p + vec4(project_pixel_size_to_clipspace(n * positions.y * 0.5 * track.widthPixels), 0.0, 0.0);
  vColor = vec4(style.rgb, track.color.a * layer.opacity);
  DECKGL_FILTER_COLOR(vColor, geometry);
}`;
const fs = `#version 300 es
#define SHADER_NAME track-layer-fragment
precision highp float;
in vec4 vColor;
out vec4 fragColor;
void main(void) { fragColor = vColor; DECKGL_FILTER_COLOR(fragColor, geometry); }`;

export class TrackLayer extends Layer {
  getShaders() { return super.getShaders({vs, fs, modules: [project32, picking, trackUniforms]}); }
  initializeState() {
    const {device} = this.context;
    const {chunks, flightStyle} = this.props;
    const pair = (name, stride, format, a0, a1) => ({name, byteStride: stride, stepMode: 'instance',
      attributes: [{attribute: a0, format, byteOffset: 0}, ...(a1 ? [{attribute: a1, format, byteOffset: stride}] : [])]});
    const height = flightStyle.length / 4096;
    this.state.texture = device.createTexture({id: 'flight-style', width: 1024, height, format: 'rgba8unorm', data: flightStyle,
      sampler: {minFilter: 'nearest', magFilter: 'nearest', addressModeU: 'clamp-to-edge', addressModeV: 'clamp-to-edge'}});
    const geometry = new Geometry({topology: 'triangle-strip',
      attributes: {positions: {size: 3, value: new Float32Array([0, -1, 0, 0, 1, 0, 1, -1, 0, 1, 1, 0])}}});
    this.state.chunks = chunks.map((t, k) => {
      const mk = (id, data) => device.createBuffer({id: `${id}-${k}`, data, usage: 0x20 | 0x08}); // VERTEX | COPY_DST
      const b = {pos: mk('pos', t.xyz), time: mk('time', t.ts), alt: mk('alt', t.alt), metaBuf: mk('meta', t.meta)};
      const model = new Model(device, {
        ...this.getShaders(), id: `${this.props.id}-${k}`, isInstanced: true, instanceCount: t.nv - 1,
        bufferLayout: [pair('pos', 12, 'float32x3', 'p0', 'p1'), pair('time', 4, 'float32', 't0', 't1'),
          pair('alt', 4, 'float32', 'alt0', 'alt1'), pair('metaBuf', 4, 'uint32', 'meta')],
        attributes: b, geometry});
      return {model, buffers: b, tMin: t.tMin, tMax: t.tMax, nv: t.nv};
    });
  }
  updateState({props, oldProps}) {
    if (oldProps.flightStyle && props.flightStyle !== oldProps.flightStyle) this.state.texture.writeData(props.flightStyle);
  }
  getModels() { return (this.state.chunks || []).map(c => c.model); }
  getNumInstances() { return (this.props.chunks || []).reduce((a, c) => a + c.nv - 1, 0); }
  draw() {
    const {range, cats, color, width} = this.props;
    let catMask = 0; for (const c of cats) catMask |= 1 << c;
    this.state.drawn = 0;
    for (const c of this.state.chunks) {
      if (c.tMax < range[0][0] || c.tMin > range[0][1]) continue;
      c.model.shaderInputs.setProps({track: {filterRange: [...range[0], ...range[1]], color: color.map(v => v / 255), widthPixels: width,
        zScale: this.props.zScale, catMask, flightTexture: this.state.texture}});
      c.model.draw(this.context.renderPass);
      this.state.drawn += c.nv;
    }
  }
  finalizeState(ctx) { super.finalizeState(ctx); this.state.texture?.destroy(); for (const c of this.state.chunks || []) { c.model.destroy(); for (const b of Object.values(c.buffers)) b.destroy(); } }
}
TrackLayer.layerName = 'TrackLayer';
TrackLayer.defaultProps = {chunks: {type: 'object', value: null, compare: false}, flightStyle: {type: 'object', value: null, compare: false}, zScale: 0, range: {type: 'object', value: null, compare: true},
  cats: {type: 'object', value: null, compare: true}, color: {type: 'object', value: null, compare: false}, width: 1.5};
