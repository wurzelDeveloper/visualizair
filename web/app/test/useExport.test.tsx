// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError, type Job } from '@visualizair/sdk';
import { type ExportProcess, useExport } from '../src/exports/useExport';
import { ServicesContext } from '../src/hooks';

const running = { id: 'j1', kind: 'export', title: '', state: 'running', progress: 0, text: '' } as Job;
const done = { ...running, state: 'done', progress: 1, result: 'file1' } as Job;
const KEY = 'visualizair.export';
const saved: string[] = [];

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.getAttribute('href')!);
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  saved.length = 0;
});

/** The page with its dialog open or closed. `end` ends the job. */
async function setup({ open = true, job = () => Promise.resolve(running) } = {}) {
  let end!: (job: Job | Error) => void;
  const follow = () =>
    new Promise<Job>((resolve, reject) => {
      end = (job) => (job instanceof Error ? reject(job) : resolve(job));
    });
  const exports = {
    start: vi.fn(() => Promise.resolve(running)),
    job: vi.fn(job),
    size: vi.fn(() => Promise.resolve(5000)),
    address: (id: string) => `/api/exports/${id}.zip`,
  };
  const onEnd = vi.fn();
  let process!: ExportProcess;
  function Probe({ open }: { open: boolean }) {
    process = useExport(open, onEnd);
    return null;
  }
  const services = { exports, viewer: { jobs: { follow } } } as never;
  const root = createRoot(document.createElement('div'));
  const show = (open: boolean) =>
    act(async () =>
      root.render(
        <ServicesContext value={services}>
          <Probe open={open} />
        </ServicesContext>,
      ),
    );
  await show(open);
  const begin = () => act(async () => void process.begin('day', {} as never));
  const finish = (job: Job | Error) => act(async () => end(job));
  return { exports, onEnd, show, begin, finish, state: () => process.state, process: () => process };
}

it('saves the file at once for whoever waits in front of the dialog', async () => {
  const { begin, finish, state, onEnd } = await setup();
  await begin();
  expect(state()).toMatchObject({ step: 'running', busy: false });
  expect(sessionStorage.getItem(KEY)).toBe('j1');
  await finish(done);
  expect(saved).toEqual(['/api/exports/file1.zip']);
  expect(state()).toMatchObject({ step: 'ready', bytes: 5000, saved: true });
  expect(onEnd).not.toHaveBeenCalled();
  expect(sessionStorage.getItem(KEY)).toBeNull();
});

it('tells whoever has closed the dialog, and saves nothing unasked', async () => {
  const { begin, finish, show, state, onEnd, process } = await setup();
  await begin();
  await show(false);
  await finish(done);
  expect(onEnd).toHaveBeenCalledWith(null);
  expect(saved).toEqual([]);
  expect(state()).toMatchObject({ step: 'ready', saved: false });
  expect(sessionStorage.getItem(KEY)).toBe('j1'); // a reload now would find it again
  await act(() => process().save());
  expect(saved).toHaveLength(1);
  expect(state().saved).toBe(true);
});

it('goes on after a reload of the page', async () => {
  sessionStorage.setItem(KEY, 'j1');
  const { exports, state, finish, onEnd } = await setup({ open: false });
  expect(exports.job).toHaveBeenCalledWith('j1');
  expect(state().step).toBe('running');
  await finish(done);
  expect(onEnd).toHaveBeenCalledWith(null);
});

it('says after a reload that the server has lost the export, but only once', async () => {
  sessionStorage.setItem(KEY, 'j1');
  const job = () => Promise.reject(new ApiError('There is no such job', 404));
  const { state, onEnd } = await setup({ open: false, job });
  expect(onEnd).toHaveBeenCalledWith(expect.stringContaining('was started again'));
  expect(state().step).toBe('form');
  expect(sessionStorage.getItem(KEY)).toBeNull();
});

it('goes back to the form after a mistake and after a cancel', async () => {
  const { begin, finish, state } = await setup();
  await begin();
  await finish({ ...running, state: 'failed', error: { message: 'The disk is full.', detail: null } } as Job);
  expect(state()).toMatchObject({ step: 'form', mistake: { message: 'The disk is full.' } });
  await begin();
  expect(state().mistake).toBeNull();
  await finish({ ...running, state: 'cancelled' } as Job);
  expect(state()).toMatchObject({ step: 'form', mistake: null });
  expect(sessionStorage.getItem(KEY)).toBeNull();
});

it('does not save the message of an error as a file', async () => {
  const { exports, begin, finish, state } = await setup();
  exports.size.mockRejectedValue(new Error('The file is not there any more. Export again.'));
  await begin();
  await finish(done);
  expect(saved).toEqual([]);
  expect(state()).toMatchObject({ step: 'form', mistake: { message: expect.stringContaining('not there') } });
});
