import type { AttributesApi, OpenDataset, PluginInfo, ResultLayer, ShownResult } from '@visualizair/sdk';
import { resultLegends } from '../analyses/legends';
import { fieldsOf, usedParams } from '../analyses/schema';
import { wholeScopeText } from '../analyses/scope';
import { resultFilters } from '../filters/filterState';
import type { CaptionLegend } from './picture';

/**
 * The legends of the results for a picture. Each result says below its first legend from what it was calculated: the
 * headline of the picture has the filters of the map, and a result keeps those of its own until it runs again.
 */
export function resultCaptions(
  results: readonly ShownResult[],
  plugins: readonly PluginInfo[],
  current: Pick<OpenDataset, 'detail' | 'flights' | 'areaProblem'>,
  attributes: AttributesApi,
): CaptionLegend[] {
  const told = new Set<ShownResult>();
  return resultLegends(results).map(({ shown, legend }) => {
    const note = told.has(shown) ? '' : noteOf(shown, plugins, current, attributes);
    told.add(shown);
    return { ...legend, note };
  });
}

function noteOf(
  shown: ShownResult,
  plugins: readonly PluginInfo[],
  current: Parameters<typeof resultCaptions>[2],
  attributes: AttributesApi,
): string {
  const { analysis, result, stale, isFromElsewhere } = shown;
  if (!result) return '';
  const { params, scope, flights } = result.info;
  const [plugin, name] = analysis.split('.');
  const info = plugins.find(({ id }) => id === plugin)?.analyses.find(({ id }) => id === name);
  return [
    info ? usedParams(fieldsOf(info.parameters), params) : '',
    `Calculated from ${wholeScopeText(scope, flights, current.detail, resultFilters(shown, current, attributes))}`,
    isFromElsewhere ? 'In a notebook, with its own filters' : stale && 'Filters or plugin have changed since',
  ]
    .filter(Boolean)
    .join(' · ');
}

/** Results that the picture would show although the map has other filters by now. */
export const outdated = (results: readonly ShownResult[]): ShownResult[] =>
  results.filter(
    ({ stale, layers }) =>
      stale && layers.some((layer: ResultLayer) => layer.visible && layer.error === null),
  );
