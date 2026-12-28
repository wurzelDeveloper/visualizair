import type { LayerLegend, ResultLayer, ShownResult } from '@visualizair/sdk';

export interface ResultLegend {
  shown: ShownResult;
  layer: ResultLayer;
  /** In words for people: the title says what is drawn and what colours and sizes mean. */
  legend: LayerLegend;
}

const isOnMap = (layer: ResultLayer) => layer.visible && layer.error === null;

/** Why a result does not fit what the map shows now. */
export const staleText = ({ isFromElsewhere }: ShownResult): string =>
  isFromElsewhere ? 'From a notebook, with its own filters.' : 'Filters or plugin changed.';

/** What the visible layers of the results need explained, the newest result first. */
export const resultLegends = (results: readonly ShownResult[]): ResultLegend[] =>
  results.flatMap((shown) =>
    shown.layers
      .filter(isOnMap)
      .flatMap((layer) =>
        layer.legend ? [{ shown, layer, legend: worded(shown.title, layer, layer.legend) }] : [],
      ),
  );

function worded(analysis: string, { spec }: ResultLayer, legend: LayerLegend): LayerLegend {
  const { by, entries, unit, isLog, size } = legend;
  const layer = spec.title || analysis;
  const colours = by === null || legend.title === layer ? layer : `${layer}: ${legend.title}`;
  const title = size === null ? colours : `${colours}, size: ${inSentence(size)}`;
  return {
    ...legend,
    title,
    unit: [unit, isLog && 'logarithmic'].filter(Boolean).join(', '),
    // One colour for everything: its line says the same as the title.
    entries: by === null ? entries.map((entry) => ({ ...entry, label: title })) : entries,
  };
}

/** "Movements" becomes "movements"; "NOx" and "FL" stay. */
const inSentence = (text: string) =>
  text.replace(/^\p{Lu}(?=\p{Ll}+(\P{L}|$))/u, (letter) => letter.toLowerCase());

/** The layer that gives the tracks their colours now, or null. Then the scale of the style explains nothing. */
export const trackColours = (results: readonly ShownResult[]): string | null =>
  results
    .flatMap(({ title, layers }) =>
      layers
        .filter((layer) => isOnMap(layer) && layer.spec.kind === 'flights')
        .map(({ spec }) => spec.title || title),
    )
    .at(0) ?? null;
