// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import type { InspectionAnswer } from '@visualizair/sdk';
import { ImportForm } from '../src/imports/ImportForm';
import { NO_ANSWERS } from '../src/imports/request';

const found: InspectionAnswer = {
  ...{ reader: 'tables', variant: 'generic', files: 1, rows: 10, sourceName: null, licence: null },
  ...{ columns: [], extras: [], freeColumns: [], notes: [], questions: [], freeRoles: [] },
};

async function setup(datasets: string[], taken: string | null) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const onImport = vi.fn();
  const place = document.body.appendChild(document.createElement('div'));
  await act(() =>
    createRoot(place).render(
      <ImportForm
        {...{
          found,
          datasets,
          taken,
          onImport,
          name: 'hamburg',
          answers: NO_ANSWERS,
          busy: false,
          mistake: null,
        }}
        {...{ onAnswers: vi.fn(), onName: vi.fn(), onBack: vi.fn() }}
      />,
    ),
  );
  const replace = place.querySelector<HTMLInputElement>('.check input');
  const submit = () => act(() => place.querySelector<HTMLButtonElement>('button[type=submit]')!.click());
  return { onImport, replace, submit, tick: () => act(() => replace!.click()) };
}

it('asks before it replaces a dataset that the page knows', async () => {
  const { onImport, submit, tick } = await setup(['hamburg'], null);
  await submit();
  expect(onImport).not.toHaveBeenCalled();
  await tick();
  await submit();
  expect(onImport).toHaveBeenLastCalledWith(true);
});

it('offers to replace a name that only the server knows, but also tries it again without', async () => {
  // The name may be free by now, and only the server can tell.
  const { onImport, submit, tick } = await setup(['Hamburg'], 'hamburg');
  await submit();
  expect(onImport).toHaveBeenLastCalledWith(false);
  await tick();
  await submit();
  expect(onImport).toHaveBeenLastCalledWith(true);
});

it('has nothing to replace under a free name', async () => {
  const { onImport, replace, submit } = await setup(['berlin'], null);
  expect(replace).toBeNull();
  await submit();
  expect(onImport).toHaveBeenLastCalledWith(false);
});
