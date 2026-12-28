import { readFileSync } from 'node:fs';
import { createServer, type Server as HttpServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { join } from 'node:path';

export const FILES = join(import.meta.dirname, 'files');

/**
 * Plays the addresses from which openAIP gives its files. It has Germany only, and like the real one says 404 for all others.
 */
export class Downloads {
  /** What was asked for. */
  readonly asked: string[] = [];
  /** While this is set, answers wait for it. */
  gate: Promise<void> | null = null;

  private constructor(private readonly server: HttpServer) {}

  static async start(): Promise<Downloads> {
    const downloads: Downloads = new Downloads(
      createServer((request, response) => {
        void downloads.answer(request.url!).then((text) => {
          response.writeHead(text === null ? 404 : 200, { 'content-type': 'application/geo+json' });
          response.end(text);
        });
      }),
    );
    await new Promise<void>((resolve) => downloads.server.listen(0, '127.0.0.1', resolve));
    return downloads;
  }

  get address(): string {
    return `http://127.0.0.1:${(this.server.address() as AddressInfo).port}`;
  }

  private async answer(path: string): Promise<string | null> {
    this.asked.push(path);
    await this.gate;
    const name = /^\/s3\.openaip\.net\/openaip-system-exports\/(de_(?:asp|nav)\.geojson)$/.exec(path)?.[1];
    return name ? readFileSync(join(FILES, 'openaip', name), 'utf8') : null;
  }

  stop = (): void => {
    this.server.closeAllConnections();
    this.server.close();
  };
}
