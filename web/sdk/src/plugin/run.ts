import type { Api } from '../api.ts';
import type { Jobs } from './jobs.ts';
import { LoadedResult } from './result.ts';
import type { AnalysisRequest, Job } from './types.ts';

/** An analysis that ended without a result. `detail` is for its author: a traceback or the last lines it printed. */
export class AnalysisError extends Error {
  readonly detail: string | null;

  constructor(message: string, detail: string | null) {
    super(message);
    this.name = 'AnalysisError';
    this.detail = detail;
  }
}

export interface JobAnswers {
  api: Pick<Api, 'cancelJob' | 'result' | 'table'>;
  jobs: Jobs;
}

export interface ServerAnswers extends JobAnswers {
  api: JobAnswers['api'] & Pick<Api, 'startAnalysis'>;
}

/** Runs an analysis on the server to its end. After an abort the server stops too. */
export function runAnalysis(
  answers: ServerAnswers,
  analysis: string,
  request: AnalysisRequest,
  signal: AbortSignal,
  onProgress: (job: Job) => void,
): Promise<LoadedResult> {
  return runJob(answers, () => answers.api.startAnalysis(analysis, request), signal, onProgress);
}

/** The same for everything that ends with a stored result. */
export async function runJob(
  answers: JobAnswers,
  start: () => Promise<Job>,
  signal: AbortSignal,
  onProgress: (job: Job) => void,
): Promise<LoadedResult> {
  const { api } = answers;
  let job = await runOnce(answers, start, signal, onProgress);
  // The same request in another tab or in a panel has the same job, and somebody ended it there. Here it is still wanted.
  if (job.state === 'cancelled') job = await runOnce(answers, start, signal, onProgress);
  if (job.state === 'cancelled') throw new AnalysisError('The analysis was cancelled', null);
  if (job.state !== 'done' || job.result === null) {
    throw new AnalysisError(job.error?.message ?? 'The analysis failed', job.error?.detail ?? null);
  }
  const result = new LoadedResult(await api.result(job.result, signal), api);
  signal.throwIfAborted();
  return result;
}

async function runOnce(
  { api, jobs }: JobAnswers,
  start: () => Promise<Job>,
  signal: AbortSignal,
  onProgress: (job: Job) => void,
): Promise<Job> {
  // Without the signal: an answer that nobody waits for would leave the job running, and nobody would know its number.
  const started = await start();
  const cancel = () => void api.cancelJob(started.id).catch(() => undefined);
  if (signal.aborted) {
    cancel();
    throw signal.reason;
  }
  signal.addEventListener('abort', cancel);
  try {
    // One that was cancelled under way may begin anew, so nobody has to hear of it.
    const tell = (job: Job) => job.state !== 'cancelled' && onProgress(job);
    tell(started);
    return await jobs.follow(started, tell, signal);
  } finally {
    signal.removeEventListener('abort', cancel);
  }
}
