import { expect, it } from 'vitest';
import { ownerOf, pointsColumn, pointsName } from '../../src/plugin/names.ts';

it('knows from its name who a table belongs to', () => {
  expect(ownerOf('airports.runways')).toBe('plugin');
  expect(ownerOf('labels.eddh-rules.runway-in-use')).toBe('labels');
  expect(ownerOf('points.squawk')).toBe('points');
  expect(ownerOf('points. a.b [m/s]')).toBe('points');
  // A plugin may begin like them.
  expect(ownerOf('labels2.a')).toBe('plugin');
  for (const wrong of ['', 'a', 'a.', '.a', 'a.b.c', 'labels.a', 'labels.a.b.c', 'labels.a.b c', 'points.']) {
    expect(ownerOf(wrong), wrong).toBeNull();
  }
});

it('gives a column of the positions its name and takes it back', () => {
  for (const column of ['squawk', 'my. note', '.']) expect(pointsColumn(pointsName(column))).toBe(column);
});
