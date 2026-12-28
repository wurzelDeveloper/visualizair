/** What a plugin gets from `import { definePlugin } from '@visualizair/sdk'`. The page itself uses `../index.ts`. */
import type { PluginDefinition } from './types.ts';

export type * from '../types.ts';
export type * from './types.ts';

/** Only for the types: the editor then knows what every function gets and must return. */
export function definePlugin(definition: PluginDefinition): PluginDefinition {
  return definition;
}
