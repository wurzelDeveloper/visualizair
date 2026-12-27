// Raw WebGL2 track renderer. No library.
//
// Variants
//   line   native GL lines, 1 device px: one drawElements(LINE_STRIP) over a Uint32 index buffer with
//          primitive restart (0xFFFFFFFF) between flights. 1 vertex-shader run per vertex.
//   quad   wide lines: one drawArraysInstanced(TRIANGLE_STRIP, 4 vertices) with one instance per segment.
//          The same vertex buffers are bound twice (offset 0 and offset +1 vertex) so that an instance sees both
//          end points; no index buffer and no expanded geometry. 4 vertex-shader runs per segment.
//   linei  native 1 px lines drawn as instanced LINES (2 vertices per instance, same buffers as quad, no index buffer).
//
// Per-vertex data on the GPU (21 bytes per vertex, +4 for the index buffer of "line"):
//   position  3 x float32  lon deg, lat deg, altitude m (the Arrow buffer as it is; z is not used in the 2D shader)
//   time      float32      seconds since day origin
//   altitude  float32      barometric feet
//   flag      uint8        bits 0..2 category, bit 7 "last vertex of its flight"
//
// Projection: Web Mercator in the vertex shader, relative to the view centre. The centre is passed as a float32 pair
// (high, low) so that (lon - hi) - lo is exact to float32 input resolution, and the Mercator y difference is computed
// with atanh((sin a - sin b) / (1 - sin a sin b)) written in terms of the latitude difference, so nothing large is
// ever subtracted from something large. The matrix then only has to map centre-relative radians to clip space.
//
// Filtering: uniforms (time range, altitude range, category bit mask).
//   line:  a vertex that fails is moved to z = 1e20; a segment with both ends out is clipped away before
//          rasterisation, a segment with one end out is clipped to a zero-length stub (fmode=clip), or the
//          fragment shader discards on an interpolated keep flag (fmode=discard).
//   quad/linei: an instance is drawn only if both end points pass, else all its vertices go to one point outside
//          the clip volume (degenerate, nothing rasterised).

const GLSL_COMMON = `
uniform mat4 u_matrix;      // centre-relative Mercator radians -> clip space
uniform vec4 u_center;      // lon hi, lat hi, lon lo, lat lo (degrees)
uniform vec2 u_sc0;         // sin, cos of the centre latitude
uniform vec4 u_filter;      // t0, t1, alt0, alt1
uniform uint u_catMask;
vec2 relMerc(vec2 ll) {
  vec2 d = (ll - u_center.xy) - u_center.zw;
  float h = 0.5 * radians(d.y);
  // sin and cos as polynomials (good to 1e-8 for |h| < 0.8, i.e. 90 degrees of latitude difference): the GPU
  // built-ins are not accurate enough here (measured on Intel/Mesa: about 1e-5 absolute).
  float h2 = h * h;
  float sh = h * (1.0 + h2 * (-1.0 / 6.0 + h2 * (1.0 / 120.0 + h2 * (-1.0 / 5040.0 + h2 * (1.0 / 362880.0)))));
  float ch = 1.0 + h2 * (-0.5 + h2 * (1.0 / 24.0 + h2 * (-1.0 / 720.0 + h2 * (1.0 / 40320.0 + h2 * (-1.0 / 3628800.0)))));
  float num = 2.0 * (u_sc0.y * ch - u_sc0.x * sh) * sh;                       // sin(lat) - sin(lat0)
  float sphi = u_sc0.x * (ch * ch - sh * sh) + u_sc0.y * 2.0 * sh * ch;       // sin(lat)
  float q = num / (1.0 - sphi * u_sc0.x);
  float q2 = q * q;
  float dy = abs(q) < 0.06 ? q * (1.0 + q2 * (1.0 / 3.0 + q2 * (0.2 + q2 * (1.0 / 7.0))))
                           : 0.5 * log((1.0 + q) / (1.0 - q));               // atanh(q)
  return vec2(radians(d.x), dy);
}
bool keepV(float t, float alt, uint flag) {
  return t >= u_filter.x && t <= u_filter.y && alt >= u_filter.z && alt <= u_filter.w
      && ((u_catMask >> (flag & 7u)) & 1u) == 1u;
}
`;

function vsLine(o) {
  return `#version 300 es
precision highp float;
precision highp int;
layout(location=0) in vec3 a_pos;
layout(location=1) in float a_t;
layout(location=2) in float a_alt;
layout(location=3) in uint a_flag;
${GLSL_COMMON}
${o.pick ? 'flat out uint v_id;' : ''}
${o.discard ? 'out float v_keep;' : ''}
void main() {
  bool k = keepV(a_t, a_alt, a_flag);
  ${o.pick ? 'v_id = uint(gl_VertexID) + 1u;' : ''}
  ${o.discard ? `v_keep = k ? 1.0 : 0.0;
  gl_Position = u_matrix * vec4(relMerc(a_pos.xy), 0.0, 1.0);`
    : `if (!k) { gl_Position = vec4(0.0, 0.0, 1e20, 1.0); return; }
  gl_Position = u_matrix * vec4(relMerc(a_pos.xy), 0.0, 1.0);`}
}`;
}

function vsSeg(o) {
  // o.wide: 4-vertex quad; else 2-vertex line
  return `#version 300 es
precision highp float;
precision highp int;
layout(location=0) in vec3 a_p0;
layout(location=1) in vec3 a_p1;
layout(location=2) in float a_t0;
layout(location=3) in float a_t1;
layout(location=4) in float a_alt0;
layout(location=5) in float a_alt1;
layout(location=6) in uint a_flag0;
uniform vec2 u_half;        // half the viewport in device px
uniform float u_width;      // line width in device px
uniform uint u_base;        // first instance's vertex number (for picking with a shifted range)
${GLSL_COMMON}
${o.pick ? 'flat out uint v_id;' : ''}
void main() {
  bool vis = (a_flag0 & 128u) == 0u && keepV(a_t0, a_alt0, a_flag0) && keepV(a_t1, a_alt1, a_flag0);
  ${o.pick ? 'v_id = u_base + uint(gl_InstanceID) + 1u;' : ''}
  if (!vis) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  ${o.wide ? `
  vec4 c0 = u_matrix * vec4(relMerc(a_p0.xy), 0.0, 1.0);
  vec4 c1 = u_matrix * vec4(relMerc(a_p1.xy), 0.0, 1.0);
  vec2 d = (c1.xy / c1.w - c0.xy / c0.w) * u_half;
  float l = length(d);
  vec2 n = l > 1e-6 ? vec2(-d.y, d.x) / l : vec2(0.0, 1.0);
  float side = float(gl_VertexID & 1) * 2.0 - 1.0;
  vec4 c = gl_VertexID < 2 ? c0 : c1;
  c.xy += n * (side * 0.5 * u_width) / u_half * c.w;
  gl_Position = c;` : `
  gl_Position = u_matrix * vec4(relMerc(gl_VertexID == 0 ? a_p0.xy : a_p1.xy), 0.0, 1.0);`}
}`;
}

function fs(o) {
  if (o.pick) return `#version 300 es
precision highp float;
precision highp int;
flat in uint v_id;
out uint o_id;
void main() { o_id = v_id; }`;
  return `#version 300 es
precision highp float;
uniform vec4 u_color;
${o.discard ? 'in float v_keep;' : ''}
out vec4 o_color;
void main() {
  ${o.discard ? 'if (v_keep < 0.999) discard;' : ''}
  o_color = u_color;
}`;
}

const UNIFORMS = ['u_matrix', 'u_center', 'u_sc0', 'u_filter', 'u_catMask', 'u_color', 'u_half', 'u_width', 'u_base'];

export class GLTracks {
  // opts: variant 'line'|'quad'|'linei', width (device px), color [r,g,b,a 0..1], fmode 'clip'|'discard', cull bool
  constructor(gl, opts) {
    this.gl = gl;
    this.o = opts;
    this.px1 = new Uint8Array(4);
    this.bytes = {};
    this.ownsState = !opts.shared; // shared = drawing inside somebody else's (MapLibre's) context
  }

  compile() {
    const gl = this.gl, o = this.o;
    const mk = (vsrc, fsrc) => {
      const p = gl.createProgram();
      for (const [type, src] of [[gl.VERTEX_SHADER, vsrc], [gl.FRAGMENT_SHADER, fsrc]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, src);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('shader: ' + gl.getShaderInfoLog(s) + '\n' + src);
        gl.attachShader(p, s);
      }
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('link: ' + gl.getProgramInfoLog(p));
      const u = {};
      for (const n of UNIFORMS) u[n] = gl.getUniformLocation(p, n);
      return {p, u};
    };
    const discard = o.fmode === 'discard';
    if (o.variant === 'line') {
      this.prog = mk(vsLine({discard}), fs({discard}));
      this.progPick = mk(vsLine({pick: true}), fs({pick: true}));
    } else {
      const wide = o.variant === 'quad';
      this.prog = mk(vsSeg({wide}), fs({}));
      this.progPick = mk(vsSeg({wide, pick: true}), fs({pick: true}));
    }
  }

  static bufferBig(gl, target, view) {
    // One allocation, then 32 MB slices, so no single command carries hundreds of MB.
    const CH = 32 << 20;
    if (view.byteLength <= CH) { gl.bufferData(target, view, gl.STATIC_DRAW); return; }
    gl.bufferData(target, view.byteLength, gl.STATIC_DRAW);
    const bpe = view.BYTES_PER_ELEMENT, step = CH / bpe;
    for (let off = 0; off < view.length; off += step) {
      gl.bufferSubData(target, off * bpe, view, off, Math.min(step, view.length - off));
    }
  }

  // D: {nv, nFlights, xyz, ts, alt, flag, index?, vLong?, cull?}
  upload(D) {
    const gl = this.gl, o = this.o;
    this.D = D;
    const mkbuf = (target, view) => {
      const b = gl.createBuffer();
      gl.bindBuffer(target, b);
      GLTracks.bufferBig(gl, target, view);
      return b;
    };
    this.vao = gl.createVertexArray();
    gl.bindVertexArray(this.vao);
    this.bPos = mkbuf(gl.ARRAY_BUFFER, D.xyz);
    this.bT = mkbuf(gl.ARRAY_BUFFER, D.ts);
    this.bAlt = mkbuf(gl.ARRAY_BUFFER, D.alt);
    this.bFlag = mkbuf(gl.ARRAY_BUFFER, D.flag);
    this.bytes = {position: D.xyz.byteLength, time: D.ts.byteLength, altitude: D.alt.byteLength, flag: D.flag.byteLength, index: 0};
    if (o.variant === 'line') {
      gl.bindBuffer(gl.ARRAY_BUFFER, this.bPos); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 12, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.bT); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 1, gl.FLOAT, false, 4, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.bAlt); gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 1, gl.FLOAT, false, 4, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.bFlag); gl.enableVertexAttribArray(3); gl.vertexAttribIPointer(3, 1, gl.UNSIGNED_BYTE, 1, 0);
      this.bIdx = mkbuf(gl.ELEMENT_ARRAY_BUFFER, D.index);
      this.bytes.index = D.index.byteLength;
      this.nIdx = D.index.length;
    } else {
      for (let i = 0; i < 7; i++) { gl.enableVertexAttribArray(i); gl.vertexAttribDivisor(i, 1); }
      this.pointSeg(0);
    }
    gl.bindVertexArray(null);
    gl.bindBuffer(gl.ARRAY_BUFFER, null);
    this.bytes.total = Object.values(this.bytes).reduce((a, b) => a + b, 0);
    return this.bytes;
  }

  // Re-point the instanced attributes so that instance 0 is the segment starting at vertex `first`.
  pointSeg(first) {
    const gl = this.gl;
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bPos);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 12, 12 * first);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 12, 12 * (first + 1));
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bT);
    gl.vertexAttribPointer(2, 1, gl.FLOAT, false, 4, 4 * first);
    gl.vertexAttribPointer(3, 1, gl.FLOAT, false, 4, 4 * (first + 1));
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bAlt);
    gl.vertexAttribPointer(4, 1, gl.FLOAT, false, 4, 4 * first);
    gl.vertexAttribPointer(5, 1, gl.FLOAT, false, 4, 4 * (first + 1));
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bFlag);
    gl.vertexAttribIPointer(6, 1, gl.UNSIGNED_BYTE, 1, first);
    this.segFirst = first;
  }

  setUniforms(pr, view, st) {
    const gl = this.gl, u = pr.u;
    gl.useProgram(pr.p);
    gl.uniformMatrix4fv(u.u_matrix, false, view.matrix);
    const lonHi = Math.fround(view.center[0]), latHi = Math.fround(view.center[1]);
    gl.uniform4f(u.u_center, lonHi, latHi, view.center[0] - lonHi, view.center[1] - latHi);
    const phi = view.center[1] * Math.PI / 180;
    gl.uniform2f(u.u_sc0, Math.sin(phi), Math.cos(phi));
    gl.uniform4f(u.u_filter, st.range[0][0], st.range[0][1], st.range[1][0], st.range[1][1]);
    let mask = 0;
    for (const c of st.cats) mask |= 1 << c;
    gl.uniform1ui(u.u_catMask, mask);
    if (u.u_color) gl.uniform4fv(u.u_color, view.color || this.o.color);
    if (u.u_half) gl.uniform2f(u.u_half, view.size[0] / 2, view.size[1] / 2);
    if (u.u_width) gl.uniform1f(u.u_width, view.width || this.o.width);
    if (u.u_base) gl.uniform1ui(u.u_base, 0);
  }

  // Vertex ranges [a, b) to draw. With cull: the always-drawn block of long flights plus the flights whose
  // [t_start, t_end] can overlap the time window (flights are stored sorted by t_start).
  ranges(st) {
    const D = this.D;
    if (!this.o.cull || !D.cull) return [[0, D.nv]];
    const c = D.cull, t0 = st.range[0][0], t1 = st.range[0][1];
    const out = [];
    if (c.vLong > 0) out.push([0, c.vLong]);
    // first flight k (in the sorted block) with prefixMaxEnd[k] >= t0
    let lo = 0, hi = c.n;
    while (lo < hi) { const m = (lo + hi) >> 1; if (c.prefixMaxEnd[m] >= t0) hi = m; else lo = m + 1; }
    const kFirst = lo;
    // last flight with tStart <= t1
    lo = 0; hi = c.n;
    while (lo < hi) { const m = (lo + hi) >> 1; if (c.tStart[m] <= t1) lo = m + 1; else hi = m; }
    const kEnd = lo; // exclusive
    if (kEnd > kFirst) out.push([c.fOff[kFirst], c.fOff[kEnd]]);
    this.lastRangeVertices = out.reduce((a, r) => a + r[1] - r[0], 0);
    return out;
  }

  issue(pr, st) {
    const gl = this.gl, D = this.D, v = this.o.variant;
    gl.bindVertexArray(this.vao);
    let calls = 0;
    for (const [a, b] of this.ranges(st)) {
      if (b - a < 2) continue;
      if (v === 'line') {
        if (a === 0 && b === D.nv) gl.drawElements(gl.LINE_STRIP, this.nIdx, gl.UNSIGNED_INT, 0);
        else {
          // index position of vertex i of flight f is i + f; flights are whole inside a range
          const fa = D.flightOfVertex(a), fb = D.flightOfVertex(b - 1) + 1;
          gl.drawElements(gl.LINE_STRIP, (b + fb) - (a + fa), gl.UNSIGNED_INT, 4 * (a + fa));
        }
      } else {
        if (this.segFirst !== a) this.pointSeg(a);
        if (pr.u.u_base) gl.uniform1ui(pr.u.u_base, a);
        if (v === 'quad') gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, b - a - 1);
        else gl.drawArraysInstanced(gl.LINES, 0, 2, b - a - 1);
      }
      calls++;
    }
    gl.bindVertexArray(null);
    this.lastDrawCalls = calls;
  }

  // view: {matrix Float32Array(16), center [lon, lat], size [w, h] device px}; st: {range: [[t0,t1],[a0,a1]], cats: []}
  draw(view, st) {
    const gl = this.gl;
    if (this.ownsState) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, view.size[0], view.size[1]);
      const bg = this.o.background;
      gl.clearColor(bg[0], bg[1], bg[2], 1);
      gl.clear(gl.COLOR_BUFFER_BIT);
    }
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.STENCIL_TEST);
    gl.disable(gl.CULL_FACE);
    gl.depthMask(false);
    gl.enable(gl.BLEND);
    gl.blendEquation(gl.FUNC_ADD);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    if (this.skip) return; // floor measurement: clear (or basemap) only
    if (this.o.noraster) gl.enable(gl.RASTERIZER_DISCARD);
    this.setUniforms(this.prog, view, st);
    let q = null;
    if (this.timing && this.timerExt()) { q = gl.createQuery(); gl.beginQuery(this.tq.TIME_ELAPSED_EXT, q); }
    this.issue(this.prog, st);
    if (q) { gl.endQuery(this.tq.TIME_ELAPSED_EXT); this.pendingQ.push(q); }
    if (this.o.noraster) gl.disable(gl.RASTERIZER_DISCARD);
  }

  // GPU timer queries (EXT_disjoint_timer_query_webgl2): time the GPU itself reports for the track draw call(s).
  timerExt() {
    if (this.tq === undefined) { this.tq = this.gl.getExtension('EXT_disjoint_timer_query_webgl2') || null; this.pendingQ = []; this.timerResults = []; }
    return this.tq;
  }
  collectTimers() {
    const gl = this.gl;
    if (!this.tq) return 0;
    const disjoint = gl.getParameter(this.tq.GPU_DISJOINT_EXT);
    const keep = [];
    for (const q of this.pendingQ) {
      if (gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE)) {
        if (!disjoint) this.timerResults.push(gl.getQueryParameter(q, gl.QUERY_RESULT) / 1e6);
        gl.deleteQuery(q);
      } else keep.push(q);
    }
    this.pendingQ = keep;
    return keep.length;
  }

  sync() {
    const gl = this.gl;
    gl.finish();
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, this.px1);
  }

  readFrame() {
    const gl = this.gl, w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
    const buf = new Uint8Array(w * h * 4);
    gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
    return {w, h, buf};
  }

  ensureFbo(kind, w, h) {
    const gl = this.gl, key = 'fbo_' + kind;
    let f = this[key];
    if (f && f.w === w && f.h === h) return f;
    if (f) { gl.deleteFramebuffer(f.fb); gl.deleteTexture(f.tex); }
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    if (kind === 'pick') gl.texStorage2D(gl.TEXTURE_2D, 1, gl.R32UI, w, h);
    else gl.texStorage2D(gl.TEXTURE_2D, 1, gl.R32F, w, h);
    const fb = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    const ok = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.bindTexture(gl.TEXTURE_2D, null);
    if (!ok) throw new Error('framebuffer incomplete: ' + kind);
    f = this[key] = {fb, tex, w, h};
    return f;
  }

  // Colour-id pass: vertex number + 1 into an R32UI target, scissored to (2r+1)^2 px around (x, y) (device px,
  // origin top left), read back synchronously. Returns the vertex number nearest to the centre or -1.
  pick(view, st, x, y, r) {
    const gl = this.gl, w = view.size[0], h = view.size[1];
    const f = this.ensureFbo('pick', w, h);
    const n = 2 * r + 1, x0 = Math.max(0, Math.min(w - n, Math.round(x) - r)), y0 = Math.max(0, Math.min(h - n, h - 1 - Math.round(y) - r));
    gl.bindFramebuffer(gl.FRAMEBUFFER, f.fb);
    gl.viewport(0, 0, w, h);
    gl.enable(gl.SCISSOR_TEST);
    gl.scissor(x0, y0, n, n);
    gl.disable(gl.BLEND);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.STENCIL_TEST);
    gl.clearBufferuiv(gl.COLOR, 0, new Uint32Array(4));
    this.setUniforms(this.progPick, view, st);
    this.issue(this.progPick, st);
    const out = new Uint32Array(n * n);
    gl.readPixels(x0, y0, n, n, gl.RED_INTEGER, gl.UNSIGNED_INT, out);
    gl.disable(gl.SCISSOR_TEST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    let best = -1, bd = 1e9;
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const v = out[j * n + i];
      if (v) { const d = (i - r) * (i - r) + (j - r) * (j - r); if (d < bd) { bd = d; best = v - 1; } }
    }
    return best;
  }

  // Counts rasterised fragments: additive blend of 1.0 into an R32F target, then sum on the CPU.
  overdraw(view, st) {
    const gl = this.gl, w = view.size[0], h = view.size[1];
    if (!gl.getExtension('EXT_color_buffer_float') || !gl.getExtension('EXT_float_blend')) return {error: 'no float colour buffer blending'};
    const f = this.ensureFbo('count', w, h);
    gl.bindFramebuffer(gl.FRAMEBUFFER, f.fb);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.STENCIL_TEST);
    gl.enable(gl.BLEND);
    gl.blendEquation(gl.FUNC_ADD);
    gl.blendFunc(gl.ONE, gl.ONE);
    this.setUniforms(this.prog, {...view, color: [1, 0, 0, 1]}, st);
    this.issue(this.prog, st);
    const out = new Float32Array(w * h);
    gl.readPixels(0, 0, w, h, gl.RED, gl.FLOAT, out);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    let sum = 0, max = 0, covered = 0;
    for (let i = 0; i < out.length; i++) { const v = out[i]; if (v > 0) { covered++; sum += v; if (v > max) max = v; } }
    return {fragments: sum, max_per_pixel: max, covered_pixels: covered, canvas: [w, h], mean_overdraw_on_covered: covered ? sum / covered : 0};
  }

  // Transform feedback of gl_Position for vertices [first, first+count): used to check projection precision.
  projectSample(view, first, count) {
    const gl = this.gl;
    const vsrc = vsLine({}).replace('if (!k) { gl_Position = vec4(0.0, 0.0, 1e20, 1.0); return; }', '');
    const p = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vsrc], [gl.FRAGMENT_SHADER, fs({})]]) {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(p, s);
    }
    gl.transformFeedbackVaryings(p, ['gl_Position'], gl.INTERLEAVED_ATTRIBS);
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('tf link: ' + gl.getProgramInfoLog(p));
    const u = {};
    for (const n of UNIFORMS) u[n] = gl.getUniformLocation(p, n);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bPos); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 12, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bT); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 1, gl.FLOAT, false, 4, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bAlt); gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 1, gl.FLOAT, false, 4, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.bFlag); gl.enableVertexAttribArray(3); gl.vertexAttribIPointer(3, 1, gl.UNSIGNED_BYTE, 1, 0);
    const tfb = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, tfb);
    gl.bufferData(gl.ARRAY_BUFFER, count * 16, gl.STREAM_READ);
    gl.bindBuffer(gl.ARRAY_BUFFER, null);
    const tf = gl.createTransformFeedback();
    gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, tf);
    gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, 0, tfb);
    this.setUniforms({p, u}, view, {range: [[-1e30, 1e30], [-1e30, 1e30]], cats: [0, 1, 2, 3, 4, 5, 6, 7]});
    gl.enable(gl.RASTERIZER_DISCARD);
    gl.beginTransformFeedback(gl.POINTS);
    gl.drawArrays(gl.POINTS, first, count);
    gl.endTransformFeedback();
    gl.disable(gl.RASTERIZER_DISCARD);
    gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, null);
    gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, 0, null);
    gl.bindVertexArray(null);
    const out = new Float32Array(count * 4);
    gl.bindBuffer(gl.ARRAY_BUFFER, tfb);
    gl.getBufferSubData(gl.ARRAY_BUFFER, 0, out);
    gl.bindBuffer(gl.ARRAY_BUFFER, null);
    gl.deleteBuffer(tfb); gl.deleteTransformFeedback(tf); gl.deleteVertexArray(vao); gl.deleteProgram(p);
    return out;
  }
}

export function glInfo(gl) {
  const e = gl.getExtension('WEBGL_debug_renderer_info');
  return {
    renderer: e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
    vendor: e ? gl.getParameter(e.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
    version: gl.getParameter(gl.VERSION),
    maxVertexAttribs: gl.getParameter(gl.MAX_VERTEX_ATTRIBS),
    maxElementIndex: gl.getParameter(gl.MAX_ELEMENT_INDEX),
    aliasedLineWidthRange: Array.from(gl.getParameter(gl.ALIASED_LINE_WIDTH_RANGE)),
    samples: gl.getParameter(gl.SAMPLES),
    contextAttributes: gl.getContextAttributes(),
    drawingBuffer: [gl.drawingBufferWidth, gl.drawingBufferHeight]
  };
}
