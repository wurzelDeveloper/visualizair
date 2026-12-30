import type { PluginInfo } from './types.ts';

/**
 * Whether attributes, or the analysis that is named, are out of date after somebody has labelled: they read labels
 * themselves, or may ask for attributes that do. The same rule as in the engine (plugins/flight_attributes.py).
 */
export function readsLabels(plugins: readonly PluginInfo[], plugin: string, analysis?: string): boolean {
  const own = plugins.find(({ id }) => id === plugin);
  if (!own) return false;
  if (own.analyses.some(({ id, labels }) => id === analysis && labels)) return true;
  return plugins.some(
    (other) =>
      (other === own || other.bundled || !own.bundled) && other.attributes.some(({ labels }) => labels),
  );
}
