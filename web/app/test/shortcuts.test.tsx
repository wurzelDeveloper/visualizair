// @vitest-environment happy-dom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { useShortcuts } from '../src/shortcuts';

it('takes a bracket that needs Option on a Mac, and leaves other keys with Alt to the browser', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const keys = { '[': vi.fn(), ']': vi.fn(), f: vi.fn() };
  function Page() {
    useShortcuts(keys);
    return null;
  }
  const root = createRoot(document.createElement('div'));
  await act(() => root.render(<Page />));
  const press = (key: string, more: KeyboardEventInit = {}) =>
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, ...more }));
  press('[', { altKey: true });
  press(']');
  press(']', { metaKey: true }); // forward, in Safari
  press('f', { altKey: true });
  expect([keys['['], keys[']'], keys.f].map((key) => key.mock.calls.length)).toEqual([1, 1, 0]);
  press('F');
  expect(keys.f).toHaveBeenCalledOnce();
  await act(() => root.unmount());
});
