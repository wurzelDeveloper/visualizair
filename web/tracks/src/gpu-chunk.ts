import { Buffer, type BufferLayout, type Device, type VertexArray } from '@luma.gl/core';
import type { Model } from '@luma.gl/engine';
import type { TrackChunk } from './chunk.ts';

/**
 * How the shader reads a chunk. Each attribute but the last is twice as long as the step to the next instance, so it
 * holds a point and the one after it, and nothing is stored twice. The same as two attributes would do, but on an Intel
 * graphics card a frame then takes 20 % longer.
 */
export const CHUNK_LAYOUT: BufferLayout[] = [
  { name: 'positions', format: 'float32x4', byteStride: 8, stepMode: 'instance' },
  { name: 'altitudes', format: 'float32x2', byteStride: 4, stepMode: 'instance' },
  { name: 'times', format: 'float32x2', byteStride: 4, stepMode: 'instance' },
  { name: 'rates', format: 'sint16x4', byteStride: 4, stepMode: 'instance' },
  { name: 'meta', format: 'uint32', byteStride: 4, stepMode: 'instance' },
];

/** The buffers of one chunk on the graphics card. */
export class GpuChunk {
  readonly vertexArray: VertexArray;
  private readonly buffers: Buffer[] = [];

  constructor(
    device: Device,
    model: Model,
    readonly chunk: TrackChunk,
  ) {
    const { shaderLayout, bufferLayout } = model.pipeline;
    this.vertexArray = device.createVertexArray({ shaderLayout, bufferLayout });
    const columns = {
      positions: chunk.position,
      altitudes: chunk.altitude,
      times: chunk.time,
      rates: chunk.rates,
      meta: chunk.meta,
    };
    for (const { name, location } of shaderLayout.attributes) {
      const buffer = this.upload(device, columns[name as keyof typeof columns]);
      this.buffers.push(buffer);
      this.vertexArray.setBuffer(location, buffer);
    }
  }

  destroy(): void {
    this.vertexArray.destroy();
    for (const buffer of this.buffers) buffer.destroy();
  }

  private upload(device: Device, data: Float32Array | Int16Array | Uint32Array): Buffer {
    const perPoint = data.length / this.chunk.length;
    // The last point is there twice, because for each point the shader also reads the one after it.
    const buffer = device.createBuffer({
      byteLength: data.byteLength + perPoint * data.BYTES_PER_ELEMENT,
      usage: Buffer.VERTEX | Buffer.COPY_DST,
    });
    buffer.write(data);
    buffer.write(data.subarray(data.length - perPoint), data.byteLength);
    return buffer;
  }
}
