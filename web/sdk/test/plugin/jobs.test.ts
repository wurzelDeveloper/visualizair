import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../src/api.ts';
import { Jobs } from '../../src/plugin/jobs.ts';
import type { Job } from '../../src/plugin/types.ts';
import { job } from './results.ts';

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

const asking = (answer: () => Promise<Job>) => {
  const api = { job: vi.fn(answer) };
  return { api, jobs: new Jobs(api) };
};
const silent = () => new Promise<Job>(() => undefined);

describe('Jobs', () => {
  it('need nothing more if the job is done already', async () => {
    const { api, jobs } = asking(silent);
    await expect(jobs.follow(job('1', 'done'))).resolves.toMatchObject({ state: 'done' });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(api.job).not.toHaveBeenCalled();
  });

  it('follow the messages of the server for this job only', async () => {
    const { jobs } = asking(silent);
    const seen: number[] = [];
    const end = jobs.follow(job('1', 'waiting'), ({ progress }) => seen.push(progress));
    jobs.receive(job('2', 'done', { progress: 9 }));
    jobs.receive(job('1', 'running', { progress: 0.5 }));
    jobs.receive(job('1', 'failed', { progress: 0.6 }));
    jobs.receive(job('1', 'running', { progress: 0.1 }));
    await expect(end).resolves.toMatchObject({ state: 'failed' });
    expect(seen).toEqual([0.5, 0.6]);
  });

  it('ask by themselves when a message got lost, also while the server is away for a moment', async () => {
    let calls = 0;
    const { jobs } = asking(() => {
      calls += 1;
      if (calls === 1) return Promise.reject(new ApiError('The server does not answer', 0));
      return Promise.resolve(job('1', calls === 2 ? 'running' : 'done'));
    });
    const end = jobs.follow(job('1', 'waiting'));
    await vi.advanceTimersByTimeAsync(5000);
    await expect(end).resolves.toMatchObject({ state: 'done' });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls).toBe(3);
  });

  it('end if the server has lost the job', async () => {
    const { jobs } = asking(() => Promise.reject(new ApiError('Not found', 404)));
    const end = expect(jobs.follow(job('1', 'running'))).rejects.toThrow('started again');
    await vi.advanceTimersByTimeAsync(200);
    await end;
  });

  it('say that the server does not answer, and go on when it does', async () => {
    let isAway = true;
    const { jobs } = asking(() =>
      isAway
        ? Promise.reject(new ApiError('The server does not answer.', 0))
        : Promise.resolve(job('1', 'running', { text: 'Counting' })),
    );
    const seen: string[] = [];
    void jobs.follow(job('1', 'running', { progress: 0.5 }), ({ text, progress }) =>
      seen.push(`${progress} ${text}`),
    );
    await vi.advanceTimersByTimeAsync(1000);
    expect(seen).toEqual([]);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(seen).toEqual(['0.5 The server does not answer.']);
    isAway = false;
    await vi.advanceTimersByTimeAsync(2000);
    expect(seen.at(-1)).toMatch(/Counting$/);
  });

  it('end if the server was started again with a new key', async () => {
    const { jobs } = asking(() => Promise.reject(new ApiError('Not signed in.', 401)));
    const end = expect(jobs.follow(job('1', 'running'))).rejects.toThrow('Not signed in.');
    await vi.advanceTimersByTimeAsync(200);
    await end;
  });

  it('stop asking after an abort', async () => {
    const { api, jobs } = asking(() => Promise.resolve(job('1', 'running')));
    const controller = new AbortController();
    const end = expect(jobs.follow(job('1', 'running'), undefined, controller.signal)).rejects.toMatchObject({
      name: 'AbortError',
    });
    await vi.advanceTimersByTimeAsync(200);
    controller.abort();
    await end;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(api.job).toHaveBeenCalledTimes(1);
    const aborted = jobs.follow(job('1', 'running'), undefined, controller.signal);
    await expect(aborted).rejects.toMatchObject({ name: 'AbortError' });
  });
});
