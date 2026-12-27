// Custom deck.gl layer: one 4-vertex quad per segment, fed by raw per-vertex buffers (no attribute generation).
// Per vertex: position 3xf32 (lon, lat, alt m), time f32, altitude f32 (ft), meta u32 = flightId<<8 | last<<7 | category.
const {Layer, project32, picking} = globalThis.deck;
const {Model, Geometry} = globalThis.luma;
const ubo = `layout(std140) uniform trackUniforms {
  vec4 filterRange;
  vec4 color;
  float widthPixels;
  highp int catMask;
} track;
`;
const trackUniforms = {name: 'track', vs: ubo, fs: ubo,
  uniformTypes: {filterRange: 'vec4<f32>', color: 'vec4<f32>', widthPixels: 'f32', catMask: 'i32'}};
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
  geometry.worldPosition = p0;
  geometry.worldPositionAlt = p1;
  geometry.pickingColor = picking_getPickingColorFromIndex(meta >> 8u);
  vec4 a = project_position_to_clipspace(p0, vec3(0.0), vec3(0.0));
  vec4 b = project_position_to_clipspace(p1, vec3(0.0), vec3(0.0));
  vec2 d = (b.xy / b.w - a.xy / a.w) * project.viewportSize;
  float l = length(d);
  vec2 n = l > 1e-6 ? vec2(-d.y, d.x) / l : vec2(0.0, 1.0);
  vec4 p = positions.x < 0.5 ? a : b;
  DECKGL_FILTER_GL_POSITION(p, geometry);
  gl_Position = p + vec4(project_pixel_size_to_clipspace(n * positions.y * 0.5 * track.widthPixels), 0.0, 0.0);
  vColor = vec4(track.color.rgb, track.color.a * layer.opacity);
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
    const {device} = this.context, {track: t} = this.props;
    const mk = (id, data) => device.createBuffer({id, data, usage: 0x20 | 0x08}); // VERTEX | COPY_DST
    const b = this.state.buffers = {pos: mk('pos', t.xyz), time: mk('time', t.ts), alt: mk('alt', t.alt), meta: mk('meta', t.meta)};
    const pair = (name, stride, format, a0, a1) => ({name, byteStride: stride, stepMode: 'instance',
      attributes: [{attribute: a0, format, byteOffset: 0}, ...(a1 ? [{attribute: a1, format, byteOffset: stride}] : [])]});
    this.state.model = new Model(device, {
      ...this.getShaders(), id: this.props.id, isInstanced: true, instanceCount: t.nv - 1,
      bufferLayout: [pair('pos', 12, 'float32x3', 'p0', 'p1'), pair('time', 4, 'float32', 't0', 't1'),
        pair('alt', 4, 'float32', 'alt0', 'alt1'), pair('metaBuf', 4, 'uint32', 'meta')],
      attributes: {pos: b.pos, time: b.time, alt: b.alt, metaBuf: b.meta},
      geometry: new Geometry({topology: 'triangle-strip',
        attributes: {positions: {size: 3, value: new Float32Array([0, -1, 0, 0, 1, 0, 1, -1, 0, 1, 1, 0])}}})
    });
  }
  getNumInstances() { return this.props.track ? this.props.track.nv - 1 : 0; }
  draw() {
    const {range, cats, color, width} = this.props;
    let catMask = 0; for (const c of cats) catMask |= 1 << c;
    const m = this.state.model;
    m.shaderInputs.setProps({track: {filterRange: [...range[0], ...range[1]], color: color.map(c => c / 255), widthPixels: width, catMask}});
    m.draw(this.context.renderPass);
  }
  finalizeState(ctx) { super.finalizeState(ctx); for (const b of Object.values(this.state.buffers || {})) b.destroy(); }
}
TrackLayer.layerName = 'TrackLayer';
TrackLayer.defaultProps = {track: {type: 'object', value: null, compare: false}, range: {type: 'object', value: null, compare: true},
  cats: {type: 'object', value: null, compare: true}, color: {type: 'object', value: null, compare: false}, width: 1.5};
