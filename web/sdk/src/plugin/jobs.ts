import { type Api, ApiError } from '../api.ts';
import type { Job, JobsApi } from './types.ts';

/** The first question comes soon, because a quick job may end before anybody listened. */
const FIRST_MS = 150;
/** Messages may get lost with the connection, so now and then the page asks. */
const NEXT_MS = 2000;
/** One question without an answer means little: the computer may just have woken up. */
const MOST_UNANSWERED = 2;

export const isEnded = ({ state }: Job): boolean => state !== 'waiting' && state !== 'running';

/** Follows jobs by the messages of the server. */
export class Jobs implements JobsApi {
  private readonly api: Pick<Api, 'job'>;
  private readonly followers = new Map<string, Set<(job: Job) => void>>();

  constructor(api: Pick<Api, 'job'>) {
    this.api = api;
  }

  /** A message of the server. */
  receive(job: Job): void {
    for (const follower of [...(this.followers.get(job.id) ?? [])]) follower(job);
  }

  follow(first: Job, onProgress?: (job: Job) => void, signal?: AbortSignal): Promise<Job> {
    if (isEnded(first)) return Promise.resolve(first);
    return new Promise((resolve, reject) => {
      let timer: ReturnType<typeof setTimeout>;
      const stop = () => {
        clearTimeout(timer);
        signal?.removeEventListener('abort', abort);
        const others = this.followers.get(first.id);
        others?.delete(follower);
        if (others?.size === 0) this.followers.delete(first.id);
      };
      const abort = () => {
        stop();
        reject(signal!.reason as Error);
      };
      let done = false;
      let latest = first;
      let unanswered = 0;
      const follower = (job: Job) => {
        // The answer to a question may arrive after the last message.
        if (done) return;
        latest = job;
        unanswered = 0;
        onProgress?.(job);
        if (!isEnded(job)) return;
        done = true;
        stop();
        resolve(job);
      };
      const ask = async () => {
        try {
          follower(await this.api.job(first.id, signal));
        } catch (error) {
          // Otherwise the server restarts or the computer slept, and the next question tells.
          if (!(error instanceof ApiError)) return again();
          const { status, message } = error;
          if (status === 0 && ++unanswered === MOST_UNANSWERED) onProgress?.({ ...latest, text: message });
          if (status !== 404 && status !== 401) return again();
          done = true;
          stop();
          // After a new start the server may also want its new key.
          const isLost = status === 404;
          reject(
            isLost
              ? new Error('The server was started again and has lost this job. Start it once more')
              : error,
          );
        }
        again();
      };
      const again = () => {
        if (!done && !signal?.aborted) timer = setTimeout(() => void ask(), NEXT_MS);
      };
      if (signal?.aborted) return reject(signal.reason as Error);
      signal?.addEventListener('abort', abort);
      const followers = this.followers.get(first.id) ?? new Set();
      this.followers.set(first.id, followers.add(follower));
      timer = setTimeout(() => void ask(), FIRST_MS);
    });
  }
}
