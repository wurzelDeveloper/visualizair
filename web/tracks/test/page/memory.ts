/** Counts what WebGL holds and what is sent to it from now on. */
export function watchMemory() {
  const memory = { buffers: 0, textures: 0, vertexArrays: 0, programs: 0, sent: 0 };
  const gl = WebGL2RenderingContext.prototype as unknown as Record<string, (...args: any[]) => unknown>;
  const wrap = (name: string, before: (args: any[]) => void) => {
    const original = gl[name]!;
    gl[name] = function (this: unknown, ...args: unknown[]) {
      before(args);
      return original.apply(this, args);
    };
  };
  const kinds = {
    Buffer: 'buffers',
    Texture: 'textures',
    VertexArray: 'vertexArrays',
    Program: 'programs',
  } as const;
  for (const [kind, name] of Object.entries(kinds)) {
    wrap(`create${kind}`, () => memory[name]++);
    wrap(`delete${kind}`, ([object]) => (memory[name] -= object ? 1 : 0));
  }
  wrap('bufferData', ([, data]) => (memory.sent += data?.byteLength ?? 0));
  wrap('bufferSubData', ([, , data, , length]) => {
    memory.sent += length ? length * (data.BYTES_PER_ELEMENT ?? 1) : data.byteLength;
  });
  for (const name of ['texImage2D', 'texSubImage2D']) {
    wrap(name, (args) => (memory.sent += args.find((value) => value?.byteLength)?.byteLength ?? 0));
  }
  return memory;
}
