// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ApiError, type InspectionAnswer, type Job } from '@visualizair/sdk';
import { ServicesContext } from '../src/hooks';
import { type ImportProcess, useImport } from '../src/imports/useImport';

const found: InspectionAnswer = {
  ...{ reader: 'tables', variant: 'generic', files: 1, rows: 10, sourceName: null, licence: null },
  ...{ columns: [], extras: ['fl'], freeColumns: ['FL'], notes: [], questions: [] },
  freeRoles: [{ role: 'altitude', units: ['ft', 'm'] }],
};
const job = { id: '1', kind: 'import', title: '', state: 'running', progress: 0, text: '' } as Job;
const FL = JSON.stringify(['columns', 'altitude']);

async function setup(follow: () => Promise<Job>) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const imports = {
    inspect: vi.fn(() => Promise.resolve(found)),
    start: vi.fn(() => Promise.resolve(job)),
  };
  const onDone = vi.fn();
  let process!: ImportProcess;
  function Probe() {
    process = useImport(onDone);
    return null;
  }
  const services = { imports, viewer: { jobs: { follow } } } as never;
  const root = createRoot(document.createElement('div'));
  await act(() =>
    root.render(
      <ServicesContext value={services}>
        <Probe />
      </ServicesContext>,
    ),
  );
  const step = (action: (process: ImportProcess) => unknown) => act(async () => void (await action(process)));
  await step(({ choose }) => choose(['/data/a.csv']));
  return { imports, onDone, step, state: () => process.state };
}

it('goes back to the form with a message if the server has lost the import', async () => {
  const { step, state } = await setup(() => Promise.reject(new Error('The server was started again')));
  await step(({ rename }) => rename('mine'));
  await step(({ begin }) => begin(false));
  expect(state()).toMatchObject({
    ...{ step: 'form', busy: false, job: null, name: 'mine' },
    mistake: { message: 'The server was started again' },
  });
  await step(({ forget }) => forget());
  expect(state().mistake).toBeNull();
});

it('looks at the files once more after a column got a meaning, and shows what it asks then', async () => {
  const { step, state, imports, onDone } = await setup(() =>
    Promise.resolve({ ...job, state: 'done', result: 'mine' }),
  );
  const question = { option: 'units', key: 'altitude', text: 'Which unit has FL?', choices: ['ft', 'm'] };
  imports.inspect.mockResolvedValueOnce({ ...found, freeColumns: [], freeRoles: [], questions: [question] });
  await step(({ answer }) => answer({ ...state().answers, questions: { [FL]: 'FL' } }));
  await step(({ begin }) => begin(false));
  expect(imports.inspect).toHaveBeenLastCalledWith(
    { paths: ['/data/a.csv'], options: { columns: { altitude: 'FL' } } },
    expect.anything(),
  );
  expect(imports.start).not.toHaveBeenCalled();
  expect(state()).toMatchObject({ step: 'form', found: { questions: [question], freeColumns: ['FL'] } });
  await step(({ answer }) =>
    answer({ ...state().answers, questions: { [FL]: 'FL', [JSON.stringify(['units', 'altitude'])]: 'ft' } }),
  );
  await step(({ begin }) => begin(false));
  expect(onDone).toHaveBeenCalledWith('mine');
});

it('remembers the name that the server refuses, so that the form can offer to replace it', async () => {
  const { step, state, imports, onDone } = await setup(() =>
    Promise.resolve({ ...job, state: 'done', result: 'Hamburg' }),
  );
  imports.start.mockRejectedValueOnce(new ApiError('There is already something called Hamburg.', 409));
  await step(({ rename }) => rename('Hamburg'));
  await step(({ begin }) => begin(false));
  expect(state()).toMatchObject({ step: 'form', taken: 'Hamburg', busy: false });
  await step(({ begin }) => begin(true));
  expect(imports.start).toHaveBeenLastCalledWith(expect.objectContaining({ overwrite: true }));
  expect(onDone).toHaveBeenCalledWith('Hamburg');
});

it('does not offer to replace what another tab is still importing', async () => {
  const { step, state, imports, onDone } = await setup(() =>
    Promise.resolve({ ...job, state: 'done', result: 'hamburg' }),
  );
  imports.start.mockRejectedValueOnce(new ApiError('hamburg is being imported already.', 423));
  await step(({ rename }) => rename('hamburg'));
  await step(({ begin }) => begin(false));
  expect(state()).toMatchObject({
    ...{ step: 'form', taken: null, busy: false },
    mistake: { message: 'hamburg is being imported already.' },
  });
  await step(({ begin }) => begin(false));
  expect(onDone).toHaveBeenCalledWith('hamburg');
});

it('forgets that a name was refused as soon as the server accepts it', async () => {
  // Somebody has removed the folder. Now this import fails for a reason of its own.
  const error = { message: 'The file is damaged', detail: null };
  const { step, state, imports } = await setup(() => Promise.resolve({ ...job, state: 'failed', error }));
  imports.start.mockRejectedValueOnce(new ApiError('There is already something called hamburg.', 409));
  await step(({ rename }) => rename('hamburg'));
  await step(({ begin }) => begin(false));
  expect(state().taken).toBe('hamburg');
  await step(({ begin }) => begin(false));
  expect(state()).toMatchObject({ step: 'form', taken: null, mistake: { message: 'The file is damaged' } });
});
