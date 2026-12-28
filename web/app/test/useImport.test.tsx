// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import type { InspectionAnswer, Job } from '@visualizair/sdk';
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
