// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ApiError, type Job } from '@visualizair/sdk';
import { type DownloadProcess, useDownload } from '../src/downloads/useDownload';
import { ServicesContext } from '../src/hooks';

const job = (id: string, more: Partial<Job> = {}): Job => ({
  ...{ id, kind: 'import', title: `Download ${id}`, state: 'running', progress: 0, text: '', result: null },
  ...{ error: null, source: 'Far away', signIn: null },
  ...more,
});
const REQUEST = { options: { date: '2026-05-01' }, area: null };
const names = (name: string | null, overwrite = false, known: string[] = []) => ({ name, overwrite, known });

async function setup(running: Job[] = []) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const followed = new Map<string, { tell: (job: Job) => void; end: (job: Job) => void; lose: () => void }>();
  const sources = {
    jobs: vi.fn(() => Promise.resolve(running)),
    estimate: vi.fn(() => Promise.resolve({ text: '', size: null, name: 'proposed' })),
    start: vi.fn((_source: string, { name }: { name: string }) => Promise.resolve(job(name))),
    cancel: vi.fn(() => Promise.resolve()),
  };
  const follow = (first: Job, tell: (job: Job) => void) =>
    new Promise<Job>((end, reject) =>
      followed.set(first.id, { tell, end, lose: () => reject(new Error('The server was started again')) }),
    );
  const calls = { onDone: vi.fn(), onFailed: vi.fn(), onCancelled: vi.fn(), onRefused: vi.fn() };
  let process!: DownloadProcess;
  function Probe() {
    process = useDownload(calls);
    return null;
  }
  const root = createRoot(document.createElement('div'));
  await act(async () =>
    root.render(
      <ServicesContext value={{ sources, viewer: { jobs: { follow } } } as never}>
        <Probe />
      </ServicesContext>,
    ),
  );
  const step = (action: (process: DownloadProcess) => unknown) =>
    act(async () => void (await action(process)));
  return { sources, followed, ...calls, step, state: () => process.state };
}

it('downloads under the proposed name, and is ready for the next one', async () => {
  const { step, state, sources, followed, onDone } = await setup();
  await step(({ choose }) => choose({ agreed: true, overwrite: true }));
  await step(({ begin }) => begin('far', REQUEST, names(null, false, ['proposed'])));
  expect(sources.start).toHaveBeenCalledWith('far', {
    ...REQUEST,
    ...{ name: 'proposed-2', overwrite: false, terms: true },
  });
  expect(state().jobs.map(({ id }) => id)).toEqual(['proposed-2']);
  await step(() => followed.get('proposed-2')!.tell(job('proposed-2', { progress: 0.5 })));
  expect(state().jobs[0]!.progress).toBe(0.5);
  await step(() =>
    followed.get('proposed-2')!.end(job('proposed-2', { state: 'done', result: 'proposed-2' })),
  );
  expect(onDone).toHaveBeenCalledWith('proposed-2');
  // Everybody agrees to the terms before each download.
  expect(state()).toMatchObject({ jobs: [], choices: { name: null, agreed: false, overwrite: false } });
});

it('keeps the choices and the name after a failure, so that the same download goes on', async () => {
  const { step, state, followed, onFailed, onRefused } = await setup();
  await step(({ choose }) => choose({ name: 'mine', agreed: true }));
  await step(({ begin }) => begin('far', REQUEST, names('mine')));
  const error = { message: 'The connection broke.', detail: 'Traceback' };
  await step(() => followed.get('mine')!.end(job('mine', { state: 'failed', error })));
  const message = 'The download of “mine” has failed. The connection broke.';
  expect(state()).toMatchObject({
    ...{ jobs: [], choices: { name: 'mine', agreed: true } },
    mistake: { message, detail: 'Traceback', field: null },
  });
  expect(onFailed).toHaveBeenCalledWith(message);
  // The key may be gone.
  expect(onRefused).toHaveBeenCalled();
  await step(({ choose }) => choose({ agreed: true }));
  expect(state().mistake).toBeNull();
});

it('says after a cancel what stays, and after a new start of the server that the job is lost', async () => {
  const { step, state, sources, followed } = await setup();
  await step(({ begin }) => begin('far', REQUEST, names('a')));
  await step(({ cancel }) => cancel('a'));
  expect(sources.cancel).toHaveBeenCalledWith('a');
  await step(() => followed.get('a')!.end(job('a', { state: 'cancelled' })));
  expect(state()).toMatchObject({ jobs: [], mistake: null });
  expect(state().note).toContain('stays for a week');
  await step(({ begin }) => begin('far', REQUEST, names('b')));
  expect(state().note).toBeNull();
  await step(() => followed.get('b')!.lose());
  expect(state().mistake!.message).toContain('The server was started again');
});

it('says what a cancelled download has left behind', async () => {
  const { step, state, followed, onCancelled } = await setup();
  await step(({ begin }) => begin('far', REQUEST, names('a')));
  await step(() => followed.get('a')!.end(job('a', { state: 'cancelled' })));
  expect(onCancelled).not.toHaveBeenCalled();
  await step(({ begin }) => begin('far', REQUEST, names('b')));
  const text = 'The query could not be ended. Look at https://far.example.org/ui/.';
  await step(() => followed.get('b')!.end(job('b', { state: 'cancelled', text })));
  expect(state().note).toContain(`The download of “b” was cancelled. ${text} What has arrived stays`);
  expect(onCancelled).toHaveBeenCalledWith(`The download of “b” was cancelled. ${text}`);
});

it('says which choice the server refuses, and which name it wants to replace', async () => {
  const { step, state, sources } = await setup();
  sources.start.mockRejectedValueOnce(new ApiError('This day is not over yet.', 422, 'date'));
  await step(({ begin }) => begin('far', REQUEST, names('Mine')));
  expect(state()).toMatchObject({ busy: false, jobs: [], taken: null, mistake: { field: 'date' } });
  sources.start.mockRejectedValueOnce(new ApiError('There is already something called Mine.', 409));
  await step(({ begin }) => begin('far', REQUEST, names('Mine')));
  expect(state()).toMatchObject({ taken: 'Mine', mistake: { field: 'name' } });
  // Another tab is at it: there is nothing to replace yet.
  sources.start.mockRejectedValueOnce(new ApiError('Mine is being imported already.', 423));
  await step(({ begin }) => begin('far', REQUEST, names('Mine')));
  expect(state().mistake).toMatchObject({ field: null });
  await step(({ begin }) => begin('far', REQUEST, names('Mine', true)));
  expect(sources.start).toHaveBeenLastCalledWith('far', expect.objectContaining({ overwrite: true }));
  expect(state().taken).toBeNull();
});

it('finds the downloads again that ran before the page was loaded', async () => {
  const signIn = { url: 'https://far.example.org/one-time', text: 'Sign in.' };
  const { state, step, followed, onDone } = await setup([
    job('running', { signIn }),
    job('over', { state: 'done' }),
    job('files', { source: null }),
    job('next', { state: 'waiting' }),
  ]);
  expect(state().jobs.map(({ id }) => id)).toEqual(['running', 'next']);
  expect(state().jobs[0]!.signIn).toEqual(signIn);
  await step(() => followed.get('running')!.end(job('running', { state: 'done', result: 'running' })));
  expect(onDone).toHaveBeenCalledWith('running');
  expect(state().jobs.map(({ id }) => id)).toEqual(['next']);
});
