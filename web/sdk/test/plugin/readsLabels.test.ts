import { expect, it } from 'vitest';
import { readsLabels } from '../../src/plugin/readsLabels.ts';
import type { PluginInfo } from '../../src/plugin/types.ts';

it('is true for whoever may ask for something that reads labels, as in the engine', () => {
  const plugin = (id: string, bundled: boolean, attributes: boolean[], analyses: boolean[] = []) =>
    ({
      ...{ id, bundled },
      attributes: attributes.map((labels, i) => ({ id: `t${i}`, labels })),
      analyses: analyses.map((labels, i) => ({ id: `a${i}`, labels })),
    }) as PluginInfo;
  const list = [plugin('airports', true, [false]), plugin('mine', false, [], [true, false])];
  expect(readsLabels(list, 'mine', 'a0')).toBe(true);
  expect(readsLabels(list, 'mine', 'a1')).toBe(false);
  expect(readsLabels(list, 'points')).toBe(false);
  // One of somebody else counts for plugins of users, and never for those that come with the program.
  const more = [...list, plugin('theirs', false, [false, true])];
  expect(['mine', 'theirs', 'airports'].map((id) => readsLabels(more, id))).toEqual([true, true, false]);
});
