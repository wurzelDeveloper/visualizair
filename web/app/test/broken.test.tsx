// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { columnLabel } from '../src/format';
import { isStartOver } from '../src/reload';
import { Broken } from '../src/status/Broken';

it('shows a way out if what was kept breaks the page', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
  const reload = vi.spyOn(location, 'reload').mockImplementation(() => undefined);
  sessionStorage.setItem('visualizair.view', '{}');
  function Page(): never {
    throw new Error('no such colour');
  }
  const element = document.createElement('div');
  const root = createRoot(element);
  await act(async () =>
    root.render(
      <Broken>
        <Page />
      </Broken>,
    ),
  );
  expect(element.textContent).toContain('no such colour');
  expect(element.textContent).toContain('visualizair serve --fresh');
  await act(async () => element.querySelector('button')!.click());
  expect(reload).toHaveBeenCalled();
  expect(sessionStorage.getItem('visualizair.view')).toBeNull();
  // Once: the next reload is an ordinary one.
  expect([isStartOver(), isStartOver()]).toEqual([true, false]);
  await act(async () => root.unmount());
});

it('takes no name of a column for one that every object has', () => {
  expect(columnLabel('__proto__')).toBe('__proto__');
  expect(columnLabel('constructor')).toBe('constructor');
});
