// Raw WebGPU track renderer with the same data, variants and filter as gl.js.
//   line   'line-strip' topology with a uint32 index buffer and primitive restart (stripIndexFormat)
//   quad   'triangle-strip', 4 vertices per instance, vertex buffers in instance step mode bound twice
//   linei  'line-list', 2 vertices per instance
// Differences from the WebGL2 renderer, forced by the API:
//   - a vertex buffer stride must be a multiple of 4 bytes, so the flag is a uint32 per vertex (24 B/vertex, not 21)
//   - there is no finish(): a frame is closed by awaiting queue.onSubmittedWorkDone()
//   - read-backs (picking) are asynchronous (copy to a buffer, mapAsync)

function wgsl(o) {
  const common = `
struct U {
  matrix: mat4x4f,
  center: vec4f,
  filt: vec4f,
  color: vec4f,
  sc0: vec2f,
  half: vec2f,
  width: f32,
  catMask: u32,
  pad0: u32,
  pad1: u32,
};
@group(0) @binding(0) var<uniform> u: U;
fn relMerc(ll: vec2f) -> vec2f {
  let d = (ll - u.center.xy) - u.center.zw;
  let h = 0.5 * radians(d.y);
  let h2 = h * h;
  let sh = h * (1.0 + h2 * (-1.0 / 6.0 + h2 * (1.0 / 120.0 + h2 * (-1.0 / 5040.0 + h2 * (1.0 / 362880.0)))));
  let ch = 1.0 + h2 * (-0.5 + h2 * (1.0 / 24.0 + h2 * (-1.0 / 720.0 + h2 * (1.0 / 40320.0 + h2 * (-1.0 / 3628800.0)))));
  let num = 2.0 * (u.sc0.y * ch - u.sc0.x * sh) * sh;
  let sphi = u.sc0.x * (ch * ch - sh * sh) + u.sc0.y * 2.0 * sh * ch;
  let q = num / (1.0 - sphi * u.sc0.x);
  let q2 = q * q;
  var dy: f32;
  if (abs(q) < 0.06) { dy = q * (1.0 + q2 * (1.0 / 3.0 + q2 * (0.2 + q2 * (1.0 / 7.0)))); }
  else { dy = 0.5 * log((1.0 + q) / (1.0 - q)); }
  return vec2f(radians(d.x), dy);
}
fn keepV(t: f32, alt: f32, flag: u32) -> bool {
  return t >= u.filt.x && t <= u.filt.y && alt >= u.filt.z && alt <= u.filt.w && ((u.catMask >> (flag & 7u)) & 1u) == 1u;
}
struct VOut { @builtin(position) pos: vec4f, @location(0) @interpolate(flat) id: u32 };
@fragment fn fs() -> @location(0) vec4f { return u.color; }
@fragment fn fsPick(@location(0) @interpolate(flat) id: u32) -> @location(0) u32 { return id; }
`;
  if (o.variant === 'line') return common + `
@vertex fn vs(@location(0) pos: vec3f, @location(1) t: f32, @location(2) alt: f32, @location(3) flag: u32, @builtin(vertex_index) vi: u32) -> VOut {
  var o: VOut;
  o.id = vi + 1u;
  if (!keepV(t, alt, flag)) { o.pos = vec4f(0.0, 0.0, 1e20, 1.0); return o; }
  o.pos = u.matrix * vec4f(relMerc(pos.xy), 0.0, 1.0);
  return o;
}`;
  return common + `
@vertex fn vs(@location(0) p0: vec3f, @location(1) p1: vec3f, @location(2) t0: f32, @location(3) t1: f32,
              @location(4) a0: f32, @location(5) a1: f32, @location(6) flag: u32,
              @builtin(vertex_index) vi: u32, @builtin(instance_index) ii: u32) -> VOut {
  var o: VOut;
  o.id = ii + 1u;
  let vis = (flag & 128u) == 0u && keepV(t0, a0, flag) && keepV(t1, a1, flag);
  if (!vis) { o.pos = vec4f(2.0, 2.0, 2.0, 1.0); return o; }
  ${o.variant === 'quad' ? `
  let c0 = u.matrix * vec4f(relMerc(p0.xy), 0.0, 1.0);
  let c1 = u.matrix * vec4f(relMerc(p1.xy), 0.0, 1.0);
  let d = (c1.xy / c1.w - c0.xy / c0.w) * u.half;
  let l = length(d);
  var n = vec2f(0.0, 1.0);
  if (l > 1e-6) { n = vec2f(-d.y, d.x) / l; }
  let side = f32(vi & 1u) * 2.0 - 1.0;
  var c = c0;
  if (vi >= 2u) { c = c1; }
  o.pos = vec4f(c.xy + n * (side * 0.5 * u.width) / u.half * c.w, c.z, c.w);` : `
  var p = p0.xy;
  if (vi == 1u) { p = p1.xy; }
  o.pos = u.matrix * vec4f(relMerc(p), 0.0, 1.0);`}
  return o;
}`;
}

export class GPUTracks {
  constructor(canvas, opts) {
    this.canvas = canvas;
    this.o = opts;
    this.info = {};
  }

  async init() {
    if (!navigator.gpu) throw new Error('navigator.gpu is undefined (WebGPU not exposed)');
    const adapter = await navigator.gpu.requestAdapter({powerPreference: this.o.powerPreference || 'high-performance'});
    if (!adapter) throw new Error('navigator.gpu.requestAdapter() returned null');
    const ai = adapter.info || {};
    this.info = {vendor: ai.vendor, architecture: ai.architecture, device: ai.device, description: ai.description,
      isFallbackAdapter: ai.isFallbackAdapter, maxBufferSize: adapter.limits.maxBufferSize,
      features: [...adapter.features].sort(), preferredFormat: navigator.gpu.getPreferredCanvasFormat()};
    this.device = await adapter.requestDevice({requiredLimits: {maxBufferSize: adapter.limits.maxBufferSize}});
    if (this.o.offscreen) {
      // Render into a texture that is never presented (needed where the WebGPU device and the browser's
      // compositor sit on different GPUs and the canvas image cannot be shared). blitTo2D() copies it to the
      // page through a CPU read-back for screenshots only.
      this.offscreen = true;
      this.format = 'rgba8unorm';
      this.target = this.device.createTexture({size: [this.canvas.width, this.canvas.height], format: this.format,
        usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.COPY_SRC});
      this.targetView = this.target.createView();
    } else {
      this.format = navigator.gpu.getPreferredCanvasFormat();
      this.ctx = this.canvas.getContext('webgpu');
      this.ctx.configure({device: this.device, format: this.format, alphaMode: 'opaque',
        usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.COPY_SRC});
    }
  }

  async compile() {
    const dev = this.device, o = this.o;
    const mod = dev.createShaderModule({code: wgsl(o)});
    const ci = await mod.getCompilationInfo();
    const errs = ci.messages.filter(m => m.type === 'error');
    if (errs.length) throw new Error('WGSL: ' + errs.map(m => `${m.lineNum}:${m.linePos} ${m.message}`).join('; '));
    const one = (loc, format, stride, step) => ({arrayStride: stride, stepMode: step, attributes: [{shaderLocation: loc, offset: 0, format}]});
    let buffers, primitive;
    if (o.variant === 'line') {
      buffers = [one(0, 'float32x3', 12, 'vertex'), one(1, 'float32', 4, 'vertex'), one(2, 'float32', 4, 'vertex'), one(3, 'uint32', 4, 'vertex')];
      primitive = {topology: 'line-strip', stripIndexFormat: 'uint32'};
    } else {
      buffers = [one(0, 'float32x3', 12, 'instance'), one(1, 'float32x3', 12, 'instance'), one(2, 'float32', 4, 'instance'), one(3, 'float32', 4, 'instance'),
        one(4, 'float32', 4, 'instance'), one(5, 'float32', 4, 'instance'), one(6, 'uint32', 4, 'instance')];
      primitive = {topology: o.variant === 'quad' ? 'triangle-strip' : 'line-list'};
    }
    const bgl = dev.createBindGroupLayout({entries: [{binding: 0, visibility: GPUShaderStage.VERTEX | GPUShaderStage.FRAGMENT, buffer: {type: 'uniform'}}]});
    const layout = dev.createPipelineLayout({bindGroupLayouts: [bgl]});
    const blend = {color: {srcFactor: 'src-alpha', dstFactor: 'one-minus-src-alpha'}, alpha: {srcFactor: 'one', dstFactor: 'one-minus-src-alpha'}};
    this.pipe = await dev.createRenderPipelineAsync({layout, vertex: {module: mod, entryPoint: 'vs', buffers},
      fragment: {module: mod, entryPoint: 'fs', targets: [{format: this.format, blend}]}, primitive});
    this.pipePick = await dev.createRenderPipelineAsync({layout, vertex: {module: mod, entryPoint: 'vs', buffers},
      fragment: {module: mod, entryPoint: 'fsPick', targets: [{format: 'r32uint'}]}, primitive});
    this.ubuf = dev.createBuffer({size: 144, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST});
    this.bind = dev.createBindGroup({layout: bgl, entries: [{binding: 0, resource: {buffer: this.ubuf}}]});
    this.udata = new ArrayBuffer(144);
    this.uf = new Float32Array(this.udata);
    this.uu = new Uint32Array(this.udata);
  }

  mkbuf(view, usage) {
    const dev = this.device;
    const size = Math.ceil(view.byteLength / 4) * 4;
    const b = dev.createBuffer({size, usage: usage | GPUBufferUsage.COPY_DST});
    const CH = (64 << 20) / view.BYTES_PER_ELEMENT;
    for (let off = 0; off < view.length; off += CH) {
      dev.queue.writeBuffer(b, off * view.BYTES_PER_ELEMENT, view, off, Math.min(CH, view.length - off));
    }
    return b;
  }

  async upload(D) {
    this.D = D;
    this.device.pushErrorScope('out-of-memory');
    this.device.pushErrorScope('validation');
    const V = GPUBufferUsage.VERTEX;
    this.bPos = this.mkbuf(D.xyz, V);
    this.bT = this.mkbuf(D.ts, V);
    this.bAlt = this.mkbuf(D.alt, V);
    const f32 = new Uint32Array(D.nv);
    for (let i = 0; i < D.nv; i++) f32[i] = D.flag[i];
    this.bFlag = this.mkbuf(f32, V);
    this.bytes = {position: D.xyz.byteLength, time: D.ts.byteLength, altitude: D.alt.byteLength, flag: f32.byteLength, index: 0};
    if (this.o.variant === 'line') {
      this.bIdx = this.mkbuf(D.index, GPUBufferUsage.INDEX);
      this.bytes.index = D.index.byteLength;
      this.nIdx = D.index.length;
    }
    const e1 = await this.device.popErrorScope();
    const e2 = await this.device.popErrorScope();
    if (e1 || e2) throw new Error('WebGPU upload: ' + ((e1 || e2).message || 'error'));
    this.bytes.total = Object.values(this.bytes).reduce((a, b) => a + b, 0);
    return this.bytes;
  }

  writeUniforms(view, st) {
    const f = this.uf, u = this.uu;
    f.set(view.matrix, 0);
    const lonHi = Math.fround(view.center[0]), latHi = Math.fround(view.center[1]);
    f[16] = lonHi; f[17] = latHi; f[18] = view.center[0] - lonHi; f[19] = view.center[1] - latHi;
    f[20] = st.range[0][0]; f[21] = st.range[0][1]; f[22] = st.range[1][0]; f[23] = st.range[1][1];
    const c = view.color || this.o.color;
    f[24] = c[0]; f[25] = c[1]; f[26] = c[2]; f[27] = c[3];
    const phi = view.center[1] * Math.PI / 180;
    f[28] = Math.sin(phi); f[29] = Math.cos(phi);
    f[30] = view.size[0] / 2; f[31] = view.size[1] / 2;
    f[32] = this.o.width;
    let mask = 0;
    for (const k of st.cats) mask |= 1 << k;
    u[33] = mask;
    this.device.queue.writeBuffer(this.ubuf, 0, this.udata);
  }

  ranges(st) {
    const D = this.D;
    if (!this.o.cull || !D.cull) return [[0, D.nv]];
    const c = D.cull, t0 = st.range[0][0], t1 = st.range[0][1];
    const out = [];
    if (c.vLong > 0) out.push([0, c.vLong]);
    let lo = 0, hi = c.n;
    while (lo < hi) { const m = (lo + hi) >> 1; if (c.prefixMaxEnd[m] >= t0) hi = m; else lo = m + 1; }
    const kFirst = lo;
    lo = 0; hi = c.n;
    while (lo < hi) { const m = (lo + hi) >> 1; if (c.tStart[m] <= t1) lo = m + 1; else hi = m; }
    if (lo > kFirst) out.push([c.fOff[kFirst], c.fOff[lo]]);
    this.lastRangeVertices = out.reduce((a, r) => a + r[1] - r[0], 0);
    return out;
  }

  issue(pass, st) {
    const D = this.D, v = this.o.variant;
    pass.setBindGroup(0, this.bind);
    if (v === 'line') {
      pass.setVertexBuffer(0, this.bPos); pass.setVertexBuffer(1, this.bT); pass.setVertexBuffer(2, this.bAlt); pass.setVertexBuffer(3, this.bFlag);
      pass.setIndexBuffer(this.bIdx, 'uint32');
    } else {
      pass.setVertexBuffer(0, this.bPos); pass.setVertexBuffer(1, this.bPos, 12);
      pass.setVertexBuffer(2, this.bT); pass.setVertexBuffer(3, this.bT, 4);
      pass.setVertexBuffer(4, this.bAlt); pass.setVertexBuffer(5, this.bAlt, 4);
      pass.setVertexBuffer(6, this.bFlag);
    }
    for (const [a, b] of this.ranges(st)) {
      if (b - a < 2) continue;
      if (v === 'line') {
        if (a === 0 && b === D.nv) pass.drawIndexed(this.nIdx);
        else { const fa = D.flightOfVertex(a), fb = D.flightOfVertex(b - 1) + 1; pass.drawIndexed((b + fb) - (a + fa), 1, a + fa); }
      } else {
        pass.draw(v === 'quad' ? 4 : 2, b - a - 1, 0, a);
      }
    }
  }

  draw(view, st) {
    const dev = this.device, bg = this.o.background;
    this.writeUniforms(view, st);
    const enc = dev.createCommandEncoder();
    if (this.skip) {
      const p0 = enc.beginRenderPass({colorAttachments: [{view: this.offscreen ? this.targetView : this.ctx.getCurrentTexture().createView(), clearValue: {r: bg[0], g: bg[1], b: bg[2], a: 1}, loadOp: 'clear', storeOp: 'store'}]});
      p0.end();
      dev.queue.submit([enc.finish()]);
      return;
    }
    const pass = enc.beginRenderPass({colorAttachments: [{view: this.offscreen ? this.targetView : this.ctx.getCurrentTexture().createView(), clearValue: {r: bg[0], g: bg[1], b: bg[2], a: 1}, loadOp: 'clear', storeOp: 'store'}]});
    pass.setPipeline(this.pipe);
    this.issue(pass, st);
    pass.end();
    dev.queue.submit([enc.finish()]);
  }

  sync() { return this.device.queue.onSubmittedWorkDone(); }

  // Draw and read the canvas texture back (for the coverage check).
  async readFrame() {
    const dev = this.device, w = this.canvas.width, h = this.canvas.height;
    const tex = this.offscreen ? this.target : this.ctx.getCurrentTexture();
    const bpr = Math.ceil(w * 4 / 256) * 256;
    const buf = dev.createBuffer({size: bpr * h, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ});
    const enc = dev.createCommandEncoder();
    enc.copyTextureToBuffer({texture: tex}, {buffer: buf, bytesPerRow: bpr}, {width: w, height: h});
    dev.queue.submit([enc.finish()]);
    await buf.mapAsync(GPUMapMode.READ);
    const src = new Uint8Array(buf.getMappedRange());
    const out = new Uint8Array(w * h * 4);
    for (let y = 0; y < h; y++) out.set(src.subarray(y * bpr, y * bpr + w * 4), y * w * 4);
    buf.unmap(); buf.destroy();
    return {w, h, buf: out};
  }

  async blitTo2D() {
    const f = await this.readFrame();
    const c2 = this.canvas.getContext('2d');
    c2.putImageData(new ImageData(new Uint8ClampedArray(f.buf.buffer), f.w, f.h), 0, 0);
  }

  async pick(view, st, x, y, r) {
    const dev = this.device, w = view.size[0], h = view.size[1];
    if (!this.pickTex || this.pickTex.width !== w || this.pickTex.height !== h) {
      if (this.pickTex) this.pickTex.destroy();
      this.pickTex = dev.createTexture({size: [w, h], format: 'r32uint', usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.COPY_SRC});
      this.pickBuf = dev.createBuffer({size: 256 * 64, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ});
    }
    const n = 2 * r + 1, x0 = Math.max(0, Math.min(w - n, Math.round(x) - r)), y0 = Math.max(0, Math.min(h - n, Math.round(y) - r));
    this.writeUniforms(view, st);
    const enc = dev.createCommandEncoder();
    const pass = enc.beginRenderPass({colorAttachments: [{view: this.pickTex.createView(), clearValue: {r: 0, g: 0, b: 0, a: 0}, loadOp: 'clear', storeOp: 'store'}]});
    pass.setScissorRect(x0, y0, n, n);
    pass.setPipeline(this.pipePick);
    this.issue(pass, st);
    pass.end();
    enc.copyTextureToBuffer({texture: this.pickTex, origin: [x0, y0]}, {buffer: this.pickBuf, bytesPerRow: 256}, {width: n, height: n});
    dev.queue.submit([enc.finish()]);
    await this.pickBuf.mapAsync(GPUMapMode.READ);
    const src = new Uint32Array(this.pickBuf.getMappedRange());
    let best = -1, bd = 1e9;
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const v = src[j * 64 + i];
      if (v) { const d = (i - r) * (i - r) + (j - r) * (j - r); if (d < bd) { bd = d; best = v - 1; } }
    }
    this.pickBuf.unmap();
    return best;
  }
}
