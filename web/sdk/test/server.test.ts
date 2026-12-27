import { describe, expectTypeOf, it } from 'vitest';
import type { components } from '../src/api.gen.ts';
import type { SavedView, ServerConfig } from '../src/api.ts';
import type { ChunkInfo, DatasetDetail, DatasetSummary, ResolvedStyle, StyleAnswer } from '../src/types.ts';

type Server = components['schemas'];

// Checked by `tsc`, not while the tests run: api.gen.ts is generated from the server, the other types are by hand.
describe('answers of the server', () => {
  it('have at least what the SDK expects', () => {
    expectTypeOf<Server['DatasetSummary']>().toExtend<DatasetSummary>();
    expectTypeOf<Server['ChunkInfo']>().toExtend<ChunkInfo>();
    expectTypeOf<Server['DatasetDetail']>().toExtend<DatasetDetail>();
    expectTypeOf<Server['ResolvedStyle']>().toExtend<ResolvedStyle>();
    expectTypeOf<Server['StyleAnswer']>().toExtend<StyleAnswer>();
    expectTypeOf<Server['ServerConfig']>().toExtend<ServerConfig>();
    expectTypeOf<Server['SavedView']>().toExtend<SavedView>();
  });
});
