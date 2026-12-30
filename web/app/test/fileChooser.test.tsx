// @vitest-environment happy-dom
import { act, type ComponentProps } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import type { FolderAnswer } from '@visualizair/sdk';
import { ServicesContext } from '../src/hooks';
import { FileChooser } from '../src/imports/FileChooser';

const listing = (path: string): FolderAnswer => ({
  ...{ path, parent: null, folders: [], files: [], truncated: false },
});

/** Shows the chooser. `answers` gives the folders that it has asked for, in this order. */
async function choose() {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const answers: ((answer: FolderAnswer) => void)[] = [];
  const files = vi.fn(() => new Promise<FolderAnswer>((resolve) => answers.push(resolve)));
  const services = { imports: { files, settings: { folders: [] } } } as unknown as ComponentProps<
    typeof ServicesContext
  >['value'];
  const place = document.body.appendChild(document.createElement('div'));
  const props = { hint: '', wholeFolder: true, busy: false, mistake: null };
  await act(() =>
    createRoot(place).render(
      <ServicesContext value={services}>
        <FileChooser {...props} onChange={vi.fn()} onChoose={vi.fn()} />
      </ServicesContext>,
    ),
  );
  return { place, files, answers, input: place.querySelector('input')! };
}

it('leaves what is being typed alone when a folder arrives', async () => {
  const { place, files, answers, input } = await choose();
  await act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '/data');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => answers[0]!(listing('/home')));
  expect(input.value).toBe('/data');

  await act(() => place.querySelector('form')!.requestSubmit());
  expect(files).toHaveBeenLastCalledWith('/data');
  await act(async () => answers[1]!(listing('/mnt/data'))); // where a link leads
  expect(input.value).toBe('/mnt/data');
});

it('waits for somebody who is about to type, and names the folder if nothing comes', async () => {
  const { answers, input } = await choose();
  await act(() => input.focus());
  await act(async () => answers[0]!(listing('/home')));
  expect(input.value).toBe('');
  await act(() => input.blur());
  expect(input.value).toBe('/home');
});
