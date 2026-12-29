import { expect, it, vi } from 'vitest';
import type { Procedure } from '../src/aero/types.ts';
import { Pointer } from '../src/pointer.ts';

const DEPARTURE = { name: 'NORTH 1A' } as Procedure;

/** A pointer over a map where the graphics card finds this layer. */
function pointerOver(layer: string | null, procedures: Procedure[]) {
  const pick = () => ({ layer: layer && { id: layer }, index: 7 });
  const proceduresAt = vi.fn(() => procedures);
  const parts = { stage: () => ({ pick }), analyses: { views: () => [] }, plugins: {}, proceduresAt };
  return new Pointer(parts as never);
}

it('names the procedures below a flight, too', () => {
  expect(pointerOver('tracks', [DEPARTURE]).at(1, 2)).toEqual({
    ...{ kind: 'flight', index: 7, procedures: [DEPARTURE] },
  });
  expect(pointerOver('tracks', []).at(1, 2)).toMatchObject({ kind: 'flight', procedures: [] });
  expect(pointerOver(null, [DEPARTURE]).at(1, 2)).toEqual({ kind: 'procedures', procedures: [DEPARTURE] });
});
